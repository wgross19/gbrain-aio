"""Only a verified historical writer may regain access while graph work stays paused."""

import json
import secrets

import pytest

from tests.test_legacy_storage import schema
from tests.test_native_setup import brain, internal_graph, setup  # noqa: F401


@pytest.fixture()
def legacy(request, monkeypatch):
    mount, run, _, rows, writer, evidence = request.getfixturevalue("internal_graph")
    root = setup.HISTORIC
    mount.rename(root)
    mount.symlink_to(root, target_is_directory=True)
    (root / ".git").mkdir()
    (root / ".git/HEAD").write_bytes(b"ref: refs/heads/main\n")
    rows.append(dict(rows[0], id="my-brain", local_path=str(root), federated=False))
    binding = dict(
        writer["bindings"][0],
        source_id="my-brain",
        local_path=str(root),
        worktree_id="my-tree",
        source_incarnation="original",
        relative_path="",
        topology_generation=1,
        owner_epoch=1,
    )
    writer["bindings"].append(binding)
    writer["onboarding"]["sources"].append({"source_id": "my-brain", "state": "ready"})
    stamp = {
        "version": 1,
        "brainId": writer["brain_id"],
        "worktreeId": "my-tree",
        "token": secrets.token_hex(16),
        "root": str(root),
    }
    parent = dict(stamp, hostId="original", coordinationPath="/lock")
    private = setup.home() / "persistence"
    setup.save(private / "host.json", {"version": 1, "id": "original"})
    setup.save(root / ".gbrain-owner.json", stamp)
    setup.save(setup.reservation(root), parent)
    setup.save(private / "source-parent-reservation.json", parent)

    def cli(*args):
        if args == ("sources", "list", "--json"):
            return json.dumps({"sources": rows})
        assert args == (
            "sources",
            "writer",
            "status",
            "my-brain",
            "--json",
        )  # nosec B101
        return json.dumps(writer)

    def sql(query, **kwargs):
        if query == setup.BACKUP_BINDING:
            assert kwargs == {"source": "my-brain"}  # nosec B101
            if binding["state"] != "active":
                return ""
            current = dict(
                binding,
                brain_id=writer["brain_id"],
                coordination_path=parent["coordinationPath"],
            )
            del current["state"]
            for key in ("owner_epoch", "topology_generation"):
                current[key] = str(binding[key])
            return json.dumps(current)
        if "to_regclass" in query:
            return "t"
        if "json_agg(id)" in query:
            return "[]"
        assert kwargs == {"target": "my-brain"}  # nosec B101
        assert "config->'federated'='false'::jsonb" in query  # nosec B101
        assert (
            "FROM public.pages" in query and "deleted_at IS NULL" in query
        )  # nosec B101
        assert (
            "first-boot-sync:brain" in query and "oauth_clients" in query
        )  # nosec B101
        if "change" in evidence:
            evidence["change"]()
        return evidence["result"]

    monkeypatch.setattr(schema, "sql", lambda _: evidence.get("quiet", "t"))
    monkeypatch.setattr(setup, "cli", cli)
    monkeypatch.setattr(setup, "sql", sql)
    return root, run, rows, binding, evidence


def test_existing_client_only(legacy):
    root, run, _, _, _ = legacy

    def snapshot():
        return {
            path: (path.read_bytes(), path.stat().st_ino, path.stat().st_ctime_ns)
            for path in (
                *root.rglob("*"),
                *setup.home().rglob("*"),
                setup.reservation(root),
            )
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
        status = setup.read(setup.home() / "aio-status.json")
        assert status == {
            "state": "legacy_import_pending",
            "source": "my-brain",
            "scoped_access": True,
        }  # nosec B101
        assert not (run / "awaiting-import").exists()  # nosec B101
        assert setup.pending_import() and snapshot() == before  # nosec B101
        assert not any(
            (run / name).exists()
            for name in ("ready", "source", "path", "verified", "scheduled")
        )  # nosec B101
        with pytest.raises(setup.SetupError):
            setup.main(review=True)


@pytest.mark.parametrize(
    "fault",
    [
        "ambiguous",
        "denied",
        "missing",
        "native-pending",
        "other-source",
        "other-binding",
        "unknown-archive",
        "unknown-mirror",
        "missing-receipt",
        "unsafe-receipt",
        "new-journal",
        "conflicting-parent",
        "scheduled-sync",
        "linked-git",
        "wrong-job",
        "setup-journal",
        "reservation",
        "writer-changed",
        "new-incarnation",
        "new-epoch",
        "new-host",
        "receipt-changed",
        "new-sync",
        "moved-writer",
        "owner-changed",
    ],
)
def test_legacy_hold_retained(legacy, fault):
    root, run, rows, binding, evidence = legacy
    home = setup.home()
    if fault in ("ambiguous", "denied", "missing"):
        evidence["result"] = {"ambiguous": "t\nt", "denied": "f", "missing": ""}[fault]
    elif fault == "native-pending":
        evidence["quiet"] = "f"
    elif fault == "other-source":
        rows.append(dict(rows[-1], id="another", local_path=None))
    elif fault == "other-binding":
        rows[0]["local_path"] = str(root.parent / "other")
    elif fault == "unknown-archive":
        del rows[-1]["archived"]
    elif fault == "unknown-mirror":
        del rows[-1]["mirror_read_only"]
    elif fault == "missing-receipt":
        (home / "first-sync.enqueued").unlink()
    elif fault == "unsafe-receipt":
        job = home / "first-sync.job"
        job.rename(home / "original")
        job.symlink_to(home / "original")
    elif fault == "new-journal":
        evidence["change"] = (home / "aio-setup.json").touch
    elif fault == "conflicting-parent":
        setup.reservation(setup.MOUNT).touch()
    elif fault == "scheduled-sync":
        (home / "need-first-sync").touch()
    elif fault == "linked-git":
        (root / ".git/commondir").write_text("../other")
    elif fault == "wrong-job":
        (home / "first-sync.job").write_bytes(b"1\n")
    elif fault == "setup-journal":
        setup.save(
            home / "aio-setup.json",
            {"version": 1, "phase": "configured", "plain_import_pending": False},
        )
    elif fault == "reservation":
        setup.save(home / "persistence/source-parent-reservation.json", {"other": True})
    elif fault == "writer-changed":
        evidence["change"] = lambda: binding.update(state="transferring")
    elif fault == "new-incarnation":
        evidence["change"] = lambda: binding.update(source_incarnation="replacement")
    elif fault == "new-epoch":
        evidence["change"] = lambda: binding.update(owner_epoch=2)
    elif fault == "new-host":
        evidence["change"] = lambda: setup.save(
            home / "persistence/host.json", {"id": "replacement", "version": 1}
        )
    elif fault == "receipt-changed":
        evidence["change"] = lambda: setup.atomic(home / "first-sync.job", b"}\n")
    elif fault == "new-sync":
        evidence["change"] = (home / "need-first-sync").touch
    elif fault == "moved-writer":
        binding.update(local_path=str(root.parent))
    elif fault == "owner-changed":
        binding.update(owner_host_id="other")
    else:
        pytest.fail("unknown fault")
    setup.main()
    status = setup.read(home / "aio-status.json")
    assert not status.get("scoped_access")  # nosec B101
    assert (run / "awaiting-import").exists() and setup.pending_import()  # nosec B101
    assert not any(
        (run / name).exists()
        for name in ("ready", "source", "path", "verified", "scheduled")
    )  # nosec B101


@pytest.mark.parametrize("grants", ["t", "f"])
def test_post_edit_hold_requires_fresh_proof(legacy, capsys, grants):
    _, run, _, _, evidence = legacy
    status = setup.home() / "aio-status.json"
    hold = run / "awaiting-import"
    setup.main()
    assert setup.read(status)["scoped_access"] is True  # nosec B101
    capsys.readouterr()

    # The write committed but the native Git and link effects are still running.
    evidence["quiet"] = "f"
    setup.main()
    warning = capsys.readouterr().err
    assert "Unfinished native work blocked client access" in warning  # nosec B101
    assert "isolated copy" in warning  # nosec B101
    evidence.update(quiet="t", result=grants)
    schema.require_quiet()
    assert hold.exists() and "scoped_access" not in setup.read(status)  # nosec B101

    # Only a new startup with the original grants can restore access.
    setup.main()
    assert hold.exists() == (grants == "f")  # nosec B101
    assert bool(setup.read(status).get("scoped_access")) == (
        grants == "t"
    )  # nosec B101
    assert setup.pending_import() and not (run / "scheduled").exists()  # nosec B101


@pytest.mark.parametrize("value", ["", "t\nf", None])
def test_unknown_native_state_stays_closed(legacy, capsys, monkeypatch, value):
    _, run, _, _, _ = legacy

    def query(_):
        if value is None:
            raise setup.SetupError("private database detail")
        return value

    monkeypatch.setattr(schema, "sql", query)
    setup.main()
    assert (run / "awaiting-import").exists()  # nosec B101
    message = capsys.readouterr().err
    assert "blocked client access" not in message  # nosec B101
    assert "private database detail" not in message  # nosec B101


@pytest.fixture()
def pending(legacy, monkeypatch):
    import time

    _, _, _, _, evidence = legacy
    monkeypatch.setenv("GBRAIN_DATABASE_URL", "postgres://fixture")
    setup.save(
        setup.home() / "config.json",
        {"engine": "postgres", "database_url": "postgres://fixture"},
    )
    monkeypatch.setattr(schema, "current_schema", lambda: 358)
    monkeypatch.setattr(schema, "runtime_matches", lambda v: v == 358)
    monkeypatch.setattr(time, "sleep", lambda _: None)
    old = setup.sql

    def query(statement, **kw):
        if "key='embedding_columns'" in statement:
            return evidence.get("safe_columns", "t")
        if statement == setup.GRANTS:
            return evidence.get("grants", "a" * 64)
        if "WITH pending" in statement:
            assert (
                "r.state='committed'" in statement
                and "e.kind IN ('git','links')" in statement
            )  # nosec B101
            assert (
                schema.QUIET_OTHER in statement and schema.OPEN_EFFECT in statement
            )  # nosec B101
            assert "LIMIT 65) SELECT" in statement  # nosec B101
            return evidence.get(
                "work", json.dumps([[1, "r", "git"], [2, "r", "links"]])
            )
        if "json_array_elements_text" in statement:
            assert kw["ids"] == evidence.get("ids", "[1, 2]")  # nosec B101
            return evidence.get(
                "done", json.dumps([[1, "r", "git"], [2, "r", "links"]])
            )
        return old(statement, **kw)

    monkeypatch.setattr(setup, "sql", query)
    evidence["quiet"] = "f"
    return legacy


def test_resume_postcommit(pending, monkeypatch):
    _, run, _, _, _ = pending
    setup.main()
    assert (run / setup.RETRY).is_file()  # nosec B101
    assert (run / "awaiting-import").is_file()  # nosec B101
    reads = iter(["t", "f", "t", "t", "t", "t"])
    monkeypatch.setattr(schema, "sql", lambda _: next(reads))
    setup.retry_legacy()
    assert list(reads) == []  # nosec B101
    assert setup.read(setup.home() / "aio-status.json")["scoped_access"]  # nosec B101
    assert setup.pending_import()  # nosec B101
    assert not any(
        (run / name).exists()
        for name in (setup.RETRY, "verified", "ready", "scheduled", "awaiting-import")
    )  # nosec B101
    with pytest.raises((setup.SetupError, OSError)):
        setup.retry_legacy()


@pytest.mark.parametrize(
    "fault",
    [
        "never",
        "unknown",
        "revoked",
        "changed",
        "missing",
        "writer",
        "owner",
        "graph",
        "other",
        "scheduled",
        "journal",
        "status",
        "config",
        "parent",
        "receipt",
        "race",
    ],
)
def test_no_unsafe_resume(pending, fault):
    root, run, rows, binding, evidence = pending
    setup.main()
    assert (run / setup.RETRY).exists()  # nosec B101
    evidence["quiet"] = "t"
    if fault == "never":
        evidence["quiet"] = "f"
    elif fault == "unknown":
        evidence["quiet"] = ""
    elif fault == "revoked":
        evidence["result"] = "f"
    elif fault == "changed":
        evidence["grants"] = "b" * 64
    elif fault == "missing":
        evidence["done"] = "[1]"
    elif fault == "writer":
        binding["owner_epoch"] = 1000
    elif fault == "owner":
        (root / ".gbrain-owner.json").unlink()
    elif fault == "graph":
        (setup.home() / "need-graph-backfill").unlink()
    elif fault == "other":
        rows[-1]["mirror_read_only"] = True
    elif fault == "scheduled":
        (run / "scheduled").touch()
    elif fault == "journal":
        (setup.home() / "aio-setup.json").touch()
    elif fault == "status":
        setup.save(setup.home() / "aio-status.json", {"state": "other"})
    elif fault == "config":
        setup.save(setup.home() / "config.json", {"engine": "postgres"})
    elif fault == "parent":
        setup.reservation(root).unlink()
    elif fault == "receipt":
        (run / setup.BACKUP_PROOF).unlink()
    elif fault == "race":
        evidence["change"] = lambda: evidence.update(grants="c" * 64)
    with pytest.raises((setup.SetupError, OSError)):
        setup.retry_legacy()
    assert (run / "awaiting-import").is_file()  # nosec B101
    assert not setup.read(setup.home() / "aio-status.json").get(
        "scoped_access"
    )  # nosec B101


@pytest.mark.parametrize(
    "work",
    [
        "",
        "[]",
        "null",
        "[0]",
        "[false]",
        "[1, null]",
        "not-json",
        json.dumps([[n, "a", "git"] for n in range(1, 66)]),
    ],
)
def test_no_ineligible_ticket(pending, work):
    _, run, _, _, evidence = pending
    evidence["work"] = work
    setup.main()
    assert (run / "awaiting-import").exists() and not (
        run / setup.RETRY
    ).exists()  # nosec B101


@pytest.mark.parametrize(
    "keys",
    [
        [[1, "a", "links"], [1, "a", "git"]],
        [[2, "a", "links"], [1, "a", "git"]],
        [[True, "a", "git"]],
        [[0, "a", "links"]],
        [[1, "a", "embedding"]],
        [[1, None, "links"]],
        [[n, "a", "git"] for n in range(1, 66)],
    ],
)
def test_invalid_effect_identity(keys):
    with pytest.raises(setup.SetupError):
        setup.effect_ids(keys)


def test_maximum_retry_batch():
    keys = [[n, "a", "git"] for n in range(1, 65)]
    assert setup.effect_ids(keys) == list(range(1, 65))  # nosec B101


def test_retry_requires_same_runtime(pending, monkeypatch):
    _, run, _, _, _ = pending
    monkeypatch.setattr(schema, "runtime_matches", lambda _: False)
    setup.main()
    assert (run / "awaiting-import").exists()  # nosec B101
    assert not (run / setup.RETRY).exists()  # nosec B101


def test_retry_excludes_concurrent_setup(pending):
    _, run, _, _, evidence = pending
    setup.main()
    evidence["quiet"] = "t"
    with (run / "setup.lock").open("a") as lock:
        setup.fcntl.flock(lock, setup.fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            setup.retry_legacy()
    assert (run / "awaiting-import").exists()  # nosec B101
    assert setup.read(setup.home() / "aio-status.json") == setup.HELD  # nosec B101


def test_new_setup_cannot_reuse_retry(pending):
    _, run, _, _, evidence = pending
    setup.main()
    assert (run / setup.RETRY).exists()  # nosec B101
    evidence.update(quiet="t", result="f")
    setup.main()
    assert not (run / setup.RETRY).exists()  # nosec B101
    assert (run / "awaiting-import").exists()  # nosec B101


@pytest.fixture()
def mixed(pending, monkeypatch):
    _, _, _, _, evidence = pending
    for key in (
        "HTTP_PROXY",
        "HTTPS_PROXY",
        "ALL_PROXY",
        "http_proxy",
        "https_proxy",
        "all_proxy",
        "OLLAMA_API_KEY",
    ):
        monkeypatch.delenv(key, raising=False)
    config = setup.home() / "config.json"
    setup.save(
        config,
        dict(
            setup.read(config),
            embedding_model="ollama:embeddinggemma",
            provider_base_urls={"ollama": "http://127.0.0.1:11434/v1"},
        ),
    )
    rev = "11111111-1111-4111-8111-111111111111"
    keys = [
        [1, "r", "git"],
        [2, "r", "links"],
        [3, "r", "embedding", rev, 9],
        [4, "r", "facts-backstop", rev, 9],
    ]
    evidence.update(ids="[1, 2, 3, 4]", work=json.dumps(keys), done=json.dumps(keys))
    return evidence


def test_mixed_postcommit(mixed):
    setup.main()
    assert (setup.RUN / setup.RETRY).is_file()  # nosec B101
    mixed["quiet"] = "t"
    setup.retry_legacy()
    assert setup.pending_import()  # nosec B101
    assert setup.read(setup.home() / "aio-status.json")["scoped_access"]  # nosec B101
    assert not any(
        (setup.RUN / name).exists()
        for name in ("scheduled", "ready", "verified", "awaiting-import")
    )  # nosec B101


@pytest.mark.parametrize(
    "fault",
    ["endpoint", "key", "revision", "page", "missing", "model", "proxy", "owner"],
)
def test_mixed_proof_rechecked(mixed, monkeypatch, fault):
    setup.main()
    mixed["quiet"] = "t"
    config = setup.home() / "config.json"
    if fault == "endpoint":
        setup.save(
            config,
            dict(
                setup.read(config),
                provider_base_urls={"ollama": "http://192.168.1.2:11434/v1"},
            ),
        )
    elif fault == "key":
        monkeypatch.setenv("OLLAMA_API_KEY", "fixture")
    elif fault == "model":
        setup.save(config, dict(setup.read(config), embedding_model="ollama:another"))
    elif fault == "proxy":
        monkeypatch.setenv("HTTPS_PROXY", "https://proxy.example")
    elif fault == "owner":
        mixed["grants"] = "c" * 64
    else:
        proof = json.loads(mixed["done"])
        if fault == "missing":
            proof.pop()
        elif fault == "revision":
            proof[2][3] = "22222222-2222-4222-8222-222222222222"
        else:
            proof[3][4] = 8
        mixed["done"] = json.dumps(proof)
    with pytest.raises(setup.SetupError):
        setup.retry_legacy()
    assert (setup.RUN / "awaiting-import").is_file()  # nosec B101


@pytest.mark.parametrize(
    "change",
    [
        {"embedding_model": "ollama:unsafe:cloud"},
        {"embedding_model": "other:external"},
        {"embedding_image_ocr": True},
        {"provider_base_urls": {"ollama": "https://external.example/v1"}},
        {"embedding_disabled": True},
    ],
)
def test_unsafe_embedding_stops_before_listener(mixed, monkeypatch, change):
    config = setup.home() / "config.json"
    setup.save(config, dict(setup.read(config), **change))
    setup.main()
    assert not (setup.RUN / setup.RETRY).exists()  # nosec B101
    monkeypatch.setattr(schema, "sql", lambda _: "t")
    with pytest.raises(setup.SetupError, match="verified local Ollama"):
        schema.record_runtime()


def test_retry_waits_for_native_lease(mixed, monkeypatch):
    import time

    elapsed = []

    def step(seconds):
        elapsed.append(seconds)
        if len(elapsed) == 120:
            mixed["quiet"] = "t"

    monkeypatch.setattr(time, "sleep", step)
    setup.main()
    setup.retry_legacy()
    assert sum(elapsed) == 121  # nosec B101
    assert not (setup.home() / setup.UNVERIFIED).exists()  # nosec B101


def test_retry_incomplete_stays_paused_on_second_boot(mixed):
    setup.main()
    mixed.update(quiet="t", done="[]")
    with pytest.raises(setup.SetupError):
        setup.retry_legacy()
    setup.main()
    assert (setup.home() / setup.UNVERIFIED).exists()  # nosec B101
    assert (setup.RUN / "awaiting-import").is_file()  # nosec B101
    mixed.update(done=mixed["work"])
    setup.main()
    assert not (setup.home() / setup.UNVERIFIED).exists()  # nosec B101
    assert not (setup.RUN / "awaiting-import").exists()  # nosec B101
    assert setup.pending_import()  # nosec B101


def test_retry_unknown_database_route(mixed, monkeypatch):
    mixed["safe_columns"] = "f"
    setup.main()
    assert not (setup.RUN / setup.RETRY).exists()  # nosec B101
    monkeypatch.setattr(schema, "sql", lambda _: "t")
    with pytest.raises(setup.SetupError, match="verified local Ollama"):
        schema.record_runtime()


def test_unrelated_review_does_not_consume_retry_checks(mixed, monkeypatch):
    setup.main()
    setup.save(setup.home() / "aio-status.json", {"state": "review"})
    monkeypatch.setattr(schema, "sql", lambda _: pytest.fail("unrelated review"))
    schema.record_runtime()


def test_pending_embedding_keeps_original_route_across_boots(mixed, monkeypatch):
    setup.main()
    assert (setup.home() / setup.UNVERIFIED).is_file()  # nosec B101

    def before_listener():
        with monkeypatch.context() as listener:
            listener.setattr(schema, "sql", lambda _: "t")
            schema.record_runtime()

    before_listener()
    config = setup.home() / "config.json"
    original = setup.read(config)
    setup.save(
        config,
        dict(original, provider_base_urls={"ollama": "http://192.168.1.2:11434/v1"}),
    )
    setup.main()
    assert not (setup.RUN / setup.RETRY).exists()  # nosec B101
    assert (setup.RUN / "awaiting-import").exists()  # nosec B101
    with pytest.raises(setup.SetupError, match="original Ollama"):
        before_listener()
    setup.save(config, original)
    setup.main()
    before_listener()
    assert (setup.RUN / setup.RETRY).is_file()  # nosec B101
