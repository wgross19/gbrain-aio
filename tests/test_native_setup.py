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
    # Load the lazy legacy access dependency while the bundled library is on sys.path.
    importlib.import_module("gbrain_schema")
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
        "OLLAMA_API_KEY",
        "TOGETHER_API_KEY",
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
    monkeypatch.setattr(index, "sql", lambda _: "")
    (setup.home() / "persistence").mkdir(parents=True)
    mount.mkdir(parents=True)
    run.mkdir()
    return mount, run


def fresh_database(query, **_):
    if "SELECT COALESCE(json_agg(id)" in query:
        return "[]"
    if "pg_tables" in query:
        return "0"
    if "sources.default" in query:
        return "unset"
    return "t"


def test_sql_uses_only_the_bundled_database(brain, monkeypatch):
    monkeypatch.setenv(
        "GBRAIN_DATABASE_URL",
        "postgresql://fixture:temporary@127.0.0.1:5432/localbrain",
    )
    monkeypatch.setenv("PGHOSTADDR", "192.0.2.1")
    monkeypatch.setenv("PGSERVICE", "unrelated")

    def command(*args, **kwargs):
        env = kwargs["env"]
        assert args[0] == "psql" and "-XAtqw" in args  # nosec B101
        assert (
            env["PGHOST"] == "127.0.0.1" and env["PGDATABASE"] == "localbrain"
        )  # nosec B101
        assert not {"PGHOSTADDR", "PGSERVICE"} & env.keys()  # nosec B101
        assert "temporary" not in str(args)  # nosec B101
        return "ok\n"

    monkeypatch.setattr(setup, "command", command)
    assert setup.sql("SELECT 1") == "ok"  # nosec B101


@pytest.mark.parametrize(
    "invalid",
    [
        {"EMBEDDING_DIMENSIONS": "1024"},
        {"EMBEDDING_MODEL": "none", "EMBEDDING_DIMENSIONS": "768"},
        {"CHAT_PROVIDER": "ollama", "CHAT_MODEL": "gemma3:4b"},
        {"GBRAIN_EXTRA_CONFIG": "mcp.token=private"},
    ],
)
def test_fresh_options_are_validated_before_state_exists(tmp_path, invalid):
    home = tmp_path / "home"

    def preflight():
        return subprocess.run(  # nosec B603 - fixed Python settings entry point
            [sys.executable, "-I", str(LIB / "gbrain_settings.py"), str(home)],
            cwd=tmp_path,
            env=invalid,
            timeout=10,
            text=True,
            capture_output=True,
            check=False,
        )

    result = preflight()
    assert result.returncode and not result.stdout and result.stderr  # nosec B101
    assert "private" not in result.stderr and not home.exists()  # nosec B101
    (home / ".gbrain").mkdir(parents=True)
    path = home / ".gbrain/config.json"
    setup.save(path, {"engine": "postgres", "embedding_disabled": True})
    saved = path.read_bytes()
    result = preflight()
    assert result.returncode == 0 and result.stdout == "0:\n"  # nosec B101
    assert path.read_bytes() == saved  # nosec B101
    path.unlink()
    path.symlink_to("missing")
    assert preflight().returncode != 0  # nosec B101


def test_only_provider_probe_bypasses_template_endpoint_reload(monkeypatch):
    calls = []

    def command(*args, **kwargs):
        calls.append(args)

    monkeypatch.setattr(setup, "command", command)
    setup.cli(
        "providers",
        "test",
        "--touchpoint",
        "embedding",
        env={"OLLAMA_BASE_URL": "http://db/v1"},
    )
    setup.cli("providers", "list")
    assert calls == [
        (
            "bun",
            "run",
            "/opt/gbrain/src/cli.ts",
            "providers",
            "test",
            "--touchpoint",
            "embedding",
        ),
        ("gbrain", "providers", "list"),
    ]  # nosec B101


def test_only_fixed_schema_commands_can_bypass_the_cli(monkeypatch):
    seen = []

    def run(args, **kwargs):
        seen.append(args)
        return subprocess.CompletedProcess(args, 0, stdout="ok")

    monkeypatch.setattr(setup.subprocess, "run", run)
    program = ("bun", "run", "/opt/gbrain/src/cli.ts")
    approved = [
        (*program, "apply-migrations", "--list", "--json", "--require-db"),
        (*program, "init", "--migrate-only", "--json"),
        (*program, "providers", "test", "--touchpoint", "embedding"),
    ]
    for argv in approved:
        assert setup.command(*argv) == "ok"  # nosec B101
    for argv in (
        (*program, "apply-migrations", "--yes"),
        (*program, "apply-migrations", "--list", "--json"),
        (*program, "init"),
        (*program, "init", "--migrate-only", "--json", "--force"),
        ("bun", "run", "/opt/gbrain/other.ts", "init", "--migrate-only", "--json"),
    ):
        with pytest.raises(setup.SetupError):
            setup.command(*argv)
    assert seen == approved  # nosec B101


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
    assert (
        not {"mcp.publish_skills", "mcp.publish_advisor"} & flags.keys()
    )  # nosec B101
    assert not any(k.startswith("decide.") for k in flags)  # nosec B101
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


@pytest.mark.parametrize(
    "host",
    [
        "127.0.0.1",
        "10.10.0.2",
        "172.16.1.1",
        "192.168.99.2",
        "[::1]",
        "[fd01::22]",
        "ollama",
        "ai.local",
        "proxy.internal",
        "custom.lan",
        "embedding.home.arpa",
    ],
)
def test_explicit_local_endpoint_enables_native_probe(host):
    env = {"OLLAMA_BASE_URL": f"http://{host}:11434/v1"}
    assert "--skip-embed-check" not in settings.fresh_options(env)[0]  # nosec B101


@pytest.mark.parametrize(
    "model,host,credential",
    [
        ("openai:text-embedding-3-small", "localhost", False),
        (settings.PRESET, "ollama.com", False),
        (settings.PRESET, "ollama.example.org", False),
        (settings.PRESET, "8.8.8.8", False),
        (settings.PRESET, "127.0.0.1", True),
        ("ollama:example:cloud", "127.0.0.1", False),
        ("ollama:example-cloud", "127.0.0.1", False),
    ],
)
def test_manual_embeddings_do_not_probe_or_send_text(
    brain, monkeypatch, model, host, credential
):
    env = {"EMBEDDING_MODEL": model, "OLLAMA_BASE_URL": f"http://{host}:11434/v1"}
    if credential:
        env["OLLAMA_API_KEY"] = secrets.token_hex(24)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    args, _ = settings.fresh_options(env)
    assert "--skip-embed-check" in args and model in args  # nosec B101
    marker = pending_index(model=model)

    def cli(*args, **kwargs):
        if args[0] == "migrate":
            return json.dumps(embedding_status(model))
        assert args[0] == "sync" and "--no-embed" in args  # nosec B101
        return json.dumps(synced())

    monkeypatch.setattr(index, "cli", cli)
    index.index("selected")
    assert not marker.exists()  # nosec B101
    assert setup.read(setup.home() / "aio-status.json") == {
        "source": "selected",
        "state": "manual_embeddings",
    }  # nosec B101


@pytest.mark.parametrize("override", ["file", "db", "cloud", "changed"])
def test_provider_probe_honors_native_routing(brain, monkeypatch, override):
    marker = pending_index()
    path = setup.home() / "config.json"
    config = setup.read(path)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://fallback:11434/v1")
    if override == "file":
        setup.save(
            path, {**config, "provider_base_urls": {"ollama": "http://file:11434/v1"}}
        )
    database = (
        "https://hosted.example.org/v1" if override == "cloud" else "http://db:11434/v1"
    )

    def sql(query):
        assert "provider_base_urls.ollama" in query  # nosec B101
        return database

    def cli(*args, **kwargs):
        nonlocal database
        if args[0] == "migrate":
            return json.dumps(embedding_status())
        if args[0] == "sync":
            return json.dumps(synced())
        assert args[0] == "providers" and override != "cloud"  # nosec B101
        expected = "http://file:11434/v1" if override == "file" else database
        assert kwargs["env"]["OLLAMA_BASE_URL"] == expected  # nosec B101
        if override == "changed":
            database = "https://hosted.example.org/v1"
        return "768 dims"

    monkeypatch.setattr(index, "cli", cli)
    monkeypatch.setattr(index, "sql", sql)
    monkeypatch.setattr(
        index,
        "coverage",
        lambda *_: {"chunks": 0, "missing": int(override == "changed"), "unchunked": 0},
    )
    if override == "changed":
        with pytest.raises(setup.SetupError, match="Provider changed"):
            index.index("selected")
        assert marker.exists()  # nosec B101
    else:
        index.index("selected")
        result = setup.read(setup.home() / "aio-status.json")["state"]
        assert result == (
            "manual_embeddings" if override == "cloud" else "empty"
        )  # nosec B101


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


def test_new_together_redirect_never_receives_a_real_credential():
    env = {
        "CHAT_PROVIDER": "together",
        "CHAT_MODEL": "local",
        "OLLAMA_BASE_URL": "http://ollama:11434",
        "TOGETHER_API_KEY": secrets.token_hex(24),
    }
    for function, args in (
        (settings.runtime_endpoint, ({}, env)),
        (settings.fresh_options, (env,)),
        (settings.first_install_file, ({}, env)),
    ):
        with pytest.raises(setup.SetupError) as exc:
            function(*args)
        assert env["TOGETHER_API_KEY"] not in str(exc.value)  # nosec B101
    existing = {
        "chat_model": "together:chosen",
        "provider_base_urls": {"together": "https://saved.example.org/v1"},
    }
    assert settings.runtime_endpoint(existing, env)[1] is True  # nosec B101
    env["TOGETHER_API_KEY"] = "ollama"
    assert settings.runtime_endpoint({}, env)[1] is True  # nosec B101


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
    with pytest.raises(setup.SetupError):
        setup.fresh_plan(mount)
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


@pytest.mark.parametrize("issue", ["linked", "unborn", "empty", "populated", "removed"])
def test_incomplete_git_never_bypasses_plain_consent(brain, monkeypatch, issue):
    mount, _ = brain
    note = mount / "prior.md"
    note.write_bytes(b"unchanged\r\n")
    git = mount / ".git"
    if issue == "linked":
        git.write_text("gitdir: /elsewhere")
    else:
        git.mkdir()
        (git / "HEAD").write_text("ref: refs/heads/main\n")

    def inspect(*args, **kwargs):
        assert args[0] == "git" and str(mount) in args  # nosec B101
        if "rev-parse" in args:
            assert args[-1] == "HEAD:./"  # nosec B101
            if issue == "unborn":
                raise setup.SetupError("unborn")
            return ("0" if issue == "empty" else "1") * 40
        assert "hash-object" in args and kwargs["stdin"] == ""  # nosec B101
        return "0" * 40

    monkeypatch.setattr(setup, "command", inspect)
    if issue in ("populated", "removed"):
        state = setup.fresh_plan(mount)
        assert not state["plain_import_pending"]  # nosec B101
        if issue == "removed":
            (git / "HEAD").unlink()
            git.rmdir()
            setup.save(setup.home() / "aio-setup.json", state)
            monkeypatch.setattr(setup, "sql", lambda *_: "0")
            monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected init"))
            with pytest.raises(setup.SetupError):
                setup.main()
    else:
        with pytest.raises(setup.SetupError):
            setup.fresh_plan(mount)
    assert note.read_bytes() == b"unchanged\r\n"  # nosec B101


@pytest.mark.parametrize("external", ["commondir", "objects/info/alternates"])
def test_shared_git_metadata_is_not_a_standalone_checkout(brain, monkeypatch, external):
    mount, _ = brain
    target = mount / ".git" / external
    target.parent.mkdir(parents=True)
    target.write_text("/elsewhere\n")
    (mount / ".git/HEAD").write_text("ref: refs/heads/main\n")
    monkeypatch.setattr(setup, "command", lambda *_: pytest.fail("unexpected command"))
    with pytest.raises(setup.SetupError, match="linked Git checkout"):
        setup.fresh_plan(mount)


@pytest.mark.parametrize("problem", ["nonempty", "empty", "default", "journal", "link"])
def test_interrupted_setup_requires_its_original_database(brain, monkeypatch, problem):
    mount, run = brain
    journal = setup.home() / "aio-setup.json"
    config = setup.home() / "config.json"
    setup.save(journal, {} if problem == "journal" else setup.fresh_plan(mount))
    if problem == "link":
        config.symlink_to("missing")
    elif problem in ("empty", "default"):
        setup.save(
            config,
            {
                "engine": "postgres",
                "schema_pack": "gbrain-everything",
                "embedding_model": settings.PRESET,
                "embedding_dimensions": 768,
            },
        )

    def sql(query, **kwargs):
        if "pg_tables" in query:
            return "30" if problem == "nonempty" else "0"
        if "sources.default" in query:
            return "f"
        return "f" if problem == "empty" else "t"

    monkeypatch.setattr(setup, "sql", sql)
    monkeypatch.setattr(
        setup, "sources", lambda: [{"id": "default", "local_path": str(mount)}]
    )
    monkeypatch.setattr(setup, "verify_writer", lambda *_: str(mount))
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected mutation"))
    original = journal.read_bytes()
    with pytest.raises(setup.SetupError):
        setup.main()
    assert (
        not (run / "ready").exists() and journal.read_bytes() == original
    )  # nosec B101


@pytest.mark.parametrize(
    "changed",
    ["active", "saved", "owner", "managed", "populated", "unborn"],
)
def test_interrupted_setup_rechecks_new_writer_evidence(brain, monkeypatch, changed):
    mount, run = brain
    note = mount / "prior.md"
    if changed not in ("populated", "unborn"):
        note.write_bytes(b"original\r\n")
    state = setup.fresh_plan(mount)
    journal = setup.home() / "aio-setup.json"
    setup.save(journal, state)
    if changed == "unborn":
        (mount / ".git").mkdir()
        (mount / ".git/HEAD").write_text("ref: refs/heads/main\n")
        with pytest.raises(setup.SetupError):
            setup.verify_import(state, mount)
        # An already configured journal from the prior Git setup can still
        # describe an unborn checkout. Never initialize a second time.
        del state["empty_root"]
        setup.verify_import(state, mount)
        return
    if changed == "populated":
        setup.save(setup.home() / "config.json", {"engine": "postgres"})
        note.write_bytes(b"original\r\n")
    else:
        records = {
            "active": setup.reservation(mount),
            "saved": setup.home() / "persistence/source-parent-reservation.json",
            "owner": mount / ".gbrain-owner.json",
            "managed": mount / ".gbrain-managed",
        }
        records[changed].touch()
    monkeypatch.setattr(
        setup, "sql", lambda *_: pytest.fail("unexpected database call")
    )
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected init"))
    with pytest.raises(setup.SetupError):
        setup.main()
    assert note.read_bytes() == b"original\r\n"  # nosec B101
    assert setup.read(journal) == state and not (run / "ready").exists()  # nosec B101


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


def test_internal_content_is_never_an_import_source(brain, monkeypatch):
    mount, run = brain
    mount.rmdir()
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    monkeypatch.setattr(setup, "sql", fresh_database)
    owned = setup.home() / "content/fixture/default"
    owned.mkdir(parents=True)
    row = {"id": "default", "local_path": str(owned)}
    monkeypatch.setattr(setup, "sources", lambda: [row])
    monkeypatch.setattr(setup, "verify_writer", lambda *args: str(owned))

    def native(*args):
        if args[0] == "init":
            assert "--content-root" not in args and "--git" not in args  # nosec B101
            setup.save(
                setup.home() / "config.json",
                {
                    "engine": "postgres",
                    "schema_pack": "gbrain-everything",
                    "embedding_model": settings.PRESET,
                    "embedding_dimensions": 768,
                },
            )

    monkeypatch.setattr(setup, "cli", native)
    monkeypatch.setattr(index, "cli", lambda *_: pytest.fail("unexpected sync"))
    for _ in range(2):
        setup.main()
        index.index("default")
        assert (run / "ready").read_text().strip() == "default"  # nosec B101
        assert (
            not setup.pending_import() and not (run / "scheduled").exists()
        )  # nosec B101
        assert (setup.home() / "need-first-doctor").is_file()  # nosec B101
        assert setup.read(setup.home() / "aio-status.json") == {
            "state": "internal_configuration",
            "source": "default",
        }  # nosec B101


def test_missing_mount_never_falls_back_to_internal_default(brain, monkeypatch):
    mount, run = brain
    setup.save(
        setup.home() / "aio-setup.json",
        {
            "version": 1,
            "phase": "configured",
            "mount": str(mount),
            "source": "brain",
            "plain_import_pending": False,
            "sync": "complete",
        },
    )
    mount.rmdir()
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected command"))
    with pytest.raises(setup.SetupError, match="Missing original source mount"):
        setup.main()
    assert not (run / "ready").exists()  # nosec B101


@pytest.mark.parametrize("issue", ["missing", "link", "external", "root"])
def test_internal_mode_requires_an_existing_native_content_root(brain, issue):
    mount, _ = brain
    mount.rmdir()
    content = setup.home() / "content"
    content.mkdir()
    owned = content / "default"
    rows = [{"id": "default", "local_path": str(owned)}]
    if issue == "external":
        owned.mkdir()
        rows.append({"id": "secret", "local_path": "/legacy"})
    if issue == "link":
        actual = content / "other"
        actual.mkdir()
        owned.symlink_to(actual)
    if issue == "root":
        rows[0]["local_path"] = str(content)
    assert setup.source_at(rows, mount) is None  # nosec B101


@pytest.fixture()
def unregistered_library(brain, monkeypatch):
    mount, run = brain
    note = mount / "prior.md"
    note.write_bytes(b"private text\r\n")
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:11434/v1")
    monkeypatch.setattr(setup, "sql", fresh_database)
    rows = [
        {
            "id": "default",
            "local_path": str(setup.home() / "content/default"),
            "page_count": 0,
        }
    ]
    monkeypatch.setattr(setup, "sources", lambda: rows)
    monkeypatch.setattr(setup, "verify_writer", lambda *_: str(mount))
    calls = []

    def native(*args):
        calls.append(args)
        if args[0] == "init":
            assert (
                "--skip-embed-check" in args and "--content-root" not in args
            )  # nosec B101
            setup.save(
                setup.home() / "config.json",
                {
                    "engine": "postgres",
                    "schema_pack": "gbrain-everything",
                    "embedding_model": settings.PRESET,
                    "embedding_dimensions": 768,
                },
            )
        if args[:2] == ("sources", "add"):
            assert args[2:] == (
                "brain",
                "--path",
                str(mount),
                "--no-federated",
            )  # nosec B101
            rows.append({"id": "brain", "local_path": str(mount), "federated": False})
            (mount / ".gbrain-owner.json").write_text("fixture")
            if (mount / ".git").is_dir():
                (mount / ".git/gbrain-managed.json").touch()
            else:
                (mount / ".gbrain-managed").touch()

    monkeypatch.setattr(setup, "cli", native)
    return mount, run, note, rows, calls


@pytest.mark.parametrize("kind", ["plain", "git"])
def test_first_registration_requires_reviewed_content(
    unregistered_library, monkeypatch, capsys, kind
):
    mount, run, note, rows, calls = unregistered_library
    if kind == "git":
        (mount / ".git").mkdir()
        (mount / ".git/HEAD").write_text("fixture")
        monkeypatch.setattr(setup, "git_tree", lambda *_: "1" * 40)
    original = sorted(mount.rglob("*"))
    journal = setup.home() / "aio-setup.json"
    for _ in range(2):
        setup.main()
        assert len(calls) == 1 and len(rows) == 1  # nosec B101
        assert setup.read(journal)["phase"] == "review"  # nosec B101
        assert (run / "awaiting-import").exists()  # nosec B101
        assert not setup.pending_import()  # nosec B101
        with pytest.raises(setup.SetupError):
            index.index("brain")
        assert not any(
            (run / name).exists()
            for name in ("source", "ready", "path", "scheduled", "verified")
        )  # nosec B101
        with pytest.raises(setup.SetupError):
            setup.main(approve=True)
        setup.main(review=True)
        output = capsys.readouterr().out
        receipt = json.loads(output)
        assert "private text" not in output and "prior.md" not in output  # nosec B101
        assert receipt["kind"] == kind and receipt["files"] == (
            1 if kind == "plain" else 2
        )  # nosec B101
        assert len(receipt["sha256"]) == 64  # nosec B101
        assert sorted(mount.rglob("*")) == original  # nosec B101
        assert setup.read(journal)["review"] == receipt  # nosec B101
    with pytest.raises(setup.SetupError):
        setup.main(accept="0" * 64)
    setup.main(accept=receipt["sha256"])
    assert setup.read(journal)["phase"] == "accepted" and len(calls) == 1  # nosec B101
    assert sorted(mount.rglob("*")) == original  # nosec B101
    with pytest.raises(setup.SetupError):
        setup.main(accept=receipt["sha256"])
    setup.main()
    assert setup.read(journal)["phase"] == "configured"  # nosec B101
    assert (run / "ready").read_text().strip() == "brain"  # nosec B101
    assert not (run / "awaiting-import").exists()  # nosec B101
    assert note.read_bytes() == b"private text\r\n"  # nosec B101
    setup.main()
    assert len([c for c in calls if c[:2] == ("sources", "add")]) == 1  # nosec B101


@pytest.mark.parametrize(
    "issue",
    [
        "modified",
        "renamed",
        "permissions",
        "hardlink",
        "symlink",
        "owner",
        "swapped_mount",
        "db",
        "after_approval",
        "after_registration",
    ],
)
def test_unreviewed_changes_never_trigger_import(
    unregistered_library, issue, monkeypatch
):
    mount, run, note, rows, calls = unregistered_library
    setup.main()
    setup.main(review=True)
    digest = setup.read(setup.home() / "aio-setup.json")["review"]["sha256"]
    if issue in ("after_approval", "after_registration"):
        setup.main(accept=digest)
        if issue == "after_registration":
            setup.main()
        note.write_text("changed")
        if issue == "after_approval":
            setup.main()
            assert (run / "awaiting-import").exists()  # nosec B101
            assert not (run / "ready").exists()  # nosec B101
            state = setup.read(setup.home() / "aio-setup.json")
            assert state["phase"] == "review" and "review" not in state  # nosec B101
            with pytest.raises(setup.SetupError):
                setup.main(accept=digest)
            setup.main(review=True)
            assert (
                digest
                != setup.read(setup.home() / "aio-setup.json")["review"]["sha256"]
            )  # nosec B101
        else:
            with pytest.raises(setup.SetupError):
                setup.main()
            assert not (run / "ready").exists()  # nosec B101
            monkeypatch.setattr(index, "cli", lambda *_: pytest.fail("unexpected sync"))
            with pytest.raises(setup.SetupError):
                index.index("brain")
            return
    else:
        if issue == "modified":
            note.write_bytes(b"private test\r\n")
        elif issue == "renamed":
            note.rename(mount / "newname.md")
        elif issue == "permissions":
            note.chmod(0o640 if note.stat().st_mode & 0o777 != 0o640 else 0o600)
        elif issue == "hardlink":
            (mount / "extra").hardlink_to(note)
        elif issue == "symlink":
            (mount / "extra").symlink_to(mount.parent)
        elif issue == "owner":
            setup.reservation(mount).touch()
        elif issue == "db":
            rows[0]["page_count"] = 1
        elif issue == "swapped_mount":
            old = mount.rename(mount.parent / "previous")
            mount.mkdir()
            note.write_bytes((old / note.name).read_bytes())
        with pytest.raises(setup.SetupError):
            setup.main(accept=digest)
    assert len(calls) == 1 and calls[0][0] == "init"  # nosec B101


@pytest.mark.parametrize("interrupted", ["before_add", "after_add", "settings"])
def test_registration_is_never_replayed(unregistered_library, monkeypatch, interrupted):
    mount, run, note, rows, calls = unregistered_library
    journal = setup.home() / "aio-setup.json"
    setup.main()
    setup.main(review=True)
    setup.main(accept=setup.read(journal)["review"]["sha256"])
    attempts = []
    native = setup.cli

    def fail_once(*args):
        if args[:2] == ("sources", "add"):
            attempts.append(args)
            assert setup.read(journal)["phase"] == "registering"  # nosec B101
            if interrupted == "before_add":
                raise setup.SetupError("interrupted")
            native(*args)
            if interrupted == "after_add":
                raise setup.SetupError("interrupted")
            return
        if interrupted == "settings" and args[:2] == ("config", "set"):
            raise setup.SetupError("interrupted")
        native(*args)

    with monkeypatch.context() as scoped:
        scoped.setattr(setup, "cli", fail_once)
        with pytest.raises(setup.SetupError, match="interrupted"):
            setup.main()
    assert not (run / "ready").exists() and not setup.pending_import()  # nosec B101
    with pytest.raises(setup.SetupError):
        index.index("brain")
    if interrupted == "before_add":
        with pytest.raises(setup.SetupError, match="registration incomplete"):
            setup.main()
        assert len(rows) == 1 and len(calls) == 1  # nosec B101
        assert not (mount / ".gbrain-owner.json").exists()  # nosec B101
    else:
        setup.main()
        assert len(rows) == 2 and setup.pending_import()  # nosec B101
        assert setup.read(journal)["phase"] == "configured"  # nosec B101
        assert sum(c[:2] == ("sources", "add") for c in calls) == 1  # nosec B101
    assert len(attempts) == 1 and note.read_bytes() == b"private text\r\n"  # nosec B101


@pytest.mark.parametrize("routing", ["selected", "conflict"])
def test_interrupted_registration_preserves_an_explicit_native_default(
    unregistered_library, monkeypatch, routing
):
    mount, run, _, _, calls = unregistered_library
    journal = setup.home() / "aio-setup.json"
    setup.main()
    setup.main(review=True)
    setup.main(accept=setup.read(journal)["review"]["sha256"])

    def read_only(query, **values):
        if "sources.default" in query:
            assert values == {"source": "brain"}  # nosec B101
            return routing
        return fresh_database(query)

    monkeypatch.setattr(setup, "sql", read_only)
    if routing == "conflict":
        with pytest.raises(setup.SetupError, match="Default source changed"):
            setup.main()
        assert not (mount / ".gbrain-owner.json").exists()  # nosec B101
        assert not (run / "ready").exists() and len(calls) == 1  # nosec B101
    else:
        setup.main()
        assert (run / "ready").read_text().strip() == "brain"  # nosec B101
    assert not any(entry[:2] == ("sources", "default") for entry in calls)  # nosec B101


def test_registered_legacy_plain_folder_still_requires_acceptance(brain, monkeypatch):
    mount, run = brain
    note = mount / "prior.md"
    note.write_text("original\n")
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama:11434/v1")
    monkeypatch.setattr(setup, "sql", fresh_database)
    row = {"id": "brain", "local_path": str(mount)}
    monkeypatch.setattr(setup, "sources", lambda: [row])
    monkeypatch.setattr(setup, "verify_writer", lambda *args: str(mount))

    setup.save(
        setup.home() / "config.json", {"engine": "postgres", "embedding_disabled": True}
    )
    setup.save(
        setup.home() / "aio-setup.json",
        {
            "version": 1,
            "phase": "configured",
            "source": "brain",
            "mount": str(mount),
            "plain_import_pending": True,
        },
    )
    (setup.home() / "need-first-sync").touch()
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected mutation"))
    setup.main()
    setup.main()
    with pytest.raises(setup.SetupError):
        setup.main(approve=True)
    setup.main(review=True)
    status = setup.home() / "aio-status.json"
    journal = setup.home() / "aio-setup.json"
    before = journal.read_bytes()
    assert setup.read(status) == {
        "state": "awaiting_import",
        "source": "brain",
    }  # nosec B101
    assert (run / "awaiting-import").is_file()  # nosec B101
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
    assert (run / "awaiting-import").is_file()  # nosec B101
    assert not (run / "ready").exists()  # nosec B101
    setup.main()
    assert not (run / "awaiting-import").exists()  # nosec B101
    assert (run / "scheduled").exists()  # nosec B101
    with pytest.raises(setup.SetupError):
        setup.main(approve=True)
    assert (run / "ready").read_text().strip() == "brain"  # nosec B101
    assert (setup.home() / "need-first-sync").is_file()  # nosec B101


@pytest.mark.parametrize(
    "evidence",
    [
        ".git/gbrain-managed.json",
        "nested/.git/gbrain-managed.json",
        "nested/.gbrain-managed",
        "nested/.gbrain-owner.json",
        ".gbrain-owner-" + "e" * 64 + ".json",
        ".gbrain-owner.json." + "a" * 36 + ".tmp",
    ],
)
def test_prior_writer_evidence_prevents_an_import(unregistered_library, evidence):
    mount, run, note, _, calls = unregistered_library
    marker = mount / evidence
    marker.parent.mkdir(exist_ok=True, parents=True)
    marker.write_text("prior writer")
    with pytest.raises(setup.SetupError, match="writer"):
        setup.main()
        setup.main(review=True)
    assert not (run / "ready").exists()  # nosec B101
    assert all(c[0] == "init" for c in calls)  # nosec B101
    assert marker.read_text() == "prior writer"  # nosec B101
    assert note.read_bytes() == b"private text\r\n"  # nosec B101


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
            argv[:3] == ("config", "set", "embedding_query_prefix")
            and called.count(argv) == 1
        ):
            raise setup.SetupError("interrupted")

    monkeypatch.setattr(setup, "sql", fresh_database)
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
        called.count(("config", "set", "mcp.skills_dir", settings.SKILLS)) == 1
    )  # nosec B101
    assert not (run / "scheduled").exists()  # nosec B101
    monkeypatch.setenv("EMBEDDING_MODEL", "none")
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    before = called.copy()
    setup.main()
    assert called == before and (run / "scheduled").exists()  # nosec B101


@pytest.mark.parametrize("mode", ["keyword", "manual", "delayed", "unavailable"])
def test_owned_empty_directory_needs_no_initial_git_or_import(brain, monkeypatch, mode):
    mount, run = brain
    commands = []
    if mode == "keyword":
        monkeypatch.setenv("EMBEDDING_MODEL", "none")
    if mode == "manual":
        monkeypatch.setenv("OLLAMA_BASE_URL", "http://fixture/v1")
        monkeypatch.setenv("OLLAMA_API_KEY", "test-only")
    monkeypatch.setattr(setup, "sql", fresh_database)
    monkeypatch.setattr(setup, "verify_writer", lambda *_: str(mount))
    monkeypatch.setattr(
        setup, "sources", lambda: [{"id": "default", "local_path": str(mount)}]
    )
    journal = setup.home() / "aio-setup.json"

    def native(*args, **kwargs):
        commands.append(args)
        if args[0] == "init":
            assert args[-3:] == ("--content-root", str(mount), "--no-git")  # nosec B101
            assert "--git" not in args and not list(mount.iterdir())  # nosec B101
            assert setup.read(journal)["initializing"] is True  # nosec B101
            setup.save(
                setup.home() / "config.json",
                {
                    "engine": "postgres",
                    "schema_pack": "gbrain-everything",
                    "embedding_model": settings.PRESET,
                    "embedding_dimensions": 768,
                    "embedding_disabled": mode == "keyword",
                },
            )
            (mount / "README.md").write_text("native packaged content\n")
        elif args[0] == "migrate":
            return json.dumps(embedding_status())
        elif args[0] == "providers":
            return "768 dims"
        elif args[0] == "embed":
            assert mode == "delayed" and "--no-images" in args  # nosec B101
        else:
            assert args[0] in ("config", "sources")  # nosec B101

    def coverage(*args):
        return {
            "chunks": 1,
            "missing": int(not any(c[0] == "embed" for c in commands)),
            "min_width": 768,
            "max_width": 768,
            "unchunked": 0,
        }

    monkeypatch.setattr(setup, "cli", native)
    monkeypatch.setattr(index, "cli", native)
    monkeypatch.setattr(index, "coverage", coverage)
    setup.main()
    assert setup.read(journal)["sync"] == "not_required"  # nosec B101
    assert (run / "ready").read_text().strip() == "default"  # nosec B101
    assert not (setup.home() / "need-graph-backfill").exists()  # nosec B101
    index.index("default")
    status = setup.home() / "aio-status.json"
    expected = {
        "keyword": "keyword_only",
        "manual": "manual_embeddings",
        "delayed": "waiting_for_ollama",
        "unavailable": "waiting_for_ollama",
    }[mode]
    assert setup.read(status)["state"] == expected  # nosec B101
    assert not any(c[0] in ("sync", "embed", "extract") for c in commands)  # nosec B101
    if mode == "delayed":
        monkeypatch.setenv("OLLAMA_BASE_URL", "http://fixture/v1")
        expected = "indexed"
    setup.main()
    index.index("default")
    assert setup.read(status)["state"] == expected  # nosec B101
    assert not (mount / ".git").exists()  # nosec B101
    assert not any(c[0] in ("sync", "extract") for c in commands)  # nosec B101
    assert sum(c[0] == "init" for c in commands) == 1  # nosec B101
    assert setup.pending_import() == (mode == "unavailable")  # nosec B101


@pytest.mark.parametrize("stage", ["early", "config", "owner"])
def test_failed_native_init_cannot_succeed_by_supervisor_retry(
    brain, monkeypatch, stage
):
    mount, run = brain
    monkeypatch.setattr(setup, "sql", fresh_database)
    calls = []

    def fail(*args):
        calls.append(args)
        if stage != "early":
            setup.save(
                setup.home() / "config.json",
                {
                    "engine": "postgres",
                    "schema_pack": "gbrain-everything",
                    "embedding_model": settings.PRESET,
                    "embedding_dimensions": 768,
                },
            )
        if stage == "owner":
            (mount / ".gbrain-owner.json").touch()
        raise setup.SetupError("failed publication")

    monkeypatch.setattr(setup, "cli", fail)
    with pytest.raises(setup.SetupError, match="failed publication"):
        setup.main()
    for _ in range(2):
        with pytest.raises(setup.SetupError, match="initialization was interrupted"):
            setup.main()
    assert len(calls) == 1 and calls[0][0] == "init"  # nosec B101
    assert not (run / "ready").exists() and not setup.pending_import()  # nosec B101
    assert setup.read(setup.home() / "aio-setup.json")["initializing"]  # nosec B101


@pytest.mark.parametrize(
    "issue",
    [
        "recreate",
        "missing",
        "conflict",
        "altered",
        "symlink",
        "other_writer",
        "fenced",
        "fraud",
        "missing_root",
        "missing_host",
        "both_hosts_missing",
        "alias",
        "oversize",
        "wrong_version_type",
        "changed_after_restore",
    ],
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
    data = json.dumps(
        {**record, "hostId": "host", "coordinationPath": "/lock"}
    ).encode()
    setup.atomic(saved, data)
    if issue == "conflict":
        setup.atomic(live, b'{"token":"other"}')
    if issue == "altered":
        setup.atomic(live, data + b"\n")
    if issue == "missing":
        saved.unlink()
    if issue == "symlink":
        live.symlink_to(saved)
    if issue == "fraud":
        setup.save(saved, {**record, "hostId": "host", "brainId": "unrelated"})
    if issue == "missing_root":
        setup.save(mount / ".gbrain-owner.json", {"version": 1})
    if issue == "missing_host":
        setup.save(saved, record)
    if issue == "oversize":
        setup.atomic(saved, data + b" " * 16384)
    if issue == "wrong_version_type":
        setup.save(saved, {**record, "hostId": "host", "version": True})
    binding = {
        "source_id": source,
        "state": "active",
        "owner_epoch": "1",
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
    if issue == "alias":
        binding["local_path"] = str(mount / ".." / mount.name)
    if issue == "both_hosts_missing":
        setup.save(saved, record)
        binding["owner_host_id"] = None
        doc["local_host_id"] = None

    def query(statement, **params):
        if statement == setup.BACKUP_BINDING:
            assert params == {"source": source}  # nosec B101
            return json.dumps(
                dict(binding, brain_id="db", coordination_path="/lock", adoption=None)
            )
        return "t"

    monkeypatch.setattr(setup, "sql", query)
    monkeypatch.setattr(
        setup, "sources", lambda: [{"id": source, "local_path": str(mount)}]
    )

    def only_status(*args):
        assert args == ("sources", "writer", "status", source, "--json")  # nosec B101
        if issue == "changed_after_restore" and live.exists():
            binding["owner_epoch"] = "2"
        return json.dumps(doc)

    monkeypatch.setattr(setup, "cli", only_status)
    setup.main()
    assert (run / "ready").exists() == (issue == "recreate")  # nosec B101
    if issue == "recreate":
        assert (
            not (run / "scheduled").exists()
            and (run / "source").read_text().strip() == source
        )  # nosec B101
        (run / "verified").touch()
        monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
        setup.main()
        assert (run / "scheduled").is_file() and not (
            run / "verified"
        ).exists()  # nosec B101
        assert (
            live.read_bytes() == data and (live.stat().st_mode & 0o777) == 0o600
        )  # nosec B101
    elif issue == "conflict":
        assert live.read_bytes() == b'{"token":"other"}'  # nosec B101
    elif issue == "altered":
        assert live.read_bytes() == data + b"\n"  # nosec B101
        assert saved.read_bytes() == data  # nosec B101
    elif issue == "symlink":
        assert live.is_symlink()  # nosec B101
    elif issue == "changed_after_restore":
        assert saved.read_bytes() == live.read_bytes() == data  # nosec B101
    elif issue != "fenced":
        assert not live.exists()  # nosec B101


@pytest.fixture
def internal_graph(brain, monkeypatch):
    mount, run = brain
    monkeypatch.setattr(setup, "HISTORIC", mount.parents[1] / "my-brain")
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    # Some host temporary directories impose their own group. Model the
    # service account that owned these receipts in the shipped containers.
    group = setup.home().stat().st_gid
    monkeypatch.setattr(setup.os, "getegid", lambda: group)
    (mount / "original.md").write_bytes(b"# Outside\r\n")
    for name in ("need-graph-backfill", "first-doctor.done", "first-sync.enqueued"):
        path = setup.home() / name
        path.touch()
        path.chmod(0o644)
    # Shipped wrappers kept only the final line of the native JSON output.
    job = setup.home() / "first-sync.job"
    job.write_bytes(b"}\n")
    job.chmod(0o644)
    setup.save(setup.home() / "config.json", {"engine": "postgres"})
    identifier = "bca4f5f1-aee7-48fe-b0e2-62dede297429"
    internal = setup.home() / "content" / identifier / "default"
    internal.mkdir(parents=True)
    (internal / "private.md").write_bytes(b"internal only\n")
    rows = [
        {
            "id": "default",
            "local_path": str(internal),
            "archived": False,
            "mirror_read_only": False,
        }
    ]
    writer = {
        "enabled": True,
        "admin_lock": {"locked": False},
        "brain_id": identifier,
        "local_host_id": "original",
        "bindings": [
            {
                "source_id": "default",
                "state": "active",
                "owner_host_id": "original",
                "worktree_id": "tree",
                "local_path": str(internal),
            }
        ],
        "onboarding": {"sources": [{"source_id": "default", "state": "ready"}]},
    }
    evidence = {"result": "t"}

    def native(*args):
        if args == ("sources", "list", "--json"):
            return json.dumps({"sources": rows})
        assert args == (
            "sources",
            "writer",
            "status",
            "default",
            "--json",
        )  # nosec B101
        return json.dumps(writer)

    def sql(query, **kwargs):
        if query == "SELECT to_regclass('public.sources') IS NOT NULL":
            return "t"
        if "SELECT COALESCE(json_agg(id)" in query:
            return "[]"
        assert kwargs == {"target": "default"}  # nosec B101
        query = query.replace(":'target'", "'default'")
        assert query.strip().startswith("SELECT EXISTS")  # nosec B101
        for condition in (
            "source_id='default'",
            "source_grant IS NULL",
            "federated_read=ARRAY['default']",
            "deleted_at IS NULL",
            "client_secret_expires_at",
            "client_secret_hash",
            "client_credentials",
            "string_to_array(scope, ' ')",
            "name='sync' AND status='dead' AND data->>'sourceId'='brain'",
            "idempotency_key='first-boot-sync:brain'",
            "status NOT IN ('completed','failed','cancelled','dead')",
            "j.name='facts-absorb' AND j.status IN ('delayed','waiting')",
            "j.queue='default' AND j.data->>'sourceId'='default'",
            "j.data->>'source'='mcp:put_page'",
            "s.id=r.source_id AND s.incarnation=r.source_incarnation",
            "r.id=(j.data->>'persistence_request_id')::uuid",
            "r.source_id='default' AND r.state='committed'",
            "j.data->>'slug'=r.slug",
            "j.idempotency_key='facts-absorb:write:' || r.id::text",
            "r.recovery IS NULL)) IS NOT TRUE",
            "key='sources.default'",
        ):
            assert condition in query  # nosec B101
        if "change" in evidence:
            evidence["change"]()
        return evidence["result"]

    monkeypatch.setattr(setup, "cli", native)
    monkeypatch.setattr(setup, "sql", sql)
    return mount, run, internal, rows, writer, evidence


@pytest.mark.parametrize("historic", [True, False])
@pytest.mark.parametrize("extra", [True, False])
def test_graph_only_preserves_scoped_clients_and_every_marker(
    internal_graph, historic, extra
):
    mount, run, internal, rows, _, _ = internal_graph
    if historic:
        mount.rename(setup.HISTORIC)
        mount.symlink_to(setup.HISTORIC, target_is_directory=True)
    if extra:
        rows.append({**rows[0], "id": "conversations", "local_path": None})

    def snapshot():
        return {
            path: (path.read_bytes(), path.stat().st_ino, path.stat().st_ctime_ns)
            for path in (*mount.iterdir(), *internal.iterdir(), *setup.home().iterdir())
            if path.is_file() and path.name != "aio-status.json"
        }

    before = snapshot()
    for _ in range(2):
        for name in (
            "ready",
            "source",
            "path",
            "verified",
            "scheduled",
            "awaiting-import",
        ):
            (run / name).touch()
        setup.main()
        assert setup.read(setup.home() / "aio-status.json") == {
            "state": "unregistered_mount",
            "graph_pending": True,
        }  # nosec B101
        assert set(run.iterdir()) == {run / "setup.lock"}  # nosec B101
        assert snapshot() == before and setup.pending_import()  # nosec B101
        assert not setup.reservation(mount.resolve()).exists()  # nosec B101
        assert not list((setup.home() / "persistence").iterdir())  # nosec B101
        with pytest.raises(setup.SetupError):
            setup.main(review=True)
        with pytest.raises(setup.SetupError, match="Legacy import paused"):
            index.index("default")
        assert snapshot() == before  # nosec B101


@pytest.mark.parametrize("phase", ["configured", "review", "accepted"])
def test_graph_exception_never_supersedes_a_setup_journal(
    internal_graph, phase, monkeypatch
):
    mount, run, _, rows, _, _ = internal_graph
    rows[0]["page_count"] = 0
    monkeypatch.setattr(setup, "sql", fresh_database)
    setup.save(
        setup.home() / "config.json",
        {
            "engine": "postgres",
            "schema_pack": "gbrain-everything",
            "embedding_model": settings.PRESET,
            "embedding_dimensions": 768,
        },
    )
    journal = setup.home() / "aio-setup.json"
    setup.save(
        journal,
        {
            **setup.fresh_plan(mount),
            "phase": phase,
            "plain_import_pending": phase != "configured",
            "initialized": True,
        },
    )
    original = journal.read_bytes()
    with pytest.raises(setup.SetupError):
        setup.main()
    assert journal.read_bytes() == original and setup.pending_import()  # nosec B101
    assert not (run / "ready").exists()  # nosec B101
    assert not (setup.home() / "aio-status.json").exists()  # nosec B101


def test_graph_authority_requires_a_successful_database_check(
    internal_graph, monkeypatch
):
    _, run, _, rows, _, _ = internal_graph

    def unavailable(query):
        if "to_regclass" in query:
            return "t"
        raise setup.SetupError("Database proof unavailable.")

    monkeypatch.setattr(setup, "sql", unavailable)
    monkeypatch.setattr(setup, "sources", lambda: rows)
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected command"))
    setup.main()
    assert (run / "awaiting-import").exists() and setup.pending_import()  # nosec B101


@pytest.mark.parametrize(
    "issue",
    (
        "need-first-sync",
        "need-first-doctor",
        "graph-backfill.done",
        "aio-migration.json",
        "graph-size",
        "graph-link",
        "graph-hardlink",
        "graph-directory",
        "graph-mode",
        "graph-owner",
        "graph-group",
        "doctor-missing",
        "doctor-link",
        "job-link",
        "job-missing",
        "job-id",
        "job-oversize",
        "enqueued-missing",
        "enqueued-size",
        "stamped",
        "managed",
        "git-managed",
        "git-linked",
        "reservation",
        "saved",
        "other-mount",
        "legacy-reservation",
        "additional-source",
        "other-path",
        "duplicate",
        "unknown-archive",
        "unknown-mirror",
        "wrong-brain",
        "inactive",
        "other-binding",
        "mode-problem",
        "other-host",
        "locked",
        "copied",
        "unready",
        "query-denied",
        "ambiguous-query",
        "sync-appeared",
        "changed-marker",
        "changed-binding",
        "journal-appeared",
    ),
)
def test_uncertain_graph_state_keeps_http_and_all_services_held(
    internal_graph, issue, monkeypatch
):
    mount, run, internal, rows, writer, evidence = internal_graph
    graph = setup.home() / "need-graph-backfill"
    doctor = setup.home() / "first-doctor.done"
    binding = writer["bindings"][0]
    if issue in (
        "need-first-sync",
        "need-first-doctor",
        "graph-backfill.done",
        "aio-migration.json",
    ):
        (setup.home() / issue).symlink_to("missing")
    elif issue == "graph-size":
        graph.write_bytes(b"old")
    elif issue == "graph-link":
        graph.unlink()
        graph.symlink_to(doctor)
    elif issue == "graph-hardlink":
        (setup.home() / "other").hardlink_to(graph)
    elif issue == "graph-directory":
        graph.unlink()
        graph.mkdir()
    elif issue == "graph-mode":
        graph.chmod(0o664)
    elif issue == "graph-owner":
        monkeypatch.setattr(setup.os, "geteuid", lambda: graph.stat().st_uid + 1)
    elif issue == "graph-group":
        monkeypatch.setattr(setup.os, "getegid", lambda: graph.stat().st_gid + 1)
    elif issue == "doctor-missing":
        doctor.unlink()
    elif issue == "doctor-link":
        doctor.unlink()
        doctor.symlink_to(graph)
    elif issue == "job-link":
        (setup.home() / "first-sync.job").unlink()
        (setup.home() / "first-sync.job").symlink_to(graph)
    elif issue == "job-missing":
        (setup.home() / "first-sync.job").unlink()
    elif issue == "job-id":
        (setup.home() / "first-sync.job").write_bytes(b"1\n")
    elif issue == "job-oversize":
        (setup.home() / "first-sync.job").write_bytes(b"}\nmore\n")
    elif issue == "enqueued-missing":
        (setup.home() / "first-sync.enqueued").unlink()
    elif issue == "enqueued-size":
        (setup.home() / "first-sync.enqueued").write_bytes(b"1")
    elif issue == "stamped":
        (mount / ".gbrain-owner.json").touch()
    elif issue == "managed":
        (mount / ".gbrain-managed").touch()
    elif issue == "git-managed":
        (mount / ".git").mkdir()
        (mount / ".git/gbrain-managed.json").touch()
    elif issue == "git-linked":
        (mount / ".git").write_text("gitdir: ../another\n")
    elif issue == "reservation":
        setup.reservation(mount).touch()
    elif issue == "saved":
        (setup.home() / "persistence/source-parent-reservation.json").touch()
    elif issue in ("other-mount", "legacy-reservation"):
        other = (
            setup.HISTORIC if issue == "legacy-reservation" else mount.parent / "other"
        )
        mount.rename(other)
        mount.symlink_to(other, target_is_directory=True)
        if issue == "legacy-reservation":
            setup.reservation(mount).touch()
    elif issue == "additional-source":
        rows.append({**rows[0], "id": "private", "local_path": None})
    elif issue == "other-path":
        rows.append({**rows[0], "id": "conversations", "local_path": str(internal)})
    elif issue == "duplicate":
        rows.append(rows[0].copy())
    elif issue == "unknown-archive":
        del rows[0]["archived"]
    elif issue == "unknown-mirror":
        del rows[0]["mirror_read_only"]
    elif issue == "wrong-brain":
        writer["brain_id"] = "09064239-3f92-47d6-a69b-f84a646253ac"
    elif issue == "inactive":
        binding["state"] = "transferring"
    elif issue == "other-binding":
        writer["bindings"].append({**binding, "source_id": "other"})
    elif issue == "mode-problem":
        writer["mode_problem"] = "unknown"
    elif issue == "other-host":
        binding["owner_host_id"] = "other"
    elif issue == "locked":
        writer["admin_lock"]["locked"] = True
    elif issue == "copied":
        writer["onboarding"]["sources"][0]["state"] = "recovery_required"
    elif issue == "unready":
        writer["onboarding"]["sources"] = []
    elif issue == "query-denied":
        evidence["result"] = "f"
    elif issue == "ambiguous-query":
        evidence["result"] = "t\nt"
    elif issue == "sync-appeared":
        evidence["change"] = (setup.home() / "need-first-sync").touch
    elif issue == "changed-marker":
        evidence["change"] = lambda: setup.atomic(graph, b"")
    elif issue == "changed-binding":
        evidence["change"] = setup.reservation(mount).touch
    elif issue == "journal-appeared":
        evidence["change"] = (setup.home() / "aio-setup.json").touch
    else:
        pytest.fail("unhandled graph fixture")
    setup.main()
    assert (mount / "original.md").read_bytes() == b"# Outside\r\n"  # nosec B101
    assert (internal / "private.md").read_bytes() == b"internal only\n"  # nosec B101
    assert setup.read(setup.home() / "aio-status.json") == {
        "state": "legacy_import_pending"
    }  # nosec B101
    assert set(run.iterdir()) == {
        run / "setup.lock",
        run / "awaiting-import",
    }  # nosec B101
    assert graph.exists()  # nosec B101


@pytest.mark.parametrize("stale", ["need-first-sync", "need-graph-backfill"])
@pytest.mark.parametrize("old_journal", [False, True])
def test_legacy_markers_cannot_authorize_import(brain, monkeypatch, stale, old_journal):
    mount, run = brain
    marker = setup.home() / stale
    marker.touch()
    journal = setup.home() / "aio-setup.json"
    if old_journal:
        setup.save(
            journal,
            {
                "version": 1,
                "phase": "configured",
                "source": "private",
                "mount": str(mount),
                "plain_import_pending": False,
            },
        )
        original = journal.read_bytes()
    setup.save(setup.home() / "config.json", {"engine": "postgres"})
    rows = [
        {"id": "private", "local_path": str(mount), "federated": False},
        {"id": "other", "local_path": None, "federated": False},
    ]
    monkeypatch.setattr(setup, "sql", lambda *_: "t")
    monkeypatch.setattr(setup, "sources", lambda: rows)
    monkeypatch.setattr(setup, "verify_writer", lambda *_: str(mount))
    monkeypatch.setenv("AIO_BACKGROUND_TASKS", "true")
    for module in (setup, index):
        monkeypatch.setattr(
            module, "cli", lambda *a, **kw: pytest.fail("unexpected mutation")
        )
    setup.main()
    assert not any(
        (run / name).exists()
        for name in ("ready", "source", "path", "scheduled", "verified")
    )  # nosec B101
    assert (
        setup.read(setup.home() / "aio-status.json")["state"] == "legacy_import_pending"
    )  # nosec B101
    assert (run / "awaiting-import").is_file()  # nosec B101
    with pytest.raises(setup.SetupError):
        setup.main(review=True)
    if old_journal:
        assert journal.read_bytes() == original  # nosec B101
    else:
        assert not journal.exists()  # nosec B101
    with pytest.raises(setup.SetupError):
        index.index("private")
    assert marker.exists()  # nosec B101


@pytest.mark.parametrize(
    "source", ["my-brain", "brain", "default", "private-notes-12", "a", "s" * 32]
)
@pytest.mark.parametrize("old_journal", [False, True])
def test_legacy_setup_preserves_explicit_routing_and_private_sources(
    brain, monkeypatch, source, old_journal
):
    mount, run = brain
    config = setup.home() / "config.json"
    settings_blob = {
        "engine": "postgres",
        "embedding_model": "ollama:bge-m3",
        "embedding_dimensions": 1024,
        "mcp": {"publish_advisor": False},
        "chat_model": "ollama:local",
    }
    setup.save(config, settings_blob)
    original = config.read_bytes()
    journal = setup.home() / "aio-setup.json"
    if old_journal:
        setup.save(
            journal,
            {
                "version": 1,
                "phase": "configured",
                "source": source,
                "mount": str(mount),
                "plain_import_pending": False,
            },
        )
        original_journal = journal.read_bytes()
    rows = [
        {"id": source, "local_path": str(mount), "federated": False, "page_count": 4},
        {
            "id": "selected",
            "local_path": str(setup.home() / "content/selected"),
            "federated": False,
            "page_count": 7,
        },
    ]
    before = json.dumps(rows)
    monkeypatch.setenv("CHAT_PROVIDER", "together")
    monkeypatch.setenv("EMBEDDING_MODEL", "ollama:another")
    monkeypatch.setattr(setup, "sql", lambda *_: "t")
    monkeypatch.setattr(setup, "sources", lambda: rows)
    monkeypatch.setattr(setup, "verify_writer", lambda *_: str(mount))
    for module in (setup, index):
        monkeypatch.setattr(
            module,
            "cli",
            lambda *a, **kw: pytest.fail("unexpected registration or write"),
        )
    setup.main()
    index.index(source)
    assert (run / "ready").read_text().strip() == source  # nosec B101
    assert not (run / "scheduled").exists()  # nosec B101
    assert config.read_bytes() == original and json.dumps(rows) == before  # nosec B101
    if old_journal:
        assert journal.read_bytes() == original_journal  # nosec B101
    else:
        assert not journal.exists()  # nosec B101


@pytest.mark.parametrize(
    "source",
    [
        "__all__",
        "__none__",
        "Private_Notes-1.2",
        "-flag",
        "one-",
        "a" * 33,
        "../x",
        None,
    ],
)
def test_noncanonical_sources_never_widen_routing(brain, monkeypatch, source):
    mount, run = brain
    rows = [{"id": source, "local_path": str(mount), "federated": False}]
    original = json.dumps(rows)
    config = setup.home() / "config.json"
    setup.save(config, {"engine": "postgres"})
    saved = config.read_bytes()
    monkeypatch.setattr(setup, "sql", lambda *_: "t")
    monkeypatch.setattr(setup, "sources", lambda: rows)
    for module in (setup, index):
        monkeypatch.setattr(
            module, "cli", lambda *_: pytest.fail("unexpected operation")
        )
    for action in (
        setup.main,
        lambda: setup.verify_writer(source, mount),
        lambda: index.index(source),
    ):
        with pytest.raises(setup.SetupError, match="Unsupported source ID"):
            action()
    assert saved == config.read_bytes() and original == json.dumps(rows)  # nosec B101
    assert (
        not (run / "ready").exists() and not (run / "scheduled").exists()
    )  # nosec B101


@pytest.mark.parametrize("phase", ["starting", "settings"])
def test_unconfirmed_older_setup_remains_intact(brain, monkeypatch, phase):
    mount, run = brain
    journal = setup.home() / "aio-setup.json"
    config = setup.home() / "config.json"
    note = mount / "prior.md"
    note.write_bytes(b"unaltered\r\n")
    # Exact PR142 shape, with no device or native initialization receipt.
    setup.save(
        journal,
        {
            "version": 1,
            "phase": phase,
            "source": "brain",
            "mount": str(mount),
            "inode": mount.stat().st_ino,
            "options": setup.fingerprint(*settings.fresh_options({})),
            "plain_import_pending": True,
        },
    )
    setup.save(config, {"engine": "postgres"})
    before = {p: p.read_bytes() for p in (journal, config, note)}
    monkeypatch.setattr(setup, "cli", lambda *_: pytest.fail("unexpected operation"))
    with pytest.raises(setup.SetupError):
        setup.main()
    assert all(p.read_bytes() == blob for p, blob in before.items())  # nosec B101
    assert not (run / "ready").exists() and not setup.pending_import()  # nosec B101


@pytest.mark.parametrize(
    "held",
    [
        None,
        "need-first-sync",
        "need-first-doctor",
        "need-graph-backfill",
        "awaiting-import",
        "failed-index",
    ],
)
def test_background_verification_follows_successful_index_and_diagnosis(
    brain, tmp_path, held
):
    _, run = brain
    (run / "ready").write_text("default\n")
    if held == "awaiting-import":
        (run / held).touch()
    elif held and held.startswith("need-"):
        (setup.home() / held).touch()
    script = (LIB.parent / "bin/gbrain-first-sync-post").read_text()
    # Exercise the gate itself. Keep all provider and service commands offline.
    script = (
        script.replace(
            ". /usr/local/lib/gbrain-aio-lib.sh",
            """
load_runtime() { :; }
wait_config() { :; }
log() { :; }
gbrain_as() {
    if [[ $1 == python3 ]]; then [[ $INDEX == success ]]; else "$@"; fi
}
""",
        )
        .replace("/run/gbrain-aio/", '"$RUN"/')
        .replace("/usr/local/bin/gbrain-graph-backfill", ":")
        .replace("/usr/local/bin/gbrain-first-doctor", ":")
    )
    program = tmp_path / "verify"
    program.write_text(script)
    result = subprocess.run(  # nosec B603
        ["/bin/bash", str(program)],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        env={
            "GBRAIN_HOME": str(tmp_path),
            "RUN": str(run),
            "PATH": "/usr/bin:/bin",
            "INDEX": "failure" if held == "failed-index" else "success",
        },
    )
    assert result.returncode == int(
        held in ("failed-index", "awaiting-import")
    )  # nosec B101
    assert (run / "verified").is_file() == (held is None)  # nosec B101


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


def pending_index(source="selected", model=settings.PRESET, width=768):
    marker = setup.home() / "need-first-sync"
    marker.touch()
    plane = {"model": model, "dims": width} if model else None
    setup.save(
        setup.home() / "aio-setup.json",
        {
            "version": 1,
            "phase": "configured",
            "source": source,
            "mount": str(setup.MOUNT),
            "plain_import_pending": False,
            "import_kind": "plain",
            "embedding": plane,
            "sync": "pending",
        },
    )
    config = (
        {"embedding_model": model, "embedding_dimensions": width}
        if model
        else {"embedding_disabled": True}
    )
    setup.save(setup.home() / "config.json", config)
    return marker


@pytest.mark.parametrize(
    "name", ["need-first-sync", "need-graph-backfill", "need-first-doctor"]
)
@pytest.mark.parametrize("problem", ["symlink", "hardlink", "unexpected_contents"])
def test_marker_corruption_cannot_authorize_import(brain, monkeypatch, name, problem):
    pending_index()
    marker = setup.home() / name
    marker.unlink(missing_ok=True)
    other = setup.home() / "unrelated"
    other.touch()
    if problem == "symlink":
        marker.symlink_to(other)
    elif problem == "hardlink":
        marker.hardlink_to(other)
    else:
        marker.write_text("not an empty marker")
    monkeypatch.setattr(index, "cli", lambda *_: pytest.fail("unexpected mutation"))
    with pytest.raises(setup.SetupError):
        index.index("selected")
    assert marker.exists() and other.read_bytes() == b""  # nosec B101


@pytest.mark.parametrize(
    "marker,receipt",
    [
        ("need-first-doctor", "first-doctor.done"),
        ("need-graph-backfill", "graph-backfill.done"),
    ],
)
def test_retained_first_run_receipts_are_never_replayed(
    brain, monkeypatch, marker, receipt
):
    pending_index()
    (setup.home() / marker).touch()
    done = setup.home() / receipt
    done.write_bytes(b"original receipt\n")
    monkeypatch.setattr(index, "cli", lambda *_: pytest.fail("unexpected operation"))
    with pytest.raises(setup.SetupError):
        index.index("selected")
    assert done.read_bytes() == b"original receipt\n"  # nosec B101


def embedding_status(model=settings.PRESET, width=768):
    return {
        "status": "status",
        "identity": {"engine": "postgres"},
        "file_plane": {"model": model, "dims": width},
        "db_plane": {"model": model, "dims": str(width)},
        "marker": {"kind": "none"},
        "column_dims": width,
        "env": {"present": False, "model": None, "dims": None},
        "stale_vs_target": {"false_stamped": 0},
        "signature_census": [],
    }


def synced(source="selected"):
    return {
        "sync_status": "synced",
        "source_id": source,
        "watermark": {"source_id": source, "pending": {"count": 0}},
    }


@pytest.mark.parametrize(
    "issue",
    [
        "identity",
        "db_plane",
        "file_plane",
        "env",
        "env_width",
        "db_width",
        "column",
        "live",
        "corrupt",
        "journal",
        "false_stamp",
        "old_signature",
        "partial_sync",
    ],
)
def test_no_automatic_import_on_mismatched_identity(brain, monkeypatch, issue):
    marker = pending_index()
    report = embedding_status()
    other = "ollama:another-model-with-768-dimensions"
    if issue in ("file_plane", "db_plane", "env"):
        report[issue]["model"] = other
    elif issue == "env_width":
        report["env"]["dims"] = "512"
    elif issue == "db_width":
        report["db_plane"]["dims"] = "512"
    elif issue == "column":
        report["column_dims"] = 1024
    elif issue in ("live", "corrupt"):
        report["marker"]["kind"] = issue
    elif issue == "false_stamp":
        report["stale_vs_target"]["false_stamped"] = 1
    elif issue == "old_signature":
        report["signature_census"] = [{"signature": other + ":768", "pages": 1}]
    elif issue == "identity":
        report["identity"]["engine"] = "pglite"
    elif issue == "partial_sync":
        journal = setup.home() / "aio-setup.json"
        setup.save(journal, {**setup.read(journal), "sync": "running"})
    else:
        report = embedding_status(other)
        setup.save(
            setup.home() / "config.json",
            {"embedding_model": other, "embedding_dimensions": 768},
        )

    def cli(*args, **kwargs):
        assert args == ("migrate", "embeddings", "--status", "--json")  # nosec B101
        return json.dumps(report)

    monkeypatch.setattr(index, "cli", cli)
    with pytest.raises(setup.SetupError):
        index.index("selected")
    assert marker.exists()  # nosec B101


@pytest.mark.parametrize(
    "model,width", [(settings.PRESET, 768), ("ollama:bge-m3", 1024), (None, None)]
)
def test_sync_once_across_provider_deferral_and_retry(brain, monkeypatch, model, width):
    marker = pending_index(model=model, width=width)
    commands = []

    def cli(*args, **kwargs):
        commands.append(args[0])
        if args[0] == "sync":
            assert "--no-embed" in args and "--no-pull" in args  # nosec B101
            return json.dumps(synced())
        if args[0] == "migrate":
            return json.dumps(embedding_status(model, width))
        assert args[0] == "providers" and model is not None  # nosec B101
        if commands.count("providers") == 1:
            raise setup.SetupError("provider unavailable")
        return f"{width} dims"

    monkeypatch.setattr(index, "cli", cli)
    monkeypatch.setattr(
        index, "coverage", lambda *_: {"chunks": 0, "missing": 0, "unchunked": 0}
    )
    index.index("selected")
    if model:
        assert marker.exists() and "providers" not in commands  # nosec B101
        monkeypatch.setenv("OLLAMA_BASE_URL", "http://fixture/v1")
        with pytest.raises(setup.SetupError, match="provider unavailable"):
            index.index("selected")
        index.index("selected")
    assert not marker.exists() and commands.count("sync") == 1  # nosec B101
    assert setup.read(setup.home() / "aio-status.json")["state"] == (
        "empty" if model else "keyword_only"
    )  # nosec B101

    # A reintroduced marker cannot authorize a new pass on a completed brain.
    before = list(commands)
    marker.touch()
    with pytest.raises(setup.SetupError):
        index.index("selected")
    assert commands == before  # nosec B101


@pytest.mark.parametrize(
    "problem",
    [
        "failed_files",
        "failures",
        "held_count",
        "holds_outstanding",
        "dry_run",
        "embedded",
        "missing_pending",
        "commits_behind",
    ],
)
def test_reject_unconfirmed_native_sync_receipt(problem):
    receipt = synced()
    if problem == "missing_pending":
        del receipt["watermark"]["pending"]
    elif problem == "commits_behind":
        receipt["watermark"]["pending"][problem] = {"count": 1}
    else:
        receipt[problem] = 1
    with pytest.raises(setup.SetupError):
        index.check_sync(receipt, "selected")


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
    marker = pending_index()
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://fixture/v1")
    receipt = synced()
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
        if args[0] == "migrate":
            return json.dumps(embedding_status())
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
            "--no-images",
            "--source",
            "selected",
            "--catch-up",
        )  # nosec B101

    monkeypatch.setattr(index, "cli", cli)

    def coverage(sid, model, width):
        assert sid == "selected"  # nosec B101
        assert (model, width) == (settings.PRESET, 768)  # nosec B101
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


def test_never_reembed_unknown_existing_vectors(brain, monkeypatch):
    marker = pending_index()
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://ollama/v1")
    commands = []

    def cli(*args, **kwargs):
        commands.append(args[0])
        if args[0] == "migrate":
            return json.dumps(embedding_status())
        assert args[0] == "sync" and "--no-embed" in args  # nosec B101
        return json.dumps(synced())

    def sql(query, **values):
        if not values:
            return ""
        assert values == {
            "source": "selected",
            "model": settings.PRESET,
            "signature": settings.PRESET + ":768",
            "dims": 768,
        }  # nosec B101
        assert (
            "IS DISTINCT FROM :'signature'" in query
            and "IS DISTINCT FROM :'model'" in query
        )  # nosec B101
        assert "embed_skip" in query  # nosec B101
        return "2|1|768|768|0|1"

    monkeypatch.setattr(index, "sql", sql)
    monkeypatch.setattr(index, "cli", cli)
    with pytest.raises(setup.SetupError, match="Unverified existing"):
        index.index("selected")
    assert marker.exists() and commands.count("sync") == 1  # nosec B101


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


@pytest.mark.parametrize("source", ["my-brain", "field-notes", "brain", "default"])
@pytest.mark.parametrize("prior", ["absent", "internal_configuration", "indexed"])
def test_completed_index_reports_the_verified_writer_without_reindex(
    brain, monkeypatch, source, prior
):
    mount, _ = brain
    assert mount.is_dir()  # nosec B101
    journal = setup.home() / "aio-setup.json"
    status = setup.home() / "aio-status.json"
    setup.save(
        journal,
        {
            "version": 1,
            "phase": "configured",
            "plain_import_pending": False,
            "source": "default",
            "sync": "complete",
        },
    )
    saved = journal.read_bytes()
    initial = {"source": "default", "state": prior, "chunks": 101}
    if prior != "absent":
        setup.save(status, initial)
    for command in ("cli", "sql"):
        monkeypatch.setattr(
            index, command, lambda *_: pytest.fail("unexpected reindex")
        )
    index.index(source)
    expected = (
        initial
        if prior == "indexed" and source == "default"
        else {"source": source, "state": "existing_configuration"}
    )
    assert setup.read(status) == expected  # nosec B101
    assert journal.read_bytes() == saved  # nosec B101


@pytest.mark.parametrize("feature", ["embedding_multimodal", "embedding_image_ocr"])
@pytest.mark.parametrize("origin", ["environment", "config", "during_probe"])
def test_image_providers_never_join_automatic_text_catchup(
    brain, monkeypatch, feature, origin
):
    key = "GBRAIN_" + feature.upper()
    url = "http://ollama:11434/v1"
    monkeypatch.setenv("OLLAMA_BASE_URL", url)
    marker = pending_index()
    path = setup.home() / "config.json"

    def enable():
        setup.save(path, {**setup.read(path), feature: True})

    if origin == "environment":
        monkeypatch.setenv(key, "true")
        options, _ = settings.fresh_options({"OLLAMA_BASE_URL": url, key: "true"})
        assert "--skip-embed-check" in options  # nosec B101
    if origin == "config":
        enable()

    def cli(*args, **kwargs):
        if args[0] == "migrate":
            return json.dumps(embedding_status(settings.PRESET))
        if args[0] == "sync":
            assert "--no-embed" in args  # nosec B101
            return json.dumps(synced())
        if args[0] == "providers" and origin == "during_probe":
            enable()
            return "768 dims"
        pytest.fail("Unexpected provider call or image sweep")

    monkeypatch.setattr(index, "cli", cli)
    monkeypatch.setattr(index, "coverage", lambda *_: {"chunks": 1, "missing": 1})
    if origin == "during_probe":
        with pytest.raises(setup.SetupError, match="Provider changed"):
            index.index("selected")
        assert marker.exists()  # nosec B101
    index.index("selected")
    assert not marker.exists()  # nosec B101
    status = setup.read(setup.home() / "aio-status.json")
    assert status["state"] == "manual_embeddings"  # nosec B101


@pytest.mark.parametrize(
    "fault",
    [
        "ok",
        "new_document",
        "copied",
        "replaced_at_status",
        "locked",
        "host",
        "stamp",
        "different_parent",
        "lost_parent",
        "lost_saved",
        "weak_mode",
        "wrong_source",
        "wrong_path",
        "old_receipt",
        "missing_proof",
        "empty",
        "multiple",
        "db:source_incarnation",
        "db:adoption",
        "adopted",
        "adopted-again",
        "db:owner_epoch",
        "db:topology_generation",
        "db:brain_id",
        "db:owner_host_id",
        "db:relative_path",
        "db:local_path",
        "db:coordination_path",
        "db:worktree_id",
        "db:source_id",
    ],
)
def test_scheduled_backup_rechecks_original_writer_without_repairs(
    brain, monkeypatch, fault
):
    import shutil

    mount, run = brain
    src = "existing"
    private = setup.home() / "persistence"
    host = private / "host.json"
    stamp = mount / ".gbrain-owner.json"
    parent = setup.reservation(mount)
    saved = private / "source-parent-reservation.json"
    owner = {
        "version": 1,
        "brainId": "db",
        "worktreeId": "worktree",
        "token": secrets.token_hex(16),
        "root": str(mount),
    }
    if fault in ("adopted", "adopted-again"):
        owner["adoption"] = "19:aa38e538-396a-4ada-924a-0143fcb6bb81"
    claim = {**owner, "hostId": "host", "coordinationPath": "/lock"}
    for target, value in (
        (host, {"version": 1, "id": "host"}),
        (stamp, owner),
        (parent, claim),
        (saved, claim),
    ):
        setup.save(target, value)
    binding = {
        "source_id": src,
        "source_incarnation": "original",
        "worktree_id": "worktree",
        "relative_path": "",
        "topology_generation": "1",
        "owner_host_id": "host",
        "owner_epoch": "19",
        "local_path": str(mount),
    }
    db = dict(
        binding,
        brain_id="db",
        coordination_path="/lock",
        adoption=owner.get("adoption"),
    )

    def startup(statement, **params):
        assert statement == setup.BACKUP_BINDING  # nosec B101
        assert "'checkout_adoption.'||w.id::text" in statement  # nosec B101
        assert params == {"source": src}  # nosec B101
        return json.dumps(db)

    monkeypatch.setattr(setup, "sql", startup)

    def status(*args):
        assert args == ("sources", "writer", "status", src, "--json")  # nosec B101
        if fault == "replaced_at_status":
            moved = mount.with_name("old")
            mount.rename(moved)
            shutil.copytree(moved, mount)
        return json.dumps(
            {
                "enabled": True,
                "local_host_id": "host",
                "brain_id": "db",
                "admin_lock": {"locked": False},
                "bindings": [dict(binding, state="active")],
                "onboarding": {"sources": [{"source_id": src, "state": "ready"}]},
            }
        )

    monkeypatch.setattr(setup, "cli", status)
    if fault == "replaced_at_status":
        with pytest.raises(setup.SetupError, match="root changed"):
            setup.verify_writer(src, mount)
        assert not (run / setup.BACKUP_PROOF).exists()  # nosec B101
        return
    assert setup.verify_writer(src, mount) == str(mount)  # nosec B101
    for name, value in (("source", src), ("ready", src), ("path", str(mount))):
        setup.atomic(run / name, (value + "\n").encode())
    proof = run / setup.BACKUP_PROOF
    assert owner["token"] not in proof.read_text()  # nosec B101
    monkeypatch.setattr(
        setup, "cli", lambda *_: pytest.fail("Unexpected native mutation")
    )
    monkeypatch.setattr(
        setup, "atomic", lambda *args, **kwargs: pytest.fail("Unexpected repair")
    )

    def query(statement, **params):
        assert statement == setup.BACKUP_BINDING  # nosec B101
        assert (
            "COALESCE(s.config->>'mirror_read_only','false') <> 'true'" in statement
        )  # nosec B101
        assert params == {"source": src}  # nosec B101
        if fault == "locked" or fault == "empty":
            return ""
        if fault == "multiple":
            return json.dumps(db) + "\n" + json.dumps(db)
        return json.dumps(db, sort_keys=True)

    monkeypatch.setattr(setup, "sql", query)
    if fault.startswith("db:"):
        db[fault.split(":")[1]] = "other"
    elif fault == "adopted-again":
        db["adoption"] = "19:b0699ed6-188e-4c82-a68e-879974beb7cd"
    elif fault == "copied":
        moved = mount.with_name("old")
        mount.rename(moved)
        shutil.copytree(moved, mount)
    elif fault == "host":
        host.write_text(json.dumps({"version": 1, "id": "another"}))
    elif fault == "stamp":
        stamp.write_text(json.dumps(dict(owner, token="unknown")))  # nosec B106
    elif fault == "different_parent":
        parent.write_bytes(saved.read_bytes() + b"\n")
    elif fault == "lost_parent":
        parent.unlink()
    elif fault == "lost_saved":
        saved.unlink()
    elif fault == "weak_mode":
        saved.chmod(0o644)
    elif fault == "wrong_source":
        (run / "source").write_text("another\n")
    elif fault == "wrong_path":
        (run / "path").write_text("/other\n")
    elif fault == "old_receipt":
        proof.write_text('{"version": 0}')
    elif fault == "missing_proof":
        proof.unlink()
    elif fault == "new_document":
        (mount / "work.md").write_text("A normal edit does not replace the writer.\n")

    tracked = [host, stamp, parent, saved, proof]

    def snapshot():
        return [
            (path.read_bytes(), path.stat().st_mtime_ns) if path.exists() else None
            for path in tracked
        ]

    before = snapshot()
    if fault in ("ok", "new_document", "adopted"):
        setup.check_backup_writer()
    else:
        with pytest.raises((OSError, ValueError, setup.SetupError)):
            setup.check_backup_writer()
    assert snapshot() == before  # nosec B101


@pytest.mark.parametrize(
    "reported,raw,blocked",
    [
        (True, ["owned"], True),
        (False, ["owned"], True),
        (True, [], True),
        (False, ["other"], False),
        (False, [], False),
    ],
)
def test_mirror_flag_never_widens_native_routing(
    brain, monkeypatch, reported, raw, blocked
):
    mount, _ = brain
    row = {"id": "owned", "local_path": str(mount), "mirror_read_only": reported}

    def native(*args):
        assert args == ("sources", "list", "--json")  # nosec B101
        return json.dumps({"sources": [row]})

    def inspect(query):
        assert (
            "COALESCE(config->>'mirror_read_only','false')='true'" in query
        )  # nosec B101
        return json.dumps(raw)

    monkeypatch.setattr(setup, "cli", native)
    monkeypatch.setattr(setup, "sql", inspect)
    rows = setup.sources()
    if blocked:
        with pytest.raises(setup.SetupError, match="read-only"):
            setup.source_at(rows, mount)
    else:
        assert setup.source_at(rows, mount) == "owned"  # nosec B101


@pytest.mark.parametrize(
    "fault",
    [
        "match",
        "past-transfer",
        "stale-parent",
        "stale-stamp",
        "missing-db",
        "missing-files",
        "other-copy",
        "future",
        "malformed",
        "wrong-worktree",
        "wrong-epoch",
        "wrong-path",
        "wrong-lock",
        "changed-after-restore",
    ],
)
def test_recreate_checks_adoption_before_restoring_parent(brain, monkeypatch, fault):
    mount, run = brain
    adoption = "7:8d426bca-d4ba-4c86-bf99-4536ea386d30"
    other = "7:8024be35-c3bb-43da-9f58-af2a209f37b4"
    if fault == "future":
        adoption = "8" + adoption[1:]
    if fault == "malformed":
        adoption = "7:"
    owner = {
        "version": 1,
        "token": secrets.token_hex(16),
        "brainId": "brain",
        "worktreeId": "tree",
        "root": str(mount),
    }
    if fault not in ("missing-files", "past-transfer"):
        owner["adoption"] = adoption
    parent = dict(owner, hostId="host", coordinationPath="/lock")
    if fault == "stale-stamp":
        owner["adoption"] = other
    if fault == "stale-parent":
        parent["adoption"] = other
    stamp = mount / ".gbrain-owner.json"
    saved = setup.home() / "persistence/source-parent-reservation.json"
    live = setup.reservation(mount)
    setup.save(stamp, owner)
    setup.save(saved, parent)
    original = stamp.read_bytes(), saved.read_bytes()
    binding = {
        "source_id": "brain",
        "state": "active",
        "owner_host_id": "host",
        "owner_epoch": "7",
        "worktree_id": "tree",
        "local_path": str(mount),
    }
    current = dict(
        binding, brain_id="brain", coordination_path="/lock", adoption=adoption
    )
    if fault == "wrong-path":
        current["local_path"] = "/other"
    if fault == "wrong-lock":
        current["coordination_path"] = "/other"
    if fault == "missing-db":
        current["adoption"] = None
    if fault == "other-copy":
        current["adoption"] = other
    if fault == "past-transfer":
        current["adoption"] = "6" + adoption[1:]
    if fault == "wrong-worktree":
        current["worktree_id"] = "replaced"
    if fault == "wrong-epoch":
        current["owner_epoch"] = "8"

    def status(*args):
        assert args == ("sources", "writer", "status", "brain", "--json")  # nosec B101
        return json.dumps(
            {
                "enabled": True,
                "admin_lock": {"locked": False},
                "brain_id": "brain",
                "local_host_id": "host",
                "bindings": [binding],
                "onboarding": {"sources": [{"source_id": "brain", "state": "ready"}]},
            }
        )

    def query(statement, **params):
        assert params == {"source": "brain"}  # nosec B101
        assert statement == setup.BACKUP_BINDING  # nosec B101
        if fault == "changed-after-restore" and live.exists():
            current["adoption"] = other
        return json.dumps(current)

    monkeypatch.setattr(setup, "cli", status)
    monkeypatch.setattr(setup, "sql", query)
    if fault in ("match", "past-transfer"):
        assert setup.verify_writer("brain", mount) == str(mount)  # nosec B101
        assert live.read_bytes() == original[1]  # nosec B101
    else:
        with pytest.raises(setup.SetupError):
            setup.verify_writer("brain", mount)
        if fault == "changed-after-restore":
            assert live.read_bytes() == original[1]  # nosec B101
        else:
            assert not live.exists()  # nosec B101
        assert not (run / setup.BACKUP_PROOF).exists()  # nosec B101
    assert original == (stamp.read_bytes(), saved.read_bytes())  # nosec B101
