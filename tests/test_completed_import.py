"""Historical completed sync with more than one active local source."""

import json
import secrets
from pathlib import Path

import pytest

from tests.test_legacy_storage import schema
from tests.test_native_setup import brain, internal_graph, setup  # noqa: F401


@pytest.fixture()
def imported(request, monkeypatch):
    mount, run, _, rows, writer, evidence = request.getfixturevalue("internal_graph")
    home = setup.home()
    home.chmod(0o700)
    for name in ("need-graph-backfill", "first-sync.enqueued", "first-sync.job"):
        (home / name).chmod(0o666)
    (mount / ".git").mkdir()
    (mount / ".git/HEAD").write_bytes(b"ref: refs/heads/main\n")
    rows.append(dict(rows[0], id="brain", local_path=str(mount)))
    rows.append(dict(rows[0], id="conversations", local_path=None))
    binding = dict(
        writer["bindings"][0],
        source_id="brain",
        local_path=str(mount),
        worktree_id="checkout",
        source_incarnation="incarnation",
        relative_path="",
        topology_generation=1,
        owner_epoch=1,
    )
    writer["bindings"].append(binding)
    writer["onboarding"]["sources"].append({"source_id": "brain", "state": "ready"})
    stamp = {
        "version": 1,
        "brainId": writer["brain_id"],
        "worktreeId": "checkout",
        "token": secrets.token_hex(16),
        "root": str(mount),
    }
    parent = dict(stamp, hostId="original", coordinationPath="/coord")
    private = home / "persistence"
    setup.save(private / "host.json", {"version": 1, "id": "original"})
    setup.save(mount / ".gbrain-owner.json", stamp)
    setup.save(setup.reservation(mount), parent)
    setup.save(private / "source-parent-reservation.json", parent)

    # One native content tree, five other managed checkouts and one DB-only
    # source accompany the primary Git checkout. Keep source names synthetic.
    for n in range(5):
        name = f"team-{n}"
        other = home / "projects" / name
        other.mkdir(parents=True)
        rows.append(dict(rows[0], id=name, local_path=str(other)))
    siblings = {}
    for row in rows:
        name = row["id"]
        if name == "brain" or row["local_path"] is None:
            continue
        other = Path(row["local_path"])
        second = dict(
            stamp, root=str(other), worktreeId=name, token=secrets.token_hex(16)
        )
        setup.save(other / ".gbrain-owner.json", second)
        setup.save(
            setup.reservation(other),
            dict(second, hostId="original", coordinationPath=f"/{name}"),
        )
        siblings[name] = str(other)

    def native(*args):
        if args == ("sources", "list", "--json"):
            return json.dumps({"sources": rows})
        assert args == ("sources", "writer", "status", "brain", "--json")  # nosec B101
        return json.dumps(writer)

    def query(statement, **params):
        if "to_regclass" in statement:
            return "t"
        if "json_agg(id)" in statement:
            return "[]"
        if statement == setup.BACKUP_BINDING:
            current = dict(
                binding, brain_id=writer["brain_id"], coordination_path="/coord"
            )
            del current["state"]
            for key in ("owner_epoch", "topology_generation"):
                current[key] = str(binding[key])
            name = params["source"]
            if name in siblings:
                current.update(
                    source_id=name,
                    worktree_id=name,
                    local_path=siblings[name],
                    coordination_path=f"/{name}",
                    adoption=evidence.get("sibling_adoption"),
                )
            return json.dumps(current)
        assert params == {
            "target": "brain",
            "owner": "original",
            "mount": str(mount),
        }  # nosec B101
        for check in (
            "status='completed'",
            "data->>'sourceId'=:'target'",
            "first-boot-sync:",
            "s.incarnation",
            "w.owner_host_id=:'owner'",
            "federated_read=ARRAY[:'target']",
            "source_grant IS NULL",
            "client_secret_expires_at",
            "source_path",
            "j.status NOT IN",
            "b.worktree_id=r.worktree_id",
            "j.data->>'sourceId'=r.source_id",
        ):
            assert check in statement  # nosec B101
        if "change" in evidence:
            evidence["change"]()
        return evidence["result"]

    monkeypatch.setattr(setup, "cli", native)
    monkeypatch.setattr(setup, "sql", query)
    monkeypatch.setattr(schema, "sql", lambda _: evidence.get("quiet", "t"))
    return mount, run, rows, binding, evidence


def test_completed_import_survives_restart_without_automation(imported):
    mount, run, _, _, _ = imported
    home = setup.home()

    def snapshot():
        return {
            p: (p.read_bytes(), p.stat().st_ino, p.stat().st_ctime_ns)
            for p in (*mount.rglob("*"), *home.rglob("*"), setup.reservation(mount))
            if p.is_file() and p.name != "aio-status.json"
        }

    before = snapshot()
    for _ in range(2):
        setup.main()
        assert setup.read(home / "aio-status.json") == {
            "state": "existing_configuration",
            "source": "brain",
            "graph_pending": True,
            "scoped_access": True,
        }  # nosec B101
        assert snapshot() == before  # nosec B101
        for name in ("awaiting-import", "ready", "verified", "scheduled", "source"):
            assert not (run / name).exists()  # nosec B101


@pytest.mark.parametrize(
    "fault",
    [
        "denied",
        "pending",
        "late-work",
        "other-root",
        "mirror",
        "archived",
        "external",
        "receipt",
        "linked",
        "writable-home",
        "unverified",
        "first",
        "migration",
        "graph-done",
        "new-marker",
        "owner-epoch",
        "changed-source",
        "new-journal",
        "missing-git",
        "missing-host",
        "secondary-owner",
        "secondary-swap",
        "secondary-alias",
        "sibling-token",
        "sibling-adoption",
        "later-adoption",
        "sibling-missing",
        "archived-db-only",
        "duplicate-id",
        "first-sync-replaced",
    ],
)
def test_completed_import_fails_closed(imported, fault):
    mount, run, rows, binding, evidence = imported
    home = setup.home()
    job = home / "first-sync.job"
    if fault == "denied":
        evidence["result"] = "f"
    elif fault == "pending":
        evidence["quiet"] = "f"
    elif fault == "late-work":
        evidence["change"] = lambda: evidence.update(quiet="f")
    elif fault == "other-root":
        rows[0]["local_path"] = str(mount.parent)
    elif fault == "mirror":
        rows[0]["mirror_read_only"] = True
    elif fault == "archived":
        rows[0]["archived"] = True
    elif fault == "external":
        rows.append(dict(rows[0], id="extra", local_path=str(mount.parent)))
    elif fault == "receipt":
        job.write_bytes(b"1\n")
    elif fault == "linked":
        (home / "other").hardlink_to(job)
    elif fault == "writable-home":
        home.chmod(0o777)
    elif fault == "unverified":
        (home / setup.UNVERIFIED).touch()
    elif fault == "first":
        (home / "need-first-sync").touch()
    elif fault == "migration":
        (home / "aio-migration.json").touch()
    elif fault == "graph-done":
        (home / "graph-backfill.done").touch()
    elif fault == "new-marker":
        evidence["change"] = lambda: (home / "need-first-sync").touch()
    elif fault == "owner-epoch":
        evidence["change"] = lambda: binding.update(owner_epoch=2)
    elif fault == "changed-source":
        evidence["change"] = lambda: rows[0].update(archived=True)
    elif fault == "new-journal":
        evidence["change"] = lambda: (home / "aio-setup.json").touch()
    elif fault == "missing-git":
        (mount / ".git/HEAD").unlink()
    elif fault == "secondary-owner":
        path = setup.reservation(Path(rows[0]["local_path"]))
        setup.save(path, dict(setup.read(path), hostId="other"))
    elif fault == "secondary-swap":
        path = setup.reservation(Path(rows[0]["local_path"]))
        evidence["change"] = lambda: path.unlink()
    elif fault == "secondary-alias":
        alias = home / "other" / "default"
        alias.parent.mkdir()
        alias.symlink_to(rows[0]["local_path"])
        rows[0]["local_path"] = str(alias)
    elif fault in ("sibling-adoption", "later-adoption"):

        def takeover():
            evidence["sibling_adoption"] = "1:8d426bca-d4ba-4c86-bf99-4536ea386d30"

        if fault == "later-adoption":
            evidence["change"] = takeover
        else:
            takeover()
    elif fault == "sibling-token":
        path = setup.reservation(Path(rows[-1]["local_path"]))
        setup.save(path, dict(setup.read(path), token=secrets.token_hex(16)))
    elif fault == "sibling-missing":
        (Path(rows[-1]["local_path"]) / ".gbrain-owner.json").unlink()
    elif fault == "archived-db-only":
        rows[2]["archived"] = True
    elif fault == "duplicate-id":
        rows[-1]["id"] = rows[-2]["id"]
    elif fault == "first-sync-replaced":
        replacement = home / "replacement"
        replacement.write_bytes(job.read_bytes())
        replacement.chmod(0o600)
        evidence["change"] = lambda: replacement.replace(job)
    elif fault == "missing-host":
        (home / "persistence/host.json").unlink()
    setup.main()
    assert (run / "awaiting-import").exists()  # nosec B101
    assert not (run / "ready").exists()  # nosec B101
    assert not setup.read(home / "aio-status.json").get("scoped_access")  # nosec B101
    if fault == "unverified":
        assert (home / setup.UNVERIFIED).exists()  # nosec B101


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("", True),
        ("UPDATE minion_jobs SET status='delayed'", True),
        ("UPDATE minion_jobs SET status='active'", False),
        ("UPDATE minion_jobs SET name='sync'", False),
        ("UPDATE minion_jobs SET queue='other'", False),
        ("UPDATE minion_jobs SET idempotency_key='unrelated'", False),
        ("UPDATE minion_jobs SET data=json_remove(data,'$.slug')", False),
        ("UPDATE minion_jobs SET data=json_set(data,'$.sourceId','brain')", False),
        ("UPDATE minion_jobs SET data=json_set(data,'$.source','sync')", False),
        ("UPDATE minion_jobs SET data=json_set(data,'$.slug','other')", False),
        ("UPDATE persistence_requests SET operation='delete_page'", False),
        ("UPDATE persistence_requests SET state='queued'", False),
        ("UPDATE persistence_requests SET recovery='pending'", False),
        ("UPDATE persistence_requests SET source_incarnation='old'", False),
        ("UPDATE persistence_source_bindings SET worktree_id='other'", False),
        ("UPDATE persistence_source_bindings SET source_incarnation='old'", False),
        ("UPDATE sources SET local_path=NULL", False),
        ("DELETE FROM persistence_requests", False),
        ("INSERT INTO minion_jobs(name,status) VALUES ('sync','waiting')", False),
    ],
)
def test_secondary_fact_job(change, expected):
    """Exercise the actual predicate with synthetic native rows and a stale binding."""
    import sqlite3
    from contextlib import closing

    with closing(sqlite3.connect(":memory:")) as db:
        db.executescript("""
            CREATE TABLE sources(id,incarnation,local_path);
            CREATE TABLE persistence_source_bindings(source_id,source_incarnation,worktree_id);
            CREATE TABLE persistence_requests(id,source_id,source_incarnation,worktree_id,
                operation,state,slug,recovery);
            CREATE TABLE minion_jobs(name,status,queue,idempotency_key,data);
            INSERT INTO sources VALUES ('team','new','/private/team');
            INSERT INTO persistence_source_bindings VALUES ('team','new','tree');
            INSERT INTO persistence_requests VALUES
                ('req','team','new','tree','put_page','committed','note',NULL);
            INSERT INTO minion_jobs VALUES
                ('facts-absorb','waiting','default','facts-absorb:write:req',
                 '{"source":"mcp:put_page","slug":"note","sourceId":"team","persistence_request_id":"req"}');
        """)
        if change:
            db.execute(change)

        def allowed(predicate):
            # SQLite has JSON extraction but no public schema or Postgres casts.
            query = ("SELECT TRUE " + predicate).replace("public.", "")
            query = query.replace("::text", "").replace("::uuid", "")
            query = query.replace(":'target'", "'brain'").replace(
                "SELECT FROM", "SELECT 1 FROM"
            )
            return bool(db.execute(query).fetchone()[0])

        assert not allowed(setup.QUIET_JOBS)  # nosec B101
        assert allowed(setup.COMPLETED_JOBS) is expected  # nosec B101
