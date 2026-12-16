"""Select a source once, then defer to the saved GBrain identity on every boot."""

import fcntl
import hashlib
import json
import os
import re
import stat
import subprocess  # nosec B404 - named local CLI commands only
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

from gbrain_settings import TRUE, SetupError, first_install_file, fresh_options

MOUNT = Path("/source/brain")
HISTORIC = Path("/my-brain")
RUN = Path("/run/gbrain-aio")


def require(ok, reason):
    if not ok:
        raise SetupError(reason)


def read(path):
    require(path.is_file() and not path.is_symlink(), "Missing or unsafe state file.")
    value = json.loads(path.read_bytes())
    require(isinstance(value, dict), "Expected a JSON object.")
    return value


def atomic(path, data, *, replace=True):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        tmp = Path(fh.name)
        try:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
            if replace:
                tmp.replace(path)
            else:
                os.link(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def save(path, obj):
    atomic(path, (json.dumps(obj, indent=2) + "\n").encode())


def command(*args, timeout=300, env=None, stdin=None):
    # Never echo output, model requests, connection strings or arbitrary settings.
    require(args[0] in {"gbrain", "psql"}, "Unsupported command.")
    try:
        proc = subprocess.run(  # nosec B603 - fixed programs, separate arguments and no shell
            args,
            text=True,
            capture_output=True,
            input=stdin,
            timeout=timeout,
            check=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise SetupError(f"{args[0]} timed out. Check the service and retry.") from exc
    name = " ".join(args[:2]) if args[0] == "gbrain" else args[0]
    require(
        proc.returncode == 0,
        f"{name} failed (exit {proc.returncode}). Check configuration and storage.",
    )
    return proc.stdout


def cli(*args, **kwargs):
    return command("gbrain", *args, **kwargs)


def sql(query, **values):
    """Read-only preflight and coverage queries, with no password in argv."""
    con = urlsplit(os.environ["GBRAIN_DATABASE_URL"])
    env = dict(
        os.environ,
        PGHOST=con.hostname,
        PGPORT=str(con.port or 5432),
        PGUSER=unquote(con.username),
        PGPASSWORD=unquote(con.password),
        PGDATABASE=unquote(con.path[1:]),
        PGOPTIONS="-c default_transaction_read_only=on",
    )
    variables = [f"--set={k}={v}" for k, v in values.items()]
    return command(
        "psql",
        "-XAtq",
        "--set=ON_ERROR_STOP=1",
        *variables,
        env=env,
        stdin=query + ";\n",
        timeout=30,
    ).strip()


def source_at(rows, mount):
    """The path identifies a binding. A template's default name proves nothing."""
    if mount.is_dir():
        matches = [
            r
            for r in rows
            if r.get("local_path")
            and Path(r["local_path"]).resolve() == mount.resolve()
        ]
    else:
        matches = [
            r
            for r in rows
            if r["id"] == "default"
            and r.get("local_path")
            and Path(r["local_path"]).resolve().is_relative_to(home() / "content")
        ]
    if not matches:
        return None
    require(
        len(matches) == 1
        and not matches[0].get("archived")
        and not matches[0].get("mirror_read_only"),
        "Ambiguous, archived or read-only source.",
    )
    source = matches[0]["id"]
    require(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", source), "Invalid source ID.")
    return source


def home():
    return Path(os.environ["GBRAIN_HOME"]) / ".gbrain"


def reservation(mount):
    suffix = hashlib.sha256(os.fsencode(mount)).hexdigest()
    return mount.parent / f".gbrain-owner-{suffix}.json"


def private_record(path):
    info = path.lstat()
    require(
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and info.st_size < 65536
        and info.st_uid == os.geteuid()
        and not info.st_mode & 0o077,
        "Unsafe ownership record. Restore the original private file.",
    )
    return read(path)


def verify_writer(source, mount):
    """Restore only the exact parent bytes paired to the on-disk stamp and DB.

    GBrain checks the inode, host, incarnation and coordination lock. A copy
    remains fenced until an administrator completes native writer recovery.
    """

    def status():
        doc = json.loads(cli("sources", "writer", "status", source, "--json"))
        bindings = [b for b in doc["bindings"] if b["source_id"] == source]
        require(
            len(bindings) == 1
            and doc.get("enabled")
            and not doc["admin_lock"]["locked"],
            "Check GBrain writer status and the active administrative lock.",
        )
        binding = bindings[0]
        require(
            binding["owner_host_id"] == doc["local_host_id"]
            and binding["state"] == "active",
            "Writer belongs to a different host or is inactive.",
        )
        return doc, binding

    doc, binding = status()
    if mount.is_dir():
        require(
            Path(binding["local_path"]).resolve() == mount.resolve(),
            "Writer root differs.",
        )
        stamp = private_record(mount / ".gbrain-owner.json")
        root = Path(stamp["root"])
        require(
            root in {mount, mount.resolve()}, "Owner stamp belongs to another path."
        )
        parent = reservation(root)
        saved = home() / "persistence/source-parent-reservation.json"
        require(not saved.parent.is_symlink(), "Unsafe persistence directory.")
        original = parent if os.path.lexists(parent) else saved
        record = private_record(original)
        require(
            all(
                record.get(k) and record[k] == stamp.get(k)
                for k in ("version", "token", "brainId", "worktreeId", "root")
            )
            and record["version"] == 1
            and record["brainId"] == doc["brain_id"]
            and record["hostId"] == doc["local_host_id"]
            and record["worktreeId"] == binding["worktree_id"],
            "Ownership records do not match the current database.",
        )
        if original == saved:
            if root == HISTORIC and parent.parent == Path("/"):
                # The old template's parent is /. Only the launcher may put
                # the verified bytes there, using an inherited private fd.
                with os.fdopen(3, "wb") as legacy:
                    legacy.write(saved.read_bytes())
                    legacy.flush()
                    os.fsync(legacy.fileno())
                raise SystemExit(75)
            atomic(parent, saved.read_bytes(), replace=False)
            doc, _ = status()
        elif os.path.lexists(saved):
            require(
                private_record(saved) == record,
                "Saved reservation conflicts with the active one.",
            )
    states = [
        s["state"] for s in doc["onboarding"]["sources"] if s["source_id"] == source
    ]
    require(
        states == ["ready"],
        "Writer recovery required. Inspect gbrain sources writer status.",
    )
    if mount.is_dir() and not os.path.lexists(saved):
        atomic(saved, parent.read_bytes(), replace=False)
    return binding["local_path"]


def sources():
    return json.loads(cli("sources", "list", "--json"))["sources"]


def internal_only(rows):
    """A legacy server can have unbound database sources alongside its content.

    Never select one of these rows as the owner of an external mount. A
    mapped source outside the managed tree indicates a different migration.
    """
    content = home() / "content"
    if content.is_symlink():
        return False
    active = False
    for row in rows:
        if "local_path" not in row:
            return False
        path = row["local_path"]
        if path is None:
            continue
        if not isinstance(path, str) or not Path(path).is_absolute():
            return False
        if content not in Path(path).resolve().parents:
            return False
        if not row.get("archived") and not row.get("mirror_read_only"):
            active = True
    return active


def fresh_plan(mount):
    args, flags = fresh_options(os.environ)
    mounted = mount.is_dir()
    empty = mounted and not any(mount.iterdir())
    if mounted:
        require(
            not os.path.lexists(mount / ".gbrain-owner.json")
            and not os.path.lexists(reservation(mount))
            and not os.path.lexists(mount / ".gbrain-managed")
            and not os.path.lexists(
                home() / "persistence/source-parent-reservation.json"
            ),
            "Existing writer evidence. Restore its matching configuration and database.",
        )
        require(not mount.is_symlink(), "Use /source/brain for a new install.")
    if empty:
        args += ["--content-root", str(mount), "--git"]
    source = "default" if empty or not mounted else "brain"
    return {
        "version": 1,
        "phase": "starting",
        "source": source,
        "mount": str(mount.resolve()) if mounted else "",
        "inode": mount.stat().st_ino if mounted else None,
        "options": fingerprint(args, flags),
        "plain_import_pending": source == "brain"
        and not ((mount / ".git").is_dir() and not (mount / ".git").is_symlink()),
    }


def fingerprint(args, flags):
    stable = [arg for arg in args if arg != "--skip-embed-check"]
    return hashlib.sha256(
        json.dumps([stable, flags], sort_keys=True).encode()
    ).hexdigest()


def resume(state, journal, config, mount):
    args, flags = fresh_options(os.environ)
    source = state["source"]
    if state["mount"] and source == "default":
        args += ["--content-root", str(mount), "--git"]
    require(
        state["options"] == fingerprint(args, flags)
        and state["mount"] == (str(mount.resolve()) if mount.is_dir() else "")
        and state["inode"] == (mount.stat().st_ino if mount.is_dir() else None),
        "Unfinished setup. Restore its original settings and mount before resuming.",
    )
    if not config.exists():
        require(
            state["phase"] == "starting"
            and (not state["mount"] or source == "brain" or not any(mount.iterdir())),
            "Interrupted initialization changed the mount. Inspect it before recovery.",
        )
        cli(*args)
    cfg = read(config)
    require(
        cfg.get("engine") == "postgres" and cfg.get("schema_pack") == args[3],
        "Incomplete native configuration.",
    )
    if "--embedding-model" in args:
        model = args[args.index("--embedding-model") + 1]
        require(
            cfg.get("embedding_model") == model
            and cfg.get("embedding_dimensions")
            and (
                "--embedding-dimensions" not in args
                or cfg["embedding_dimensions"]
                == int(args[args.index("--embedding-dimensions") + 1])
            ),
            "Incomplete or changed native embedding configuration.",
        )
    else:
        require(cfg.get("embedding_disabled"), "Keyword-only setup failed.")
    rows = sources()
    current = source_at(rows, mount)
    if current is None and source == "brain" and state["phase"] == "starting":
        require(
            [r["id"] for r in rows] == ["default"]
            and not rows[0]["page_count"]
            and not os.path.lexists(mount / ".gbrain-owner.json")
            and not os.path.lexists(reservation(mount)),
            "Partial source registration. Check writer recovery before retrying.",
        )
        cli("sources", "add", source, "--path", str(mount), "--no-federated")
        current = source_at(sources(), mount)
    require(
        current == source,
        "Native source registration incomplete. Check the writer and mount.",
    )
    writer_path = verify_writer(source, mount)
    state["phase"] = "settings"
    save(journal, state)
    if state.get("configured") is None:
        adjusted = first_install_file(cfg, os.environ)
        if adjusted != cfg:
            save(config, adjusted)
        cli("sources", "default", source)
        state["configured"] = []
        save(journal, state)
    for key, value in flags.items():
        if key not in state["configured"]:
            cli("config", "set", key, value)
            state["configured"].append(key)
            save(journal, state)
    for marker in ("need-first-sync", "need-first-doctor", "need-graph-backfill"):
        (home() / marker).touch(mode=0o600)
    save(
        journal,
        {
            "version": 1,
            "phase": "configured",
            "source": source,
            "mount": state["mount"],
            "plain_import_pending": state.get("plain_import_pending", False),
        },
    )
    return source, writer_path


def boot(mount, run):
    config = home() / "config.json"
    journal = home() / "aio-setup.json"
    state = read(journal) if os.path.lexists(journal) else None
    if state:
        require(
            state.get("version") == 1
            and state.get("phase") in ("starting", "settings", "configured"),
            "Unknown setup journal.",
        )
    if state is None and not os.path.lexists(config):
        require(
            sql("SELECT count(*) FROM pg_tables WHERE schemaname='public'") == "0",
            "Existing database without config.json. Restore its matching GBrain home.",
        )
        state = fresh_plan(mount)
        save(journal, state)
    if state and state["phase"] != "configured":
        source, writer_path = resume(state, journal, config, mount)
    else:
        require(
            read(config).get("engine") == "postgres"
            and sql("SELECT to_regclass('public.sources') IS NOT NULL") == "t",
            "Existing config requires its original PostgreSQL database.",
        )
        rows = sources()
        source = source_at(rows, mount)
        if source is None and state is None and mount.is_dir() and internal_only(rows):
            # Some older AIO releases served the internal brain even when the
            # attempted registration of an empty Git checkout failed. Preserve
            # those clients but do not assign or index the unowned directory.
            print(
                "Unregistered mount. Existing sources only. Inspect sources before writing.",
                file=sys.stderr,
            )
            save(home() / "aio-status.json", {"state": "unregistered_mount"})
            return
        require(
            source
            and (
                mount.is_dir()
                or not any(
                    r.get("local_path") in (str(mount), "/my-brain") for r in rows
                )
            ),
            "Expected source mount missing or unregistered. Check gbrain sources list --json.",
        )
        try:
            writer_path = verify_writer(source, mount)
        except (FileNotFoundError, SetupError):
            # Preserve the native inspection/transfer path on restored copies.
            print(
                "GBrain writer recovery required. Background work paused.",
                file=sys.stderr,
            )
            save(
                home() / "aio-status.json",
                {"state": "recovery_required", "source": source},
            )
            return
    if mount.is_dir():
        require(
            Path(writer_path) in {mount, mount.resolve()},
            "Unrecognized registered path.",
        )
        if state and state.get("plain_import_pending"):
            # Native plain-directory sync can rewrite the original Markdown
            # even without embeddings. Pausing just the provider is insufficient.
            save(
                home() / "aio-status.json",
                {"state": "awaiting_import", "source": source},
            )
            print(
                "Automatic import paused. Back up plain files and review the "
                "first import instructions before accepting Markdown changes.",
                file=sys.stderr,
            )
            return
        atomic(run / "source", (source + "\n").encode())
        atomic(run / "path", (writer_path + "\n").encode())
    background = os.environ.get("AIO_BACKGROUND_TASKS", "").lower()
    if (background in TRUE or (not background and state is None)) and mount.is_dir():
        atomic(run / "scheduled", b"")
    atomic(run / "ready", (source + "\n").encode())
    print(f"GBrain setup complete for {source}. Check aio-status.json for indexing.")


def accept_plain_import(mount, run):
    journal = home() / "aio-setup.json"
    state = read(journal)
    require(
        state.get("version") == 1
        and state.get("phase") == "configured"
        and state.get("plain_import_pending") is True
        and state.get("source") == "brain"
        and mount.is_dir()
        and not mount.is_symlink()
        and not os.path.lexists(mount / ".git")
        and state.get("mount") == str(mount.resolve())
        and (home() / "need-first-sync").is_file()
        and not os.path.lexists(run / "ready")
        and read(home() / "aio-status.json")
        == {"state": "awaiting_import", "source": "brain"},
        "No matching plain folder is waiting for its first import.",
    )
    require(
        source_at(sources(), mount) == "brain"
        and Path(verify_writer("brain", mount)) == mount,
        "Check the original source and writer before accepting import.",
    )
    save(journal, {**state, "plain_import_pending": False})
    print("Accepted first import. Restart this container and check aio-status.json.")


def main(*, approve=False):
    home().mkdir(mode=0o700, exist_ok=True)
    with (RUN / "setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if approve:
            accept_plain_import(MOUNT, RUN)
            return
        for name in ("ready", "source", "path", "scheduled"):
            (RUN / name).unlink(missing_ok=True)
        boot(MOUNT, RUN)


if __name__ == "__main__":
    try:
        require(
            sys.argv[1:] in ([], ["--accept-plain-import"]), "Unknown setup option."
        )
        main(approve=bool(sys.argv[1:]))
    except SetupError as exc:
        print(f"GBrain setup stopped. {exc}", file=sys.stderr)
        sys.exit(1)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        print(
            f"GBrain setup stopped. Invalid or inaccessible state ({type(exc).__name__}).",
            file=sys.stderr,
        )
        sys.exit(1)
