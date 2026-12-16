"""Exercise native setup decisions without a database, user documents or network."""

from __future__ import annotations

import hashlib
import importlib
import json
import secrets
import subprocess  # nosec B404 - execute the checked-in shell quoting function
import sys

import pytest

from tests.conftest import REPO_ROOT

LIB = REPO_ROOT / "rootfs/usr/local/lib"
sys.path.insert(0, str(LIB))
try:
    setup = importlib.import_module("gbrain_setup")
    settings = importlib.import_module("gbrain_settings")
    index = importlib.import_module("gbrain_index")
finally:
    sys.path.pop(0)


@pytest.fixture()
def brain(tmp_path, monkeypatch):
    for name in (
        "CHAT_PROVIDER",
        "CHAT_MODEL",
        "EMBEDDING_DIMENSIONS",
        "EMBEDDING_MODEL",
        "OLLAMA_BASE_URL",
        "GBRAIN_EXTRA_CONFIG",
        "SCHEMA_PACK",
        "AIO_BACKGROUND_TASKS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GBRAIN_HOME", str(tmp_path))
    mount, run = tmp_path / "source/brain", tmp_path / "run"
    monkeypatch.setattr(setup, "MOUNT", mount)
    monkeypatch.setattr(setup, "RUN", run)
    monkeypatch.setattr(index, "RUN", run)
    (setup.home() / "persistence").mkdir(parents=True)
    mount.mkdir(parents=True)
    run.mkdir()
    return mount, run


def test_local_embeddings_do_not_request_chat():
    env = {"OLLAMA_BASE_URL": "http://ollama:11434", "CHAT_MODEL": "legacy:cloud"}
    args, flags = settings.fresh_options(env)
    assert args == [
        "init",
        "--non-interactive",
        "--schema-pack",
        "gbrain-everything",
        "--embedding-model",
        "ollama:embeddinggemma",
        "--embedding-dimensions",
        "768",
    ]  # nosec B101
    assert (
        flags["embedding_query_prefix"] == "task: search result | query: "
    )  # nosec B101
    assert not any(
        k.startswith(("models.", "dream.", "cycle.")) for k in flags
    )  # nosec B101
    assert flags["mcp.skills_dir"] == "/opt/gbrain/skills"  # nosec B101
    assert settings.runtime_endpoint({}, env) == (
        "http://ollama:11434/v1",
        False,
    )  # nosec B101
    assert (
        settings.first_install_file(
            {"chat_model": "automatic", "expansion_model": "automatic"}, env
        )
        == {}
    )  # nosec B101
    assert "--skip-embed-check" in settings.fresh_options({})[0]  # nosec B101


def test_explicit_chat_and_legacy_redirect():
    env = {
        "CHAT_PROVIDER": "ollama",
        "CHAT_MODEL": "gemma3:4b",
        "OLLAMA_BASE_URL": "http://example.invalid:11434/v1/",
        "NIGHTLY_QUALITY_PROBE": "true",
        "SKILLOPT_ENABLED": "yes",
        "PARSER_PROBE_ENABLED": "1",
        "GBRAIN_EXTRA_CONFIG": "mcp.publish_advisor=false,dream.triage.threshold=0.6",
    }
    args, flags = settings.fresh_options(env)
    assert args[-4:] == [
        "--chat-model",
        "ollama:gemma3:4b",
        "--expansion-model",
        "ollama:gemma3:4b",
    ]  # nosec B101
    assert flags["autopilot.nightly_quality_probe.enabled"] == "true"  # nosec B101
    assert flags["autopilot.conversation_parser_probe.enabled"] == "true"  # nosec B101
    assert flags["cycle.skillopt.enabled"] == "true"  # nosec B101
    assert flags["mcp.publish_advisor"] == "false"  # nosec B101
    assert flags["dream.triage.threshold"] == "0.6"  # nosec B101
    env["CHAT_PROVIDER"] = "together"
    legacy = settings.first_install_file({"chat_model": "together:example"}, env)
    assert settings.runtime_endpoint(legacy, {}) == ("", True)  # nosec B101
    assert legacy["provider_base_urls"] == {
        "together": "http://example.invalid:11434/v1"
    }  # nosec B101
    assert (
        settings.runtime_endpoint({"chat_model": "ollama:local"}, env)[1] is False
    )  # nosec B101


def test_keyword_and_other_native_widths():
    args, flags = settings.fresh_options({"EMBEDDING_MODEL": "none"})
    assert "--no-embedding" in args and "--embedding-model" not in args  # nosec B101
    assert "embedding_query_prefix" not in flags  # nosec B101
    args, flags = settings.fresh_options({"EMBEDDING_MODEL": "ollama:bge-m3"})
    assert "--embedding-dimensions" not in args  # nosec B101
    assert "embedding_query_prefix" not in flags  # nosec B101
    args, _ = settings.fresh_options(
        {"EMBEDDING_MODEL": "ollama:custom", "EMBEDDING_DIMENSIONS": "1024"}
    )
    assert "1024" in args  # nosec B101


@pytest.mark.parametrize(
    "env",
    [
        {"EMBEDDING_DIMENSIONS": "1024"},
        {"EMBEDDING_MODEL": "none", "EMBEDDING_DIMENSIONS": "768"},
        {"EMBEDDING_MODEL": "--force"},
        {"CHAT_PROVIDER": "ollama"},
        {"CHAT_PROVIDER": "ollama", "CHAT_MODEL": "local"},
        {"SCHEMA_PACK": "--force"},
        *(
            {"GBRAIN_EXTRA_CONFIG": f"{k}=private"}
            for k in [
                "sources.default",
                "provider_base_urls.ollama",
                "embedding_model",
                "embedding_dimensions",
                "database_url",
                "sync.repo_path",
                "mcp.api_key",
                "models.__proto__.x",
                "mcp.password",
            ]
        ),
    ],
)
def test_reject_conflicting_inputs(env):
    with pytest.raises(settings.SetupError) as exc:
        settings.fresh_options(env)
    assert "private" not in str(exc.value)  # nosec B101


@pytest.mark.parametrize(
    "url",
    [
        "not-a-url",
        "http://secret@host",
        "https://host/v1?secret",
        "file:///tmp",
        "http://host:wrong",
        "https://host\nBAD=true",
        "http://[broken",
    ],
)
def test_invalid_ollama_endpoint(url):
    with pytest.raises(settings.SetupError):
        settings.ollama_url(url)


def test_saved_mount_and_source_are_independent(brain):
    mount, _ = brain
    assert setup.fresh_plan(mount)["source"] == "default"  # nosec B101
    assert not setup.fresh_plan(mount)["plain_import_pending"]  # nosec B101
    (mount / "notes.md").write_text("private")
    assert setup.fresh_plan(mount)["plain_import_pending"]  # nosec B101
    (mount / ".git").mkdir()
    assert not setup.fresh_plan(mount)["plain_import_pending"]  # nosec B101
    (mount / ".git").rmdir()
    assert setup.fresh_plan(mount)["source"] == "brain"  # nosec B101
    row = {"id": "my-brain", "local_path": str(mount), "federated": False}
    assert setup.source_at([row], mount) == "my-brain"  # nosec B101
    for rows in (
        [row, {**row, "id": "other"}],
        [{**row, "archived": True}],
        [{**row, "mirror_read_only": True}],
        [{**row, "id": "--force"}],
    ):
        with pytest.raises(settings.SetupError):
            setup.source_at(rows, mount)
    assert not (mount / ".git").exists()  # nosec B101
    (mount / ".gbrain-owner.json").touch()
    with pytest.raises(settings.SetupError):
        setup.fresh_plan(mount)


def test_existing_database_without_config_is_not_initialized(brain, monkeypatch):
    monkeypatch.setattr(setup, "sql", lambda _: "11")
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected init"))
    with pytest.raises(setup.SetupError, match="Existing database"):
        setup.main()
    assert not (brain[1] / "ready").exists()  # nosec B101


@pytest.mark.parametrize("extra", [[], [{"id": "brain", "local_path": None}]])
def test_incomplete_older_install_preserves_internal_brain(brain, monkeypatch, extra):
    mount, run = brain
    setup.save(setup.home() / "config.json", {"engine": "postgres"})
    monkeypatch.setattr(setup, "sql", lambda _: "t")
    monkeypatch.setattr(
        setup,
        "sources",
        lambda: [
            *extra,
            {"id": "default", "local_path": str(setup.home() / "content/old/default")},
        ],
    )
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected write"))
    setup.main()
    assert not list(mount.iterdir()) and not (run / "ready").exists()  # nosec B101
    assert (
        setup.read(setup.home() / "aio-status.json")["state"] == "unregistered_mount"
    )  # nosec B101


def test_unbound_rows_never_mask_a_moved_source(brain):
    internal = {
        "id": "default",
        "local_path": str(setup.home() / "content/old/default"),
    }
    unbound = {"id": "notes", "local_path": None}
    for rows in (
        [unbound],
        [unbound, {**internal, "archived": True}],
        [unbound, {**internal, "mirror_read_only": True}],
        [internal, {"id": "field"}],
        [internal, {"id": "field", "local_path": ""}],
        [internal, {"id": "field", "local_path": "/old/Documents"}],
        [internal, {"id": "field", "local_path": "/my-brain"}],
    ):
        assert not setup.internal_only(rows)  # nosec B101


def test_plain_folder_waits_for_explicit_acceptance(brain, monkeypatch):
    mount, run = brain
    note = mount / "prior.md"
    note.write_text("original\n")
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    monkeypatch.setattr(setup, "sql", lambda q: "0" if "pg_tables" in q else "t")
    row = {"id": "brain", "local_path": str(mount)}
    monkeypatch.setattr(setup, "sources", lambda: [row])
    monkeypatch.setattr(setup, "verify_writer", lambda *args: str(mount))

    def fake(*args):
        if args[0] == "init":
            setup.save(
                setup.home() / "config.json",
                {
                    "engine": "postgres",
                    "schema_pack": "gbrain-everything",
                    "embedding_model": settings.PRESET,
                    "embedding_dimensions": 768,
                },
            )

    monkeypatch.setattr(setup, "cli", fake)
    setup.main()
    setup.main()
    status = setup.home() / "aio-status.json"
    journal = setup.home() / "aio-setup.json"
    before = journal.read_bytes()
    assert setup.read(status) == {
        "state": "awaiting_import",
        "source": "brain",
    }  # nosec B101
    assert not any(
        (run / p).exists() for p in ("source", "path", "ready", "scheduled")
    )  # nosec B101
    assert note.read_bytes() == b"original\n"  # nosec B101
    with pytest.raises(setup.SetupError):
        index.index("brain")
    row["id"] = "my-brain"
    with pytest.raises(setup.SetupError):
        setup.main(approve=True)
    row["id"] = "brain"
    (mount / ".git").mkdir()
    with pytest.raises(setup.SetupError):
        setup.main(approve=True)
    (mount / ".git").rmdir()
    assert journal.read_bytes() == before  # nosec B101
    with monkeypatch.context() as scoped:
        scoped.setattr(setup, "verify_writer", lambda *args: str(mount.parent))
        with pytest.raises(setup.SetupError):
            setup.main(approve=True)
    setup.main(approve=True)
    assert not (run / "ready").exists()  # nosec B101
    setup.main()
    assert (run / "scheduled").exists()  # nosec B101
    with pytest.raises(setup.SetupError):
        setup.main(approve=True)
    assert (run / "ready").read_text().strip() == "brain"  # nosec B101
    assert (setup.home() / "need-first-sync").is_file()  # nosec B101


def test_resumes_without_overwriting_existing_options(brain, monkeypatch):
    mount, run = brain
    called = []

    def command(*argv):
        called.append(argv)
        if argv[0] == "init":
            setup.save(
                setup.home() / "config.json",
                {
                    "engine": "postgres",
                    "embedding_model": settings.PRESET,
                    "embedding_dimensions": 768,
                    "schema_pack": "gbrain-everything",
                },
            )
        if (
            argv[:3] == ("config", "set", "mcp.publish_advisor")
            and called.count(argv) == 1
        ):
            raise setup.SetupError("interrupted")

    monkeypatch.setattr(setup, "sql", lambda q: "0" if "pg_tables" in q else "t")
    monkeypatch.setattr(setup, "cli", command)
    monkeypatch.setattr(setup, "verify_writer", lambda *args: str(mount))
    monkeypatch.setattr(
        setup, "sources", lambda: [{"id": "default", "local_path": str(mount)}]
    )
    with pytest.raises(setup.SetupError, match="interrupted"):
        setup.main()
    assert (
        not (run / "ready").exists() and not (setup.home() / "need-first-sync").exists()
    )  # nosec B101
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://local/v1")
    setup.main()
    assert (run / "ready").read_text().strip() == "default"  # nosec B101
    assert (setup.home() / "need-first-sync").is_file()  # nosec B101
    assert len([a for a in called if a[0] == "init"]) == 1  # nosec B101
    assert called.count(("sources", "default", "default")) == 1  # nosec B101
    assert (
        called.count(("config", "set", "mcp.publish_skills", "true")) == 1
    )  # nosec B101
    assert not (run / "scheduled").exists()  # nosec B101
    monkeypatch.setenv("EMBEDDING_MODEL", "none")
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    before = called.copy()
    setup.main()
    assert called == before and (run / "scheduled").exists()  # nosec B101


@pytest.mark.parametrize(
    "issue",
    ["recreate", "missing", "conflict", "symlink", "other_writer", "fenced", "fraud"],
)
def test_real_reservation_bytes_are_required(brain, monkeypatch, issue):
    mount, run = brain
    source = "retained"
    saved = setup.home() / "persistence/source-parent-reservation.json"
    live = setup.reservation(mount)
    record = {
        "root": str(mount),
        "version": 1,
        "brainId": "db",
        "worktreeId": "tree",
        "token": secrets.token_hex(16),
    }
    setup.save(mount / ".gbrain-owner.json", record)
    setup.save(
        setup.home() / "config.json", {"engine": "postgres", "chat_model": "legacy"}
    )
    data = json.dumps({**record, "hostId": "host"}).encode()
    setup.atomic(saved, data)
    if issue == "conflict":
        setup.atomic(live, b'{"token":"other"}')
    if issue == "missing":
        saved.unlink()
    if issue == "symlink":
        live.symlink_to(saved)
    if issue == "fraud":
        setup.save(saved, {**record, "hostId": "host", "brainId": "unrelated"})
    binding = {
        "source_id": source,
        "state": "active",
        "owner_host_id": "host",
        "worktree_id": "tree",
        "local_path": str(mount),
    }
    doc = {
        "enabled": True,
        "admin_lock": {"locked": False},
        "brain_id": "db",
        "bindings": [binding],
        "local_host_id": "other" if issue == "other_writer" else "host",
        "onboarding": {
            "sources": [
                {
                    "source_id": source,
                    "state": "recovery_required" if issue == "fenced" else "ready",
                }
            ]
        },
    }
    monkeypatch.setattr(setup, "sql", lambda _: "t")
    monkeypatch.setattr(
        setup, "sources", lambda: [{"id": source, "local_path": str(mount)}]
    )

    def only_status(*args):
        assert args == ("sources", "writer", "status", source, "--json")  # nosec B101
        return json.dumps(doc)

    monkeypatch.setattr(setup, "cli", only_status)
    setup.main()
    assert (run / "ready").exists() == (issue == "recreate")  # nosec B101
    if issue == "recreate":
        assert (run / "scheduled").exists() and (
            run / "source"
        ).read_text().strip() == source  # nosec B101
        assert (
            live.read_bytes() == data and (live.stat().st_mode & 0o777) == 0o600
        )  # nosec B101
    elif issue == "conflict":
        assert live.read_bytes() == b'{"token":"other"}'  # nosec B101
    elif issue == "symlink":
        assert live.is_symlink()  # nosec B101
    elif issue != "fenced":
        assert not live.exists()  # nosec B101


def test_import_launcher_can_run_outside_the_service_supervisor():
    launcher = (LIB.parent / "bin/gbrain-first-boot").read_text()
    assert launcher.startswith("#!/bin/bash\n")  # nosec B101
    assert launcher.index("load_runtime") < launcher.index("gbrain_as")  # nosec B101
    assert 'gbrain_setup.py "$@"' in launcher  # nosec B101
    assert launcher.rstrip().endswith('setup "$@"')  # nosec B101


def test_fixed_legacy_parent_name():
    target = hashlib.sha256(b"/my-brain").hexdigest()
    launcher = (LIB.parent / "bin/gbrain-first-boot").read_text()
    assert f'ln -T "${{tmp}}" /.gbrain-owner-{target}.json' in launcher  # nosec B101


@pytest.mark.parametrize(
    "issue",
    [
        "partial",
        "held",
        "failed",
        "waived",
        "wrong_source",
        "missing",
        "wrong_width",
        "catch_up",
        "success",
    ],
)
def test_index_requires_confirmed_sync_and_vectors(brain, monkeypatch, issue):
    marker = setup.home() / "need-first-sync"
    marker.touch()
    setup.save(setup.home() / "aio-setup.json", {"source": "selected"})
    setup.save(
        setup.home() / "config.json",
        {"embedding_model": settings.PRESET, "embedding_dimensions": 768},
    )
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://fixture/v1")
    receipt = {
        "sync_status": "synced",
        "source_id": "selected",
        "watermark": {"source_id": "selected", "pending": {}},
    }
    if issue == "held":
        receipt["watermark"]["pending"]["held_files"] = 1
    if issue == "waived":
        receipt["drain"] = {"waived": 1}
    if issue in ("partial", "failed"):
        receipt["sync_status"] = issue
    if issue == "wrong_source":
        receipt["source_id"] = "other"
    commands = []

    def cli(*args, **kwargs):
        commands.append(args)
        if args[0] == "sync":
            assert (
                args[1:3] == ("--source", "selected") and "--no-embed" in args
            )  # nosec B101
            return json.dumps(receipt)
        if args[0] == "providers":
            return "1024 dims" if issue == "wrong_width" else "768 dims"
        assert args == (
            "embed",
            "--stale",
            "--source",
            "selected",
            "--catch-up",
            "--include-null-signature",
        )  # nosec B101

    monkeypatch.setattr(index, "cli", cli)

    def coverage(sid):
        assert sid == "selected"  # nosec B101
        missing = issue == "missing" or (
            issue == "catch_up" and not any(a[0] == "embed" for a in commands)
        )
        return {
            "chunks": 2,
            "missing": int(missing),
            "min_width": 768,
            "max_width": 768,
            "unchunked": 0,
        }

    monkeypatch.setattr(index, "coverage", coverage)
    if issue in ("success", "catch_up"):
        index.index("selected")
        assert not marker.exists()  # nosec B101
        assert (
            setup.read(setup.home() / "aio-status.json")["state"] == "indexed"
        )  # nosec B101
    else:
        with pytest.raises(setup.SetupError):
            index.index("selected")
        assert marker.exists()  # nosec B101


def test_runtime_values_cannot_be_evaluated_as_commands(tmp_path):
    line = next(
        x
        for x in (REPO_ROOT / "rootfs/etc/cont-init.d/01-bootstrap.sh")
        .read_text()
        .splitlines()
        if x.startswith("runtime()")
    )
    data = "one='quoted space',two=$(touch unexpected)\nthree=$HOME"
    test = line + '\nruntime SETTING "$1" > emitted\n. ./emitted\nprintf %s "$SETTING"'
    result = subprocess.run(  # nosec B603 - fixed test harness, values are arguments
        ["/bin/bash", "-euc", test, "_", data],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        check=True,
    )
    assert (
        result.stdout == data and not (tmp_path / "unexpected").exists()
    )  # nosec B101


def test_same_source_defaults_in_compose_and_example():
    compose = (REPO_ROOT / "compose.yaml").read_text()
    example = (REPO_ROOT / ".env.example").read_text()
    assert compose.count("}:/data/aio") == 1  # nosec B101
    for name in (
        "CHAT_PROVIDER",
        "CHAT_MODEL",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIMENSIONS",
        "OLLAMA_BASE_URL",
        "AIO_BACKGROUND_TASKS",
    ):
        assert f"{name}=" in example.splitlines()  # nosec B101
        assert name + ": ${" + name + ":-}" in compose  # nosec B101
    for deprecated in (
        "SOURCE_NAME",
        "v0.46.14",
        "GBRAIN_GIT_SHA",
        "deepseek-v4-flash:cloud",
    ):
        assert deprecated not in compose + example  # nosec B101


@pytest.mark.parametrize(
    ("reason", "limit"),
    [
        ("Files changed during copy", 3),
        ("Linked or special file found", 1),
        ("pg_verifybackup", 1),
        ("unknown", 1),
    ],
)
def test_recovery_snapshot_fails_closed(monkeypatch, reason, limit):
    from tests.integration import test_container_runtime as runtime

    class Recovery:
        attempts = 0

        def exec(self, command, *, check):
            if command == "aio backup create":
                self.attempts += 1
                return subprocess.CompletedProcess(command, 1, "", reason)
            assert (
                "test aio-status.json -nt /run/gbrain-aio/ready" in command
            )  # nosec B101
            return subprocess.CompletedProcess(
                command, 0, '{"state":"waiting_for_ollama","source":"default"}', ""
            )

    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: None)
    case = Recovery()
    with pytest.raises(pytest.fail.Exception, match="Backup failed"):
        runtime._backup_after_sync(case)
    assert case.attempts == limit  # nosec B101
