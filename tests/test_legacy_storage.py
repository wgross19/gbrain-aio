"""The startup checks must never adopt, repair, copy or initialize damaged data."""

import importlib
import json
import sqlite3
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from tests.conftest import REPO_ROOT

LIB = REPO_ROOT / "rootfs/usr/local/lib"
sys.path.insert(0, str(LIB))
try:
    storage = importlib.import_module("gbrain_storage")
    schema = importlib.import_module("gbrain_schema")
finally:
    sys.path.pop(0)


def split_paths(base):
    return base / "postgres", base / "home", base / "tls"


def single_paths(base):
    return base / "data/postgres", base / "gbrain-home", base / "caddy"


def populate(paths):
    pg, home, tls = paths
    for folder in (
        pg / "global",
        pg / "pg_wal",
        pg / "pg_tblspc",
        pg / "base",
        home / ".gbrain",
        tls / "certs",
    ):
        folder.mkdir(parents=True)
    for path in (
        pg / "global/pg_control",
        pg / "pg_wal/segment",
        pg / "postgresql.conf",
        pg / "pg_hba.conf",
        home / "runtime.env",
        home / ".gbrain/config.json",
        tls / "certs/key.pem",
        tls / "certs/ca.pem",
        tls / "certs/cert.pem",
    ):
        path.write_text("fixture")
    (pg / "PG_VERSION").write_text("17\n")


def snapshot(root):
    return {
        p.relative_to(root): (
            p.lstat().st_mode,
            p.read_bytes() if p.is_file() else None,
        )
        for p in root.rglob("*")
    }


@pytest.mark.parametrize("explicit", (True, False))
def test_split_and_consolidated_are_never_combined(tmp_path, explicit):
    root = tmp_path / "aio"
    single = single_paths(root)
    split = split_paths(tmp_path)
    assert storage.layout(root, split, explicit) == (
        single if explicit else split
    )  # nosec B101
    assert storage.check_storage(*split) is False  # nosec B101
    populate(split)
    assert storage.check_storage(*split)  # nosec B101
    assert storage.layout(root, split, False) == split  # nosec B101
    with pytest.raises(storage.StorageError, match="Conflicting"):
        storage.layout(root, split, True)
    assert not root.exists()  # nosec B101
    populate(single)
    before = snapshot(tmp_path)
    with pytest.raises(storage.StorageError, match="Conflicting"):
        storage.layout(root, split, explicit)
    assert snapshot(tmp_path) == before  # nosec B101


@pytest.mark.parametrize(
    "partial",
    (
        "caddy.adopting.123",
        "data/postgres.adopting.123",
        "gbrain-home.adopting.123",
        "data/postgres",
        "gbrain-home",
        "caddy/certs",
        "data/unexpected",
        "unrelated",
    ),
)
def test_incomplete_destination_blocks_fallback(tmp_path, partial):
    root = tmp_path / "aio"
    split = split_paths(tmp_path)
    populate(split)
    (root / partial).mkdir(parents=True)
    before = snapshot(tmp_path)
    with pytest.raises(storage.StorageError):
        storage.layout(root, split, False)
    assert snapshot(tmp_path) == before  # nosec B101


def test_unused_anonymous_volume_is_never_migrated(tmp_path):
    root = tmp_path / "aio"
    split = split_paths(tmp_path)
    populate(single_paths(root))
    (split[1] / ".bun/install/cache/kit").mkdir(parents=True)
    (split[2] / "certs").mkdir(parents=True)
    before = snapshot(tmp_path)
    assert storage.layout(root, split, False) == single_paths(root)  # nosec B101
    assert snapshot(tmp_path) == before  # nosec B101
    (split[1] / ".gbrain").mkdir()
    with pytest.raises(storage.StorageError, match="Conflicting"):
        storage.layout(root, split, False)


def test_only_exact_debian_skeleton_is_empty(tmp_path):
    home, skeleton = tmp_path / "home", tmp_path / "skeleton"
    for folder in (home, skeleton):
        folder.mkdir()
        (folder / ".bashrc").write_text("original")
    assert not storage.home_state(home, skeleton)  # nosec B101
    (home / ".bashrc").write_text("personal")
    assert storage.home_state(home, skeleton)  # nosec B101


@pytest.mark.parametrize(
    "damaged",
    (
        "postgres/PG_VERSION",
        "postgres/global/pg_control",
        "postgres/pg_hba.conf",
        "postgres/postgresql.conf",
        "home/.gbrain/config.json",
        "home/runtime.env",
        "tls/certs/ca.pem",
        "tls/certs/cert.pem",
        "tls/certs/key.pem",
    ),
)
@pytest.mark.parametrize("kind", ("missing", "empty", "link", "alias"))
def test_partial_or_redirected_installation(tmp_path, damaged, kind):
    paths = split_paths(tmp_path)
    populate(paths)
    lost = tmp_path / damaged
    saved = tmp_path / "recovery"
    lost.rename(saved)
    if kind == "empty":
        lost.touch()
    elif kind == "link":
        lost.symlink_to(saved)
    elif kind == "alias":
        lost.hardlink_to(saved)
    before = snapshot(tmp_path)
    with pytest.raises(storage.StorageError):
        storage.check_storage(*paths)
    assert snapshot(tmp_path) == before  # nosec B101


@pytest.mark.parametrize(
    "filename", ("postgres/.partial", "home/.aio-postgres", "tls/certs/ca.pem")
)
def test_orphaned_data_cannot_initialize(tmp_path, filename):
    path = tmp_path / filename
    path.parent.mkdir(parents=True)
    path.write_bytes(b"original")
    with pytest.raises(storage.StorageError):
        storage.check_storage(*split_paths(tmp_path))
    assert path.read_bytes() == b"original"  # nosec B101


@pytest.mark.parametrize("folder", ("pg_tblspc", "pg_wal", "base"))
def test_external_storage_requires_separate_recovery(tmp_path, folder):
    paths = split_paths(tmp_path)
    populate(paths)
    part = paths[0] / folder
    other = tmp_path / "external"
    part.rename(other)
    part.symlink_to(other)
    with pytest.raises(storage.StorageError):
        storage.check_storage(*paths)
    part.unlink()
    if folder == "pg_tblspc":
        part.mkdir()
        (part / "oid").symlink_to(other)
    with pytest.raises(storage.StorageError):
        storage.check_storage(*paths)


def test_postgres_major_and_interrupted_first_setup(tmp_path):
    paths = split_paths(tmp_path)
    populate(paths)
    pg, home, _ = paths
    (pg / "PG_VERSION").write_text("16")
    with pytest.raises(storage.StorageError, match="major"):
        storage.check_storage(*paths)
    (pg / "PG_VERSION").write_text("17")
    (home / ".gbrain/config.json").unlink()
    journal = home / ".gbrain/aio-setup.json"
    journal.write_text('{"phase":"complete"}')
    with pytest.raises(storage.StorageError, match="Missing configuration"):
        storage.check_storage(*paths)
    journal.write_text('{"phase":"starting"}')
    assert storage.check_storage(*paths)  # nosec B101


@pytest.mark.parametrize(
    "key,value",
    (
        ("GBRAIN_LAN_BIND", "10.0.1.999"),
        ("GBRAIN_HTTP_PORT", "65536"),
        ("GBRAIN_PUBLIC_URL", "https://user@private.example"),
        ("GBRAIN_PUBLIC_URL", "https://private.example/sub"),
        ("GBRAIN_PUBLIC_URL", "http://plain.example"),
        ("CERT_EXTRA_DNS", "valid.lan,bad/name"),
        ("CERT_EXTRA_IPS", "192.0.2.990"),
    ),
)
def test_invalid_origin(key, value):
    with pytest.raises((storage.StorageError, ValueError)):
        storage.origins({"GBRAIN_LAN_BIND": "192.0.2.2", key: value})


def test_exact_certificate_sans(tmp_path, monkeypatch):
    names = storage.origins(
        {
            "GBRAIN_LAN_BIND": "192.0.2.2",
            "GBRAIN_HTTP_PORT": "9443",
            "CERT_EXTRA_DNS": "Host.Example., test.lan",
            "CERT_EXTRA_IPS": "2001:db8::1",
        }
    )
    assert "DNS:host.example" in names  # nosec B101
    assert "IP:2001:db8::1" in names  # nosec B101
    monkeypatch.setattr(storage.ssl, "SSLContext", Mock())
    native = "subjectAltName:\n" + ", ".join(sorted(names)).replace(
        "IP:", "IP Address:"
    )
    monkeypatch.setattr(storage, "openssl", lambda *args: native)
    storage.verify(tmp_path, names)
    with pytest.raises(storage.StorageError, match="TLS identity"):
        storage.verify(tmp_path, names | {"IP:192.0.2.20"})


@pytest.mark.parametrize(
    "key,value",
    (
        ("BRAIN_UID", "0"),
        ("BRAIN_GID", "-1"),
        ("BRAIN_UID", "4294967295"),
        ("AIO_BACKUP_ENABLED", "invalid"),
        ("AIO_GENERATE_SECRETS", "invalid"),
        ("AIO_BACKUP_DAILY", "0"),
        ("AIO_BACKUP_DAILY", "366"),
        ("AIO_BACKUP_WEEKLY", "105"),
        ("AIO_BACKUP_WEEKLY", "on"),
    ),
)
def test_reject_invalid_runtime_options(key, value):
    with pytest.raises(storage.StorageError):
        storage.validate_options({"AIO_BACKUP_ENABLED": "true", key: value})


def test_custom_ids_and_backup_limits():
    storage.validate_options(
        {
            "BRAIN_UID": "1001",
            "BRAIN_GID": "1002",
            "AIO_BACKUP_ENABLED": "true",
            "AIO_BACKUP_DAILY": "365",
            "AIO_BACKUP_WEEKLY": "104",
        }
    )


@pytest.fixture()
def saved():
    model = "ollama:embeddinggemma"
    cfg = {"embedding_model": model, "embedding_dimensions": 768}
    data = {
        "model": model,
        "dims": "768",
        "physical": 768,
        "in_progress": False,
        "conflict": False,
        "source_paths": [],
        "needs_mount": False,
        "needs_legacy": False,
        "has_vectors": False,
    }
    return cfg, data


@pytest.mark.parametrize(
    "changes",
    (
        {"model": "ollama:different-model"},
        {"dims": "512"},
        {"physical": 512},
        {"in_progress": True},
        {"conflict": True},
    ),
)
def test_reject_model_changes_even_at_equal_width(saved, changes):
    cfg, data = saved
    with pytest.raises(schema.SetupError, match="model"):
        schema.check_embedding(cfg, data | changes, {})


def test_existing_template_cannot_override_model(saved):
    cfg, data = saved
    schema.check_embedding(cfg, data, {"EMBEDDING_MODEL": "ollama:another"})
    with pytest.raises(schema.SetupError, match="model"):
        schema.check_embedding(cfg, data, {"GBRAIN_EMBEDDING_MODEL": "ollama:another"})
    disabled = {"embedding_disabled": True}
    schema.check_embedding(disabled, data, {})
    with pytest.raises(schema.SetupError, match="model"):
        schema.check_embedding(disabled, data | {"has_vectors": True}, {})
    with pytest.raises(schema.SetupError, match="model"):
        schema.check_embedding(disabled, data | {"conflict": True}, {})
    with pytest.raises(schema.SetupError, match="model"):
        schema.check_embedding(
            disabled, data, {"GBRAIN_EMBEDDING_MODEL": data["model"]}
        )


@pytest.mark.parametrize("version", ("293", "-1", "", "unknown"))
def test_unknown_schema(monkeypatch, version):
    monkeypatch.setattr(schema, "sql", lambda _: version)
    with pytest.raises(schema.SetupError, match="schema"):
        schema.current_schema()


@pytest.mark.parametrize("actual,status", ((355, "connected"), (354, "unknown")))
def test_newer_or_disconnected_schema(monkeypatch, actual, status):
    monkeypatch.setattr(
        schema,
        "cli",
        lambda *args: json.dumps(
            {"database": {"status": status, "schemaVer": actual, "latest": 354}}
        ),
    )
    with pytest.raises(schema.SetupError, match="schema"):
        schema.latest_schema(actual)


@pytest.mark.parametrize(
    "error",
    (
        "authentication",
        "url",
        "model",
        "queue",
        "queue_after",
        "lost_vectors",
        "some_vectors",
        "lost_page",
        "lost_chunk",
        "crash_after_stamp",
        "marker_changed",
        "future",
        "partial",
        "report",
        "changed",
        "unknown",
        "ok",
    ),
)
@pytest.mark.parametrize(
    "start,target",
    [(294, 364), (331, 364), (343, 364), (358, 362), (358, 364), (362, 364)],
)
def test_guarded_migration(tmp_path, monkeypatch, saved, error, start, target):
    cfg, data = saved
    monkeypatch.setenv("GBRAIN_HOME", str(tmp_path))
    monkeypatch.setenv("GBRAIN_DATABASE_URL", "bundled")
    for key in ("GBRAIN_EMBEDDING_MODEL", "GBRAIN_EMBEDDING_DIMENSIONS"):
        monkeypatch.delenv(key, raising=False)
    schema.home().mkdir()
    cfg.update(engine="postgres", database_url="other" if error == "url" else "bundled")
    (schema.home() / "config.json").write_text(json.dumps(cfg))
    if error == "unknown":
        # Refuse both an unknown starting schema and an unreviewed destination.
        if start in (358, 362):
            target = 363
        else:
            start = 349
    if error == "future":
        target = 365
    data["has_vectors"] = True
    before = (schema.home() / "config.json").read_bytes()
    state = {"version": start, "calls": 0}

    def probe(query):
        if "FROM public.content_chunks" in query:
            assert (
                "count(*) FILTER (WHERE embedding IS NOT NULL)" in query
            )  # nosec B101
            assert "FROM public.pages" in query  # nosec B101
            counts = [10, 15, 11]
            if state["calls"]:
                if error == "some_vectors":
                    counts[2] -= 1
                if error == "lost_page":
                    counts[0] -= 1
                if error == "lost_chunk":
                    counts[1] -= 1
            return json.dumps(counts)
        if "persistence_requests" in query and (
            error == "queue" or (error == "queue_after" and state["calls"] > 0)
        ):
            return "f"
        return "f" if error == "authentication" else "t"

    monkeypatch.setattr(schema, "sql", probe)
    monkeypatch.setattr(schema, "current_schema", lambda: state["version"])

    def latest(_):
        assert (
            error != "queue"
        ), "Do not start the native CLI before checking outstanding work"  # nosec B101
        return target

    monkeypatch.setattr(schema, "latest_schema", latest)

    def snapshot_db():
        if error == "lost_vectors" and state["calls"]:
            return data | {"has_vectors": False}
        return data | {
            "conflict": error == "model" or (error == "changed" and state["calls"] > 0)
        }

    monkeypatch.setattr(schema, "snapshot", snapshot_db)

    def migrate(*args, **kwargs):
        assert args == ("init", "--migrate-only", "--json")  # nosec B101
        marker = schema.home() / "aio-migration.json"
        assert json.loads(marker.read_text()) == {
            "from": start,
            "to": target,
        }  # nosec B101
        assert marker.stat().st_mode & 0o777 == 0o600  # nosec B101
        state["calls"] += 1
        if error != "partial":
            state["version"] = target
        if error == "crash_after_stamp":
            raise schema.SetupError("Native migration interrupted")
        if error == "marker_changed":
            marker.write_text(json.dumps({"from": start, "to": target + 1}))
        return json.dumps(
            {
                "status": "failed" if error == "report" else "success",
                "engine": "postgres",
                "mode": "migrate-only",
            }
        )

    monkeypatch.setattr(schema, "cli", migrate)
    if error == "ok":
        schema.validate()
        schema.validate()
    else:
        with pytest.raises(schema.SetupError):
            schema.validate()
    marker = schema.home() / "aio-migration.json"
    assert (schema.home() / "config.json").read_bytes() == before  # nosec B101
    if state["calls"] and error != "ok":
        assert marker.exists()  # nosec B101
        with pytest.raises(schema.SetupError, match="Unfinished"):
            schema.validate()
        with pytest.raises(schema.SetupError, match="Unfinished"):
            schema.record_runtime()
        assert not (schema.home() / "aio-runtime.json").exists()  # nosec B101
    else:
        assert not marker.exists()  # nosec B101
    assert state["calls"] == (
        0
        if error in ("authentication", "url", "model", "unknown", "queue", "future")
        else 1
    )  # nosec B101


@pytest.mark.parametrize(
    "extra",
    (
        "/data /source/brain rw",
        "/data/nested /my-brain rw",
        "/data /backups rw",
        "/data/nested /restore rw",
        "/sessions /session-logs rw",
        "/shared /source rw",
        "/other /data/aio/data/postgres/pg_wal rw",
        "/other /data/aio/data/postgres/pg_tblspc/team rw",
        "/other /data/aio rw",
    ),
)
def test_overlapping_or_redirected_mounts(extra):
    root = Path("/data/aio")
    mount = "8 5 0:7 /data /data/aio rw - tmpfs tmpfs rw\n"
    with pytest.raises(storage.StorageError):
        storage.validate_mounts(
            mount + "9 5 0:7 " + extra + " - tmpfs tmpfs rw",
            root,
            single_paths(root),
            {},
        )


def test_mount_contract():
    root = Path("/data/aio")
    info = "8 5 0:7 /data /data/aio rw - tmpfs tmpfs rw\n9 5 0:7 /data-sessions /session-logs ro - tmpfs tmpfs rw"
    storage.validate_mounts(info, root, single_paths(root), {})
    with pytest.raises(storage.StorageError, match="Scheduled backups"):
        storage.validate_mounts(
            info, root, single_paths(root), {"AIO_BACKUP_ENABLED": "true"}
        )
    with pytest.raises(storage.StorageError, match="Missing"):
        storage.validate_mounts("", root, single_paths(root), {})


@pytest.mark.parametrize(
    "value",
    [
        "http://plain.example",
        "https://private.example/mcp",
        "https://user@proxy.example",
        "https://proxy.example:65536",
        "https://proxy.example:",
        "https://bad.example\n",
        "https://proxy.example?",
        "https://proxy.example#",
        "https://bad|example",
        "https://bad..example",
        "https://127.1",
        "https://999.0.0.1",
        "https://[::1]other",
    ],
)
@pytest.mark.parametrize("key", ["GBRAIN_PUBLIC_URL", "TS_PUBLIC_URL"])
def test_reject_non_origin_override(key, value):
    with pytest.raises((storage.StorageError, ValueError)):
        storage.network({"GBRAIN_LAN_BIND": "192.0.2.7", key: value})


def test_origin_precedence_and_port(monkeypatch):
    env = {"GBRAIN_LAN_BIND": "192.0.2.17", "GBRAIN_HTTP_PORT": "9443"}
    monkeypatch.setattr(Path, "is_socket", lambda _: False)
    assert storage.network(env) == ("https://192.0.2.17:9443", "", "")  # nosec B101
    with pytest.raises(storage.StorageError, match="unavailable"):
        storage.network({**env, "TS_PUBLIC_URL": "auto"})
    monkeypatch.setattr(Path, "is_socket", lambda _: True)
    discovery = Mock(return_value=("local.test", "100.64.0.12"))
    monkeypatch.setattr(storage, "tailnet_identity", discovery)
    assert (
        storage.network({**env, "TS_PUBLIC_URL": "off"})[0] == "https://192.0.2.17:9443"
    )  # nosec B101
    assert (
        storage.network({**env, "TS_PUBLIC_URL": "https://[2001:db8::8]:4443"})[0]
        == "https://[2001:db8::8]:4443"
    )  # nosec B101
    proxy = "https://private.example:9443"
    assert storage.network(
        {**env, "GBRAIN_PUBLIC_URL": proxy, "TS_PUBLIC_URL": "auto"}
    ) == (
        proxy,
        "",
        "",
    )  # nosec B101
    discovery.assert_not_called()
    for policy in ("", "auto"):
        assert storage.network({**env, "TS_PUBLIC_URL": policy}) == (
            "https://local.test:9443",
            "local.test",
            "100.64.0.12",
        )  # nosec B101


def test_magicdns_uses_only_local_fields(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "is_socket", lambda _: True)
    monkeypatch.setattr(storage.os, "access", lambda *args: True)
    data = {
        "Peer": {"other": {"DNSName": "peer.test.", "TailscaleIPs": ["100.64.2.1"]}},
        "Self": {
            "DNSName": "Home.Test.",
            "TailscaleIPs": ["100.64.1.1", "fd7a:115c:a1e0::1"],
        },
    }
    response = Mock(returncode=0, stdout=json.dumps(data).encode())
    run = Mock(return_value=response)
    monkeypatch.setattr(storage.subprocess, "run", run)
    sock = tmp_path / "tailscale.sock"
    assert storage.tailnet_identity(sock) == ("home.test", "100.64.1.1")  # nosec B101
    assert run.call_args.args[0][1:] == [
        "--socket=" + str(sock),
        "status",
        "--json",
    ]  # nosec B101
    assert run.call_args.kwargs["env"] == {"PATH": "/usr/bin:/bin"}  # nosec B101
    data.pop("Self")
    response.stdout = json.dumps(data).encode()
    monkeypatch.setattr(storage.time, "monotonic", Mock(side_effect=[0, 0, 31]))
    monkeypatch.setattr(storage.time, "sleep", Mock())
    with pytest.raises(storage.StorageError, match="No local MagicDNS"):
        storage.tailnet_identity(sock)


@pytest.mark.parametrize(
    "destination",
    [
        "/data/aio/data/postgres/base",
        "/data/aio/gbrain-home",
        "/data/aio/caddy/certs",
        "/source/brain/nested",
        "/my-brain/.git",
        "/session-logs/writable",
        "/backups/gbrain-aio",
        "/restore/partial",
    ],
)
def test_nested_mount_refuses_even_on_different_device(destination):
    root = Path("/data/aio")
    info = "8 5 0:7 /state /data/aio rw - tmpfs tmpfs rw\n"
    info += f"9 5 0:8 /alias {destination} rw - tmpfs tmpfs rw\n"
    with pytest.raises(storage.StorageError, match="nested mount"):
        storage.validate_mounts(info, root, single_paths(root), {})


def test_scheduled_backups_need_writable_storage():
    root = Path("/data/aio")
    info = "8 5 0:7 /state /data/aio rw - tmpfs tmpfs rw\n"
    info += "9 5 0:8 /other /backups ro - tmpfs tmpfs rw"
    storage.validate_mounts(info, root, single_paths(root), {})
    with pytest.raises(storage.StorageError, match="writable"):
        storage.validate_mounts(
            info, root, single_paths(root), {"AIO_BACKUP_ENABLED": "true"}
        )


@pytest.mark.parametrize("path", ["/var/lib/gbrain", "/config/caddy", "/data/postgres"])
def test_inactive_split_mount_must_not_alias_documents(path):
    root = Path("/data/aio")
    info = (
        "8 5 0:7 /state /data/aio rw - tmpfs tmpfs rw\n"
        "9 5 0:8 /docs /source/brain rw - tmpfs tmpfs rw\n"
        f"10 5 0:8 /docs {path} rw - tmpfs tmpfs rw"
    )
    with pytest.raises(storage.StorageError, match="Overlapping"):
        storage.validate_mounts(info, root, single_paths(root), {})
    storage.validate_mounts(
        info.replace("/docs /source", "/different /source"),
        root,
        single_paths(root),
        {},
    )


def test_retained_absolute_source_paths_are_required_before_any_migration(
    tmp_path, monkeypatch
):
    current = tmp_path / "new/.gbrain"
    active = current / "content/id/default"
    old = tmp_path / "old/.gbrain/content/id/default"
    ordinary = tmp_path / "private"
    for p in (active, old, ordinary):
        p.mkdir(parents=True)
    link = tmp_path / "alias"
    link.symlink_to(ordinary, target_is_directory=True)
    monkeypatch.setattr(schema, "home", lambda: current)
    schema.validate_sources([])
    schema.validate_sources([str(active), str(ordinary)])
    for paths in (
        [str(old)],
        [str(tmp_path / "missing")],
        [str(ordinary), str(ordinary)],
        [str(link)],
        ["relative"],
        ["../host"],
        ["/host/../root"],
        [""],
        [None],
        None,
    ):
        with pytest.raises(schema.SetupError, match="Stored source path"):
            schema.validate_sources(paths)


@pytest.mark.parametrize("answer", ("f", "", "t\nf", "unknown", "t"))
def test_pending_native_work(monkeypatch, answer):
    def inspect(query):
        for table in (
            "persistence_requests",
            "persistence_effects",
            "persistence_topology_changes",
            "persistence_worktree_refreshes",
            "persistence_worktrees",
            "page_projection_jobs",
        ):
            assert "public." + table in query  # nosec B101
        for marker in (
            "deferred",
            "queued",
            "running",
            "recovering",
            "withdrawal_mirror_failed",
            "recovery IS NOT NULL",
        ):
            assert marker in query  # nosec B101
        assert query.lstrip().startswith("SELECT") and ";" not in query  # nosec B101
        return answer

    monkeypatch.setattr(schema, "sql", inspect)
    if answer == "t":
        schema.require_quiet()
    else:
        with pytest.raises(schema.SetupError, match="Unfinished native work"):
            schema.require_quiet()


def test_record_uses_both_native_release_and_schema(monkeypatch, tmp_path):
    receipt = tmp_path / "aio-runtime.json"
    monkeypatch.setattr(schema, "home", lambda: tmp_path)
    monkeypatch.setattr(schema, "current_schema", lambda: 343)
    monkeypatch.setattr(schema, "release", lambda: "0.60.784.0")
    assert not schema.runtime_matches(343)  # nosec B101
    schema.record_runtime()
    original = receipt.stat()
    assert schema.runtime_matches(343) and not schema.runtime_matches(331)  # nosec B101
    assert original.st_mode & 0o777 == 0o600  # nosec B101
    schema.record_runtime()
    assert receipt.stat().st_ino == original.st_ino  # nosec B101
    monkeypatch.setattr(schema, "release", lambda: "0.60.785.0")
    assert not schema.runtime_matches(343)  # nosec B101
    receipt.unlink()
    receipt.symlink_to(tmp_path / "missing")
    with pytest.raises(schema.SetupError):
        schema.record_runtime()
    assert receipt.is_symlink() and not (tmp_path / "missing").exists()  # nosec B101


@pytest.mark.parametrize(
    "member", ["notes.md", ".git", "bad\nname", ".gbrain-owner.json"]
)
def test_populated_mount_keeps_all_ownership(tmp_path, monkeypatch, member):
    target = tmp_path / member
    target.write_bytes(b"keep\r\n")
    original = tmp_path.stat()
    change = Mock(side_effect=AssertionError("populated root modified"))
    monkeypatch.setattr(storage.os, "fchown", change)
    assert not storage.prepare_empty_source(tmp_path, {})  # nosec B101
    assert tmp_path.stat().st_ctime_ns == original.st_ctime_ns  # nosec B101
    assert target.read_bytes() == b"keep\r\n"  # nosec B101
    change.assert_not_called()


@pytest.mark.parametrize("kind", ["io", "denied", "swapped", "linked"])
def test_unreadable_or_changed_mount_is_never_treated_as_empty(
    tmp_path, monkeypatch, kind
):
    path = tmp_path / "source"
    path.mkdir()
    change = Mock(side_effect=AssertionError("unverified source modified"))
    scan = storage.os.scandir

    def faulty(fd):
        if kind in ("io", "denied"):
            raise (PermissionError() if kind == "denied" else OSError("failed read"))
        path.rename(tmp_path / "old")
        path.mkdir()
        return scan(fd)

    if kind == "linked":
        path.rename(tmp_path / "original")
        path.symlink_to(tmp_path / "original", target_is_directory=True)
    with monkeypatch.context() as patch:
        patch.setattr(storage.os, "fchown", change)
        patch.setattr(storage.os, "scandir", faulty)
        with pytest.raises((OSError, storage.StorageError)):
            storage.prepare_empty_source(path, {})
    change.assert_not_called()


@pytest.mark.parametrize("uid,gid", [(99, 100), (1317, 1428)])
def test_verified_empty_mount_uses_requested_owner_on_original_fd(
    tmp_path, monkeypatch, uid, gid
):
    values = {} if uid == 99 else {"BRAIN_UID": str(uid), "BRAIN_GID": str(gid)}
    original = tmp_path.stat()
    calls = []

    def capture(fd, owner, group):
        info = storage.os.fstat(fd)
        calls.append((info.st_dev, info.st_ino, owner, group))

    monkeypatch.setattr(storage.os, "fchown", capture)
    assert storage.prepare_empty_source(tmp_path, values)  # nosec B101
    expected = (
        []
        if (original.st_uid, original.st_gid) == (uid, gid)
        else [(original.st_dev, original.st_ino, uid, gid)]
    )
    assert calls == expected  # nosec B101


def test_failed_source_check_precedes_new_storage():
    boot = (REPO_ROOT / "rootfs/etc/cont-init.d/01-bootstrap.sh").read_text()
    assert (
        'source_kind="$(python3 -I /usr/local/lib/gbrain_storage.py prepare-empty-source)"'
        in boot
    )  # nosec B101
    assert "chown " not in boot and "$(find " not in boot  # nosec B101
    assert boot.index("prepare-empty-source") < boot.index(
        'install -d -m 0700 -o postgres -g postgres "${POSTGRES_DATA}"'
    )  # nosec B101


@pytest.mark.parametrize("result", [None, {}, [], [1, 2, True], [3, -1, 0], [3, 2, 3]])
def test_reject_malformed_migration_counts(monkeypatch, result):
    monkeypatch.setattr(schema, "sql", lambda query: json.dumps(result))
    with pytest.raises(schema.SetupError, match="vector counts"):
        schema.migration_counts()


def test_migration_query_counts_populated_and_missing_vectors(monkeypatch):
    # Exercise the aggregate on synthetic rows without a live Postgres server.
    database = sqlite3.connect(":memory:")
    try:
        database.create_function("json_build_array", -1, lambda *args: json.dumps(args))
        database.executescript("""
            ATTACH ':memory:' AS public;
            CREATE TABLE public.pages(id INTEGER);
            CREATE TABLE public.content_chunks(id INTEGER, embedding TEXT);
            INSERT INTO public.pages VALUES(1),(2);
            INSERT INTO public.content_chunks VALUES(1,'a'),(2,'b'),(3,NULL);
        """)
        monkeypatch.setattr(schema, "sql", lambda q: database.execute(q).fetchone()[0])
        assert schema.migration_counts() == [2, 3, 2]  # nosec B101
        database.execute("UPDATE public.content_chunks SET embedding=NULL WHERE id=2")
        assert schema.migration_counts() == [2, 3, 1]  # nosec B101
        database.execute("DELETE FROM public.content_chunks WHERE id=3")
        assert schema.migration_counts() == [2, 2, 1]  # nosec B101
        database.execute("DELETE FROM public.pages WHERE id=2")
        assert schema.migration_counts() == [1, 2, 1]  # nosec B101
    finally:
        database.close()
