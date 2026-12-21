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
