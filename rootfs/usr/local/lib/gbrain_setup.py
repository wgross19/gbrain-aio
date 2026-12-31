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
PROVIDER_TEST = ("providers", "test", "--touchpoint", "embedding")
NATIVE_TEST = ("bun", "run", "/opt/gbrain/src/cli.ts", *PROVIDER_TEST)
SCHEMA_CLI = ("bun", "run", "/opt/gbrain/src/cli.ts")
SCHEMA_COMMANDS = (
    (*SCHEMA_CLI, "apply-migrations", "--list", "--json", "--require-db"),
    (*SCHEMA_CLI, "init", "--migrate-only", "--json"),
)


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
    # A durable intent must reach the directory before native init, source
    # registration or sync starts. A file-only flush can lose a rename.
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def save(path, obj):
    atomic(path, (json.dumps(obj, indent=2) + "\n").encode())


def command(*args, timeout=300, env=None, stdin=None):
    # Never echo output, model requests, connection strings or arbitrary settings.
    require(
        args[0] in {"gbrain", "psql", "git"}
        or args == NATIVE_TEST
        or args in SCHEMA_COMMANDS,
        "Unsupported command.",
    )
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
    # This one native command does not read database overrides. Keep its
    # preselected endpoint instead of re-sourcing the saved template URL.
    if args == PROVIDER_TEST and "env" in kwargs:
        return command(*NATIVE_TEST, **kwargs)
    return command("gbrain", *args, **kwargs)


def sql(query, **values):
    """Read-only preflight and coverage queries, with no password in argv."""
    con = urlsplit(os.environ["GBRAIN_DATABASE_URL"])
    # Ignore inherited libpq service and address overrides. The application
    # connection string selects the server even on an old saved template.
    env = {
        "PATH": os.environ["PATH"],
        "PGHOST": con.hostname,
        "PGPORT": str(con.port or 5432),
        "PGUSER": unquote(con.username),
        "PGPASSWORD": unquote(con.password),
        "PGDATABASE": unquote(con.path[1:]),
        "PGOPTIONS": "-c default_transaction_read_only=on",
    }
    variables = [f"--set={k}={v}" for k, v in values.items()]
    return command(
        "psql",
        "-XAtqw",
        "--set=ON_ERROR_STOP=1",
        *variables,
        env=env,
        stdin=query + ";\n",
        timeout=30,
    ).strip()


def check_source_id(source):
    # Match upstream src/core/source-id.ts. In particular, never forward
    # the native all-sources sentinel from a damaged or obsolete record.
    require(
        isinstance(source, str)
        and re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?", source),
        "Unsupported source ID. Preserve the original records for recovery.",
    )


def source_at(rows, mount):
    """The path identifies a binding. A template's default name proves nothing."""
    if mount.is_dir():
        matches = [
            r
            for r in rows
            if r.get("local_path")
            and Path(r["local_path"]).is_absolute()
            and Path(r["local_path"]).resolve() == mount.resolve()
        ]
    else:
        if not internal_only(rows):
            return None
        matches = [
            r
            for r in rows
            if r["id"] == "default"
            and r.get("local_path")
            and Path(r["local_path"]).is_dir()
            and Path(r["local_path"]).resolve() == Path(r["local_path"])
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
    check_source_id(source)
    return source


def home():
    return Path(os.environ["GBRAIN_HOME"]) / ".gbrain"


def reservation(mount):
    suffix = hashlib.sha256(os.fsencode(mount)).hexdigest()
    return mount.parent / f".gbrain-owner-{suffix}.json"


def private_record(path):
    # Validate and use the very same bytes, including for a legacy parent restore.
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(fd)
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and 0 < info.st_size <= 16384
                and info.st_uid == os.geteuid()
                and not info.st_mode & 0o077,
                "Unsafe ownership record. Restore the original private file.",
            )
            raw = handle.read(16385)
        record = json.loads(raw)
        require(
            isinstance(record, dict)
            and type(record.get("version")) is int
            and 0 < len(raw) <= 16384,
            "Invalid ownership record.",
        )
        return record, raw
    except (OSError, ValueError) as exc:
        raise SetupError("Missing or invalid private ownership record.") from exc


BACKUP_PROOF = "backup-writer.json"
BACKUP_ERROR = (
    "GBrain writer changed or could not be verified. Scheduled backups paused."
)

# Compare the native status accepted at startup with committed rows. Running
# writer status again can add Git excludes or clean up retired markers.
BACKUP_BINDING = """
SELECT json_build_object(
       'brain_id',p.brain_id,'source_id',s.id,'source_incarnation',s.incarnation,
       'worktree_id',b.worktree_id,'relative_path',b.relative_path,
       'topology_generation',b.topology_generation::text,'owner_host_id',w.owner_host_id,
       'owner_epoch',w.owner_epoch::text,'local_path',h.local_path,
       'coordination_path',h.coordination_path,
       'adoption',(SELECT value FROM public.config
                   WHERE key='checkout_adoption.'||w.id::text))
FROM public.sources s
JOIN public.persistence_source_bindings b ON b.source_id=s.id
     AND b.source_incarnation=s.incarnation
JOIN public.persistence_worktrees w ON w.id=b.worktree_id
JOIN public.persistence_host_bindings h ON h.worktree_id=w.id AND h.host_id=w.owner_host_id
CROSS JOIN public.persistence_brain p
WHERE p.singleton=1 AND p.enabled IS TRUE AND s.id=:'source'
      AND s.archived IS FALSE AND COALESCE(s.config->>'mirror_read_only','false') <> 'true'
      AND w.state='active' AND h.local_path=s.local_path
      AND NOT EXISTS (SELECT FROM public.config c WHERE c.key='persistence.writer_admin_lock'
                      AND c.value IS DISTINCT FROM ''
                      AND (nullif(c.value,'')::jsonb->'locked') IS DISTINCT FROM 'false'::jsonb)
"""


def check_adoption(stamp, parent, binding):
    """A copied checkout can keep its token and host after another copy takes over."""
    reason = (
        "Checkout adoption differs. Preserve all copies and check the native writer."
    )
    require(isinstance(binding, dict), reason)
    saved = parent.get("adoption")
    current = binding.get("adoption")
    require(
        ("adoption" in stamp) == ("adoption" in parent)
        and stamp.get("adoption") == saved,
        reason,
    )
    if current is None and "adoption" not in parent:
        return  # Historical installations have no adoption record.
    # Native GBrain uses <owner epoch>:<uuid>. A transfer advances the
    # epoch, so a previous database adoption alone no longer grants ownership.
    epoch = str(binding.get("owner_epoch"))
    require(
        re.fullmatch(r"0|[1-9][0-9]{0,18}", epoch)
        and isinstance(current, str)
        and re.fullmatch(
            r"(0|[1-9][0-9]{0,18}):[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", current
        )
        and int(current.split(":")[0]) <= int(epoch),
        reason,
    )
    require(
        saved == current
        or ("adoption" not in parent and not current.startswith(epoch + ":")),
        reason,
    )


def backup_snapshot(mount, root, expected):
    require(
        mount.is_dir()
        and mount.resolve(strict=True) == root
        and root in (mount, HISTORIC)
        and not (home() / "persistence").is_symlink(),
        BACKUP_ERROR,
    )
    directory = root.stat()
    host, host_bytes = private_record(home() / "persistence/host.json")
    stamp, stamp_bytes = private_record(root / ".gbrain-owner.json")
    parent, live = private_record(reservation(root))
    check_adoption(stamp, parent, expected)
    _, saved = private_record(home() / "persistence/source-parent-reservation.json")
    require(
        live == saved
        and host["version"] == stamp["version"] == parent["version"] == 1
        and host["id"] == parent["hostId"] == expected["owner_host_id"]
        and stamp["brainId"] == parent["brainId"] == expected["brain_id"]
        and stamp["worktreeId"] == parent["worktreeId"] == expected["worktree_id"]
        and stamp["root"] == parent["root"] == expected["local_path"] == str(root)
        and stamp["token"]
        and stamp["token"] == parent["token"]
        and parent["coordinationPath"] == expected["coordination_path"],
        BACKUP_ERROR,
    )
    digest = hashlib.sha256()
    # Bind the actual mounted directory as well as each private file's bytes.
    for data in (
        host_bytes,
        stamp_bytes,
        live,
        json.dumps({"adoption": None, **expected}, sort_keys=True).encode(),
    ):
        digest.update(hashlib.sha256(data).digest())
    return {
        "version": 1,
        "device": directory.st_dev,
        "inode": directory.st_ino,
        "identity": digest.hexdigest(),
    }


def capture_backup_writer(mount, record, binding, initial):
    # A backup-specific failure must not interrupt a valid foreground session.
    # Leave no receipt, so the scheduler cannot rotate existing points.
    try:
        expected = {
            key: binding[key]
            for key in (
                "source_id",
                "source_incarnation",
                "worktree_id",
                "relative_path",
                "owner_host_id",
                "local_path",
            )
        }
        expected.update(
            brain_id=record["brainId"],
            coordination_path=record["coordinationPath"],
            topology_generation=str(binding["topology_generation"]),
            owner_epoch=str(binding["owner_epoch"]),
            adoption=binding.get("adoption"),
        )
        receipt = backup_snapshot(mount, Path(record["root"]), expected)
        require(
            (receipt["device"], receipt["inode"]) == (initial.st_dev, initial.st_ino),
            BACKUP_ERROR,
        )
        save(RUN / BACKUP_PROOF, receipt)
    except (KeyError, OSError, SetupError, ValueError, TypeError):
        if os.environ.get("AIO_BACKUP_ENABLED") == "true":
            print(BACKUP_ERROR, file=sys.stderr)


def check_backup_writer():
    # No setup, native CLI, restoration, file creation or in-place repair.
    receipt, _ = private_record(RUN / BACKUP_PROOF)
    source = (RUN / "source").read_text().rstrip("\n")
    check_source_id(source)
    require((RUN / "ready").read_text() == source + "\n", BACKUP_ERROR)
    root = Path((RUN / "path").read_text().rstrip("\n"))
    current = json.loads(sql(BACKUP_BINDING, source=source))
    require(
        isinstance(current, dict) and current.get("source_id") == source, BACKUP_ERROR
    )
    require(receipt == backup_snapshot(MOUNT, root, current), BACKUP_ERROR)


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
            and doc.get("enabled") is True
            and doc.get("local_host_id")
            and doc.get("brain_id")
            and doc["admin_lock"]["locked"] is False,
            "Check GBrain writer status and the active administrative lock.",
        )
        binding = bindings[0]
        require(
            binding.get("worktree_id")
            and binding.get("local_path")
            and binding["owner_host_id"] == doc["local_host_id"]
            and binding["state"] == "active",
            "Writer belongs to a different host or is inactive.",
        )
        return doc, binding

    check_source_id(source)
    initial = mount.stat() if mount is not None and mount.is_dir() else None
    doc, binding = status()
    mounted = mount is not None and mount.is_dir()
    require(
        (initial is None and not mounted)
        or (
            initial is not None and mounted and os.path.samestat(initial, mount.stat())
        ),
        "Document root changed during writer verification.",
    )
    if not mounted:
        internal = Path(binding["local_path"])
        require(
            source == "default"
            and internal.is_dir()
            and internal.resolve() == internal
            and home() / "content" in internal.parents,
            "Missing internal default writer directory.",
        )
        if mount is None:
            # A legacy graph marker can only refer to the original built-in
            # writer. Never try restoring a reservation in this inspection.
            require(
                len(doc["bindings"]) == 1
                and not doc.get("mode_problem")
                and re.fullmatch(
                    r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", doc["brain_id"]
                )
                and internal == home() / "content" / doc["brain_id"] / "default",
                "Unrecognized internal writer.",
            )
    else:
        require(
            Path(binding["local_path"]) in {mount, mount.resolve()}
            and Path(binding["local_path"]).resolve() == mount.resolve(),
            "Writer root differs.",
        )
        stamp, _ = private_record(mount / ".gbrain-owner.json")
        require(
            stamp.get("root") in (str(mount), str(mount.resolve())),
            "Owner stamp belongs to another path.",
        )
        root = Path(stamp["root"])
        parent = reservation(root)
        saved = home() / "persistence/source-parent-reservation.json"
        require(not saved.parent.is_symlink(), "Unsafe persistence directory.")
        original = parent if os.path.lexists(parent) else saved
        record, raw = private_record(original)
        require(
            all(
                record.get(k) and record[k] == stamp.get(k)
                for k in ("version", "token", "brainId", "worktreeId", "root")
            )
            and record["version"] == 1
            and record["brainId"] == doc["brain_id"]
            and record.get("hostId") == doc["local_host_id"]
            and record["worktreeId"] == binding["worktree_id"],
            "Ownership records do not match the current database.",
        )

        # Native writer status does not report the active adoption. Check
        # the bound database before restoring or retaining a parent record.
        def committed_writer():
            try:
                return json.loads(sql(BACKUP_BINDING, source=source))
            except ValueError as exc:
                raise SetupError("Cannot verify the checkout binding.") from exc

        committed = committed_writer()
        require(
            isinstance(committed, dict)
            and committed.get("source_id") == source
            and committed.get("worktree_id") == binding["worktree_id"]
            and committed.get("owner_host_id") == doc["local_host_id"]
            and committed.get("brain_id") == doc["brain_id"]
            and committed.get("local_path") == binding["local_path"]
            and record.get("coordinationPath")
            and committed.get("coordination_path") == record["coordinationPath"]
            and binding.get("owner_epoch") is not None
            and committed.get("owner_epoch") == str(binding["owner_epoch"]),
            "Writer changed during ownership verification.",
        )
        check_adoption(stamp, record, committed)
        adoption = committed.get("adoption")
        if original == saved:
            if root == HISTORIC and parent.parent == Path("/"):
                # The old template's parent is /. Only the launcher may put
                # the verified bytes there, using an inherited private fd.
                with os.fdopen(3, "wb") as legacy:
                    legacy.write(raw)
                    legacy.flush()
                    os.fsync(legacy.fileno())
                raise SystemExit(75)
            atomic(parent, raw, replace=False)
            current, fresh_binding = status()
            require(
                fresh_binding == binding
                and current["brain_id"] == doc["brain_id"]
                and current["local_host_id"] == doc["local_host_id"]
                and committed_writer() == committed,
                "Writer changed during reservation verification.",
            )
            doc = current
        elif os.path.lexists(saved):
            require(
                private_record(saved)[1] == raw,
                "Saved reservation conflicts with the active one.",
            )
    states = [
        s["state"] for s in doc["onboarding"]["sources"] if s["source_id"] == source
    ]
    require(
        states == ["ready"],
        "Writer recovery required. Inspect gbrain sources writer status.",
    )
    if mounted and not os.path.lexists(saved):
        atomic(saved, raw, replace=False)
    if mounted:
        capture_backup_writer(mount, record, dict(binding, adoption=adoption), initial)
    return binding["local_path"]


def sources():
    rows = json.loads(cli("sources", "list", "--json"))["sources"]
    # Upstream list omits the older JSON string "true". Its writer treats
    # that spelling and the JSON boolean as read-only. Never widen either.
    protected = json.loads(
        sql(
            """SELECT COALESCE(json_agg(id), '[]'::json)
        FROM public.sources WHERE COALESCE(config->>'mirror_read_only','false')='true'"""
        )
    )
    require(
        isinstance(protected, list)
        and all(isinstance(item, str) for item in protected),
        "Invalid source mirror flags.",
    )
    for row in rows:
        if row["id"] in protected:
            row["mirror_read_only"] = True
    return rows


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


def standalone_git(mount):
    git = mount / ".git"
    head = git / "HEAD"
    return (
        git.is_dir()
        and not git.is_symlink()
        and head.is_file()
        and not head.is_symlink()
        and not os.path.lexists(git / "commondir")
        and not os.path.lexists(git / "objects/info/alternates")
    )


def git_tree(mount):
    """Match GBrain's tracked-content test before classifying a Git import."""
    if not os.path.lexists(mount / ".git"):
        return None
    reason = "Incomplete or linked Git checkout. Review the repository before setup."
    require(standalone_git(mount), reason)
    # A partial clone may otherwise fetch objects just to answer rev-parse.
    env = {
        "PATH": os.environ["PATH"],
        "GIT_CONFIG_GLOBAL": os.devnull,
        # Keep the launcher's system safe.directory entry for shared mounts.
        "GIT_ALLOW_PROTOCOL": "",
        "GIT_NO_LAZY_FETCH": "1",
        "GIT_CEILING_DIRECTORIES": str(mount.parent),
    }
    cmd = ("git", "--no-optional-locks", "-C", str(mount))
    try:
        tree = command(
            *cmd, "rev-parse", "--verify", "HEAD:./", env=env, timeout=10
        ).strip()
        empty = command(
            *cmd, "hash-object", "-t", "tree", "--stdin", env=env, stdin="", timeout=10
        ).strip()
    except SetupError as exc:
        raise SetupError(reason) from exc
    require(tree and empty and tree != empty, reason)
    return tree


def import_kind(mount):
    return "git" if git_tree(mount) else "plain"


def inventory(mount, *, content_only=False):
    """Bind approval to the mount and file bytes without parsing user documents.

    Registration writes GBrain ownership records and Git metadata. Keep a
    second digest of the original document tree and committed Git tree so
    interrupted registration cannot authorize a different first import.
    """
    tree = git_tree(mount)
    root = mount.lstat()
    require(stat.S_ISDIR(root.st_mode), "Missing original document mount.")
    identity = [
        str(mount.resolve()),
        root.st_dev,
        root.st_ino,
        root.st_mode,
        root.st_uid,
        root.st_gid,
        tree,
    ]
    exact = hashlib.sha256(json.dumps(identity).encode())
    documents = exact.copy()
    count = size = 0
    changed = (
        "Document tree changed or contains linked or special files. Review it first."
    )

    def onerror(error):
        raise error

    for directory, dirs, files, fd in os.fwalk(mount, onerror=onerror):
        native = (".git", ".gbrain-owner.json", ".gbrain-managed")
        if content_only and Path(directory) == mount:
            # The exact review covers the whole repository. Once registered,
            # compare only original files and the committed Git tree. Native
            # setup has the right to write its own bookkeeping at this point.
            dirs[:] = [name for name in dirs if name not in native]
            files = [name for name in files if name not in native]
        dirs.sort()
        for name in sorted(dirs + files):
            path = (Path(directory) / name).relative_to(mount)
            if len(path.parts) > 1 and (
                name in (".gbrain-owner.json", ".gbrain-managed")
                or path.parts[-2:] == (".git", "gbrain-managed.json")
            ):
                raise SetupError(
                    "Nested GBrain writer evidence. Check the original source boundaries."
                )
            require(
                not re.fullmatch(
                    r"\.gbrain-owner(?:-[a-f0-9]{64}\.json|\.json\.[a-f0-9-]{36}\.tmp)",
                    name,
                ),
                "Existing writer reservation or interrupted setup. Inspect the original source.",
            )
            info = os.stat(name, dir_fd=fd, follow_symlinks=False)
            require(info.st_dev == root.st_dev, changed)
            record = [str(path), info.st_mode, info.st_uid, info.st_gid, info.st_ino]
            if stat.S_ISREG(info.st_mode):
                require(info.st_nlink == 1, changed)
                file = os.open(
                    name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd
                )
                with os.fdopen(file, "rb") as handle:
                    require(os.path.samestat(info, os.fstat(file)), changed)
                    digest = hashlib.sha256()
                    for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                        digest.update(chunk)
                    require(os.fstat(file).st_ctime_ns == info.st_ctime_ns, changed)
                record.extend([info.st_size, info.st_mtime_ns, digest.hexdigest()])
                count += 1
                size += info.st_size
            else:
                require(stat.S_ISDIR(info.st_mode), changed)
            entry = json.dumps(record).encode() + b"\n"
            exact.update(entry)
            if path.parts[0] not in native:
                documents.update(entry)
    require(os.path.samestat(root, mount.lstat()), changed)
    return {
        "kind": "git" if tree else "plain",
        "files": count,
        "bytes": size,
        "sha256": exact.hexdigest(),
    }, documents.hexdigest()


def require_unowned(mount):
    if mount.is_dir():
        require(not mount.is_symlink(), "Use /source/brain for a new install.")
        require(
            not os.path.lexists(mount / ".gbrain-owner.json")
            and not os.path.lexists(reservation(mount))
            and not os.path.lexists(mount / ".gbrain-managed")
            and not (mount / ".git").is_symlink()
            and not os.path.lexists(mount / ".git/gbrain-managed.json")
            and not os.path.lexists(
                home() / "persistence/source-parent-reservation.json"
            ),
            "Existing writer evidence. Restore its matching configuration and database.",
        )


def fresh_plan(mount):
    args, flags = fresh_options(os.environ)
    mounted = mount.is_dir()
    empty = mounted and not any(mount.iterdir())
    require_unowned(mount)
    if empty:
        # Upstream publishes the packaged skills at init. An unborn Git
        # checkout cannot prove a HEAD baseline for that publication.
        args += ["--content-root", str(mount), "--no-git"]
    source = "default" if empty or not mounted else "brain"
    kind = import_kind(mount) if source == "brain" else "new"
    return {
        "version": 1,
        "phase": "starting",
        "initialized": False,
        "source": source,
        "mount": str(mount.resolve()) if mounted else "",
        "inode": mount.stat().st_ino if mounted else None,
        "device": mount.stat().st_dev if mounted else None,
        "options": fingerprint(args, flags),
        "import_kind": kind,
        "empty_root": empty,
        "plain_import_pending": kind == "plain",
    }


def fingerprint(args, flags):
    stable = [arg for arg in args if arg != "--skip-embed-check"]
    return hashlib.sha256(
        json.dumps([stable, flags], sort_keys=True).encode()
    ).hexdigest()


def verify_import(state, mount):
    require(
        state.get("mount") == (str(mount.resolve()) if mount.is_dir() else "")
        and not mount.is_symlink()
        and (
            (
                state.get("import_kind") == "new"
                and state["source"] == "default"
                and (
                    not mount.is_dir()
                    or not any(mount.iterdir())
                    or (
                        state.get("empty_root") is True
                        and not os.path.lexists(mount / ".git")
                        and (home() / "config.json").is_file()
                    )
                    or ("empty_root" not in state and standalone_git(mount))
                )
            )
            or (
                state.get("import_kind") in ("plain", "git")
                and mount.is_dir()
                and state.get("import_kind") == import_kind(mount)
            )
        ),
        "First import mount or Git checkout changed. Review it before recovery.",
    )
    if state.get("sync") == "pending" and "review_content" in state:
        require(
            state["review_content"] == inventory(mount, content_only=True)[1],
            "Reviewed documents changed. Stop and review before the first import.",
        )


def empty_database():
    require(
        sql("SELECT count(*) FROM pg_tables WHERE schemaname='public'") == "0",
        "Existing database without config.json. Restore its matching GBrain home.",
    )


def empty_marker(path):
    if not os.path.lexists(path):
        return False
    info = path.lstat()
    return stat.S_ISREG(info.st_mode) and info.st_size == 0 and info.st_nlink == 1


def unregistered(rows, mount):
    require_unowned(mount)
    require(
        [r["id"] for r in rows] == ["default"]
        and rows[0].get("page_count") == 0
        and source_at(rows, mount) is None
        and not pending_import(),
        "Partial source registration. Check writer recovery before retrying.",
    )


def wait_for_review(run):
    atomic(run / "awaiting-import", b"")
    save(home() / "aio-status.json", {"state": "awaiting_import", "source": "brain"})
    print(
        "Import paused. Stop other writers, back up and inspect the document share. "
        "Run gbrain-first-boot --review-import before accepting source ownership.",
        file=sys.stderr,
    )


def resume(state, journal, config, mount):
    args, flags = fresh_options(os.environ)
    source = state["source"]
    if state["mount"] and source == "default":
        args += ["--content-root", str(mount), "--no-git"]
    require(
        not state.get("initializing")
        and state.get("initialized") is os.path.lexists(config),
        "Native initialization was interrupted. Check the database, home and writer before recovery.",
    )
    verify_import(state, mount)
    require(
        source in ("default", "brain")
        and (source == "default") == (state["import_kind"] == "new")
        and state.get("plain_import_pending") is (state["import_kind"] == "plain")
        and state["options"] == fingerprint(args, flags)
        and state["inode"] == (mount.stat().st_ino if mount.is_dir() else None)
        and (not mount.is_dir() or state.get("device") == mount.stat().st_dev)
        and state.get("empty_root", False) is (source == "default" and mount.is_dir()),
        "Unfinished setup. Restore its original settings and mount before resuming.",
    )
    if not os.path.lexists(config):
        require_unowned(mount)
        require(
            state["phase"] == "starting"
            and (not state["mount"] or source == "brain" or not any(mount.iterdir())),
            "Interrupted initialization changed the mount. Inspect it before recovery.",
        )
        empty_database()
        if (
            source == "brain"
            and "--embedding-model" in args
            and "--skip-embed-check" not in args
        ):
            args.append("--skip-embed-check")
        state["initializing"] = True
        save(journal, state)
        cli(*args)
        state["initialized"] = True
        del state["initializing"]
        save(journal, state)
    cfg = read(config)
    require(
        cfg.get("engine") == "postgres"
        and cfg.get("schema_pack") == args[3]
        and sql("SELECT to_regclass('public.sources') IS NOT NULL") == "t",
        "Incomplete native configuration.",
    )
    routing = sql(
        """
        SELECT coalesce((
            SELECT CASE WHEN value=:'source' THEN 'selected' ELSE 'conflict' END
            FROM public.config WHERE key='sources.default'
        ), 'unset')
        """,
        source=source,
    )
    require(
        routing in ("unset", "selected"),
        "Default source changed during setup. Review the original configuration.",
    )
    embedding = None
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
        embedding = {"model": model, "dims": cfg["embedding_dimensions"]}
    else:
        require(cfg.get("embedding_disabled"), "Keyword-only setup failed.")
    rows = sources()
    require(
        all(row["id"] in ("default", source) for row in rows),
        "Unexpected sources during initialization. Check the existing database.",
    )
    current = source_at(rows, mount)
    if source == "brain" and state["phase"] in ("starting", "review"):
        unregistered(rows, mount)
        if state["phase"] != "review":
            state["phase"] = "review"
            save(journal, state)
        return None
    if source == "brain" and state["phase"] == "accepted":
        unregistered(rows, mount)
        receipt, content = inventory(mount)
        if state.get("review") != receipt or state.get("review_content") != content:
            # The same, still-unregistered share may have changed in between
            # consent and the restart. Discard approval and ask again.
            state["phase"] = "review"
            state.pop("review", None)
            state.pop("review_content", None)
            save(journal, state)
            print("Inventory changed. Approval expired.", file=sys.stderr)
            return None
        # Never replay a registration that was interrupted before a receipt.
        state["phase"] = "registering"
        save(journal, state)
        cli("sources", "add", source, "--path", str(mount), "--no-federated")
        current = source_at(sources(), mount)
    require(
        current == source,
        "Native source registration incomplete. Check the writer and mount.",
    )
    writer_path = verify_writer(source, mount)
    if source == "brain":
        require(
            state.get("review_content") == inventory(mount, content_only=True)[1],
            "Document tree changed during registration. Inspect the original source.",
        )
    state["phase"] = "settings"
    save(journal, state)
    if state.get("configured") is None:
        adjusted = first_install_file(cfg, os.environ)
        if adjusted != cfg:
            save(config, adjusted)
        if routing != "selected":
            cli("sources", "default", source)
        state["configured"] = []
        save(journal, state)
    for key, value in flags.items():
        if key not in state["configured"]:
            cli("config", "set", key, value)
            state["configured"].append(key)
            save(journal, state)
    markers = ["need-first-doctor"]
    if mount.is_dir():
        # A fresh directory contains only the native skill pack. A provider
        # readiness/coverage check still applies, but there is no user import.
        markers.append("need-first-sync")
        if not state.get("empty_root"):
            markers.append("need-graph-backfill")
    else:
        # Native init owns this internal content directory. It is not an
        # import source and sync would refuse it as sync_not_applicable.
        require(not pending_import(), "Unexpected pending external import.")
        save(
            home() / "aio-status.json",
            {"state": "internal_configuration", "source": source},
        )
    for name in markers:
        marker = home() / name
        if os.path.lexists(marker):
            require(
                empty_marker(marker),
                "Unexpected first-boot marker. Verify the original setup.",
            )
        else:
            atomic(marker, b"", replace=False)
    save(
        journal,
        {
            "version": 1,
            "phase": "configured",
            "source": source,
            "mount": state["mount"],
            "plain_import_pending": False,
            "import_kind": state["import_kind"],
            "empty_root": state.get("empty_root", False),
            **(
                {"review_content": state["review_content"]} if source == "brain" else {}
            ),
            "embedding": embedding,
            "sync": (
                "not_required"
                if state.get("empty_root")
                else "pending" if state["mount"] else "complete"
            ),
        },
    )
    return source, writer_path


def pending_import():
    return any(
        os.path.lexists(home() / name)
        for name in ("need-first-sync", "need-graph-backfill")
    )


def legacy_graph_files(mount, *, owned=False, completed=False):
    """Fingerprint the old graph hold without opening a document or changing a marker."""
    reason = "Unverified legacy graph state."
    target = mount.resolve(strict=True)
    require(
        (
            (mount == MOUNT and target == MOUNT and not mount.is_symlink())
            or (
                mount == MOUNT
                and mount.is_symlink()
                and mount.readlink() == HISTORIC
                and target == HISTORIC
                and not os.path.lexists(reservation(mount))
            )
        )
        and target.is_dir()
        and os.access(target, os.X_OK)
        and not (home() / "persistence").is_symlink()
        and not any(
            os.path.lexists(home() / name)
            for name in (
                "aio-setup.json",
                "aio-migration.json",
                "need-first-sync",
                "need-first-doctor",
                "graph-backfill.done",
            )
        ),
        reason,
    )
    modes = (0o600, 0o640, 0o644)
    if completed:
        # Older Unraid installs can have writable receipts inside a private
        # home. Never trust those modes elsewhere or as proof of a sync.
        directory = home().lstat()
        require(
            target == MOUNT
            and standalone_git(target)
            and stat.S_ISDIR(directory.st_mode)
            and directory.st_uid == os.geteuid()
            and stat.S_IMODE(directory.st_mode) == 0o700
            and not os.path.lexists(home() / UNVERIFIED),
            reason,
        )
        modes += (0o666,)
    elif owned:
        require(target == HISTORIC and standalone_git(target), reason)
    else:
        require_unowned(target)
    git = target / ".git"
    require(
        not os.path.lexists(git) or (git.is_dir() and os.access(git, os.X_OK)),
        reason,
    )
    result = []
    for name in (
        "need-graph-backfill",
        "first-doctor.done",
        "first-sync.enqueued",
        "first-sync.job",
    ):
        path = home() / name
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.geteuid()
            and info.st_gid == os.getegid()
            and stat.S_IMODE(info.st_mode) in modes
            and info.st_size == (2 if name == "first-sync.job" else 0),
            reason,
        )
        if name == "first-sync.job":
            # All three shipped wrappers kept only the final line of the
            # native JSON receipt. This is not a job ID or a success flag.
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as handle:
                require(
                    os.path.samestat(info, os.fstat(fd)) and handle.read(3) == b"}\n",
                    reason,
                )
        result.append((name, info.st_dev, info.st_ino, info.st_ctime_ns))
    info = target.stat()
    return target, info.st_dev, info.st_ino, result


# Require existing scoped credentials and check outstanding work on every path.
# Only a fact job tied to a committed write on this incarnation can stay queued.
SCOPED_CLIENT = """
    SELECT EXISTS (SELECT FROM public.oauth_clients
      WHERE source_id=:'target' AND source_grant IS NULL
        AND federated_read=ARRAY[:'target']::text[]
        AND deleted_at IS NULL AND nullif(client_secret_hash, '') IS NOT NULL
        AND 'client_credentials'=ANY(grant_types)
        AND 'read'=ANY(string_to_array(scope, ' '))
        AND (coalesce(client_secret_expires_at,0)=0
             OR client_secret_expires_at>extract(epoch FROM now())))
"""
WRONG_SOURCE = """
    AND EXISTS (SELECT FROM public.minion_jobs
      WHERE name='sync' AND status='dead' AND data->>'sourceId'='brain'
        AND idempotency_key='first-boot-sync:brain')
"""
QUIET_JOBS = """
    AND NOT EXISTS (SELECT FROM public.minion_jobs j
      WHERE j.status NOT IN ('completed','failed','cancelled','dead')
        AND (j.name='facts-absorb' AND j.status IN ('delayed','waiting')
          AND j.queue='default' AND j.data->>'sourceId'=:'target'
          AND j.data->>'source'='mcp:put_page'
          AND EXISTS (
            SELECT FROM public.persistence_requests r
            JOIN public.sources s ON s.id=r.source_id AND s.incarnation=r.source_incarnation
            WHERE r.id=(j.data->>'persistence_request_id')::uuid
              AND r.source_id=:'target' AND r.state='committed'
              AND j.data->>'slug'=r.slug
              AND j.idempotency_key='facts-absorb:write:' || r.id::text
              AND r.recovery IS NULL)) IS NOT TRUE)
"""
LEGACY_CLIENT = SCOPED_CLIENT + WRONG_SOURCE + QUIET_JOBS
LEGACY_PRIVATE = """
            AND EXISTS (SELECT FROM public.sources
              WHERE id=:'target' AND config->'federated'='false'::jsonb)
            AND EXISTS (SELECT FROM public.pages
              WHERE source_id=:'target' AND deleted_at IS NULL)
            AND NOT EXISTS (SELECT FROM public.sources
              WHERE id NOT IN ('default','conversations',:'target'))
            AND (SELECT count(*) FROM public.minion_jobs WHERE name='sync')=1
            AND NOT EXISTS (SELECT FROM public.config
              WHERE key='sources.default' AND value NOT IN ('','default',:'target'))
            """
LEGACY_INTERNAL = """
                AND NOT EXISTS (SELECT FROM public.config
                  WHERE key='sources.default' AND value NOT IN ('','default'))
            """


# A completed first sync is distinct from the failed wrong-source case.
# Bind every local source to its current incarnation and the same owner.
COMPLETED_IMPORT = """
    AND (SELECT count(*)=1 AND bool_and(name='sync' AND status='completed'
         AND data->>'sourceId'=:'target') IS TRUE FROM public.minion_jobs
         WHERE idempotency_key='first-boot-sync:' || :'target')
    AND EXISTS (SELECT FROM public.pages WHERE source_id=:'target'
        AND deleted_at IS NULL AND nullif(source_path,'') IS NOT NULL)
    AND EXISTS (SELECT FROM public.sources WHERE id=:'target'
        AND last_commit ~ '^[0-9a-f]{40}$' AND local_path=:'mount')
    AND NOT EXISTS (SELECT FROM public.sources s
        WHERE s.archived IS NOT FALSE OR s.config->>'mirror_read_only'='true'
        OR (s.local_path IS NOT NULL AND NOT EXISTS (
            SELECT FROM public.persistence_source_bindings b
            JOIN public.persistence_worktrees w ON w.id=b.worktree_id
            JOIN public.persistence_host_bindings h
              ON h.worktree_id=w.id AND h.host_id=w.owner_host_id
            WHERE b.source_id=s.id AND b.source_incarnation=s.incarnation
              AND w.state='active' AND w.owner_host_id=:'owner'
              AND h.local_path=s.local_path)))
    AND NOT EXISTS (SELECT FROM public.config c WHERE c.key='sources.default'
        AND c.value<>'' AND NOT EXISTS (
            SELECT FROM public.sources s WHERE s.id=c.value AND NOT s.archived))
"""


# The single-source exception above deliberately stays target-only. For a
# completed import, every waiting fact job must instead prove its own local
# source, incarnation, worktree and committed native MCP request.
COMPLETED_JOBS = """
    AND NOT EXISTS (SELECT FROM public.minion_jobs j
      WHERE j.status NOT IN ('completed','failed','cancelled','dead')
        AND (j.name='facts-absorb' AND j.status IN ('delayed','waiting')
          AND j.queue='default' AND j.data->>'source'='mcp:put_page'
          AND EXISTS (
            SELECT FROM public.persistence_requests r
            JOIN public.sources s ON s.id=r.source_id AND s.incarnation=r.source_incarnation
            JOIN public.persistence_source_bindings b ON b.source_id=s.id
              AND b.source_incarnation=s.incarnation AND b.worktree_id=r.worktree_id
            WHERE r.id=(j.data->>'persistence_request_id')::uuid
              AND s.local_path IS NOT NULL AND j.data->>'sourceId'=r.source_id
              AND r.operation='put_page' AND r.state='committed' AND r.recovery IS NULL
              AND j.data->>'slug'=r.slug
              AND j.idempotency_key='facts-absorb:write:' || r.id::text)) IS NOT TRUE)
"""


def secondary_roots(rows, primary):
    """Identify sibling checkouts without granting or repairing their writers."""
    result = {}
    for row in rows:
        if row["local_path"] is None:
            continue
        source = row["id"]
        check_source_id(source)
        root = Path(row["local_path"])
        require(
            root.is_absolute()
            and root.resolve(strict=True) == root
            and root.is_dir()
            and home() in root.parent.parents
            and root.name == source
            and not any(root in p.parents or p in root.parents for p in result),
            BACKUP_ERROR,
        )
        stamp, raw = private_record(root / ".gbrain-owner.json")
        parent, live = private_record(reservation(root))
        binding = json.loads(sql(BACKUP_BINDING, source=source))
        check_adoption(stamp, parent, binding)
        require(
            stamp["version"] == parent["version"] == 1
            and stamp["root"] == parent["root"] == binding["local_path"] == str(root)
            and stamp["token"]
            and stamp["token"] == parent["token"]
            and stamp["worktreeId"] == parent["worktreeId"] == binding["worktree_id"]
            and stamp["brainId"] == parent["brainId"] == primary["brain_id"]
            and binding["brain_id"] == primary["brain_id"]
            and binding["source_id"] == source
            and parent["hostId"] == binding["owner_host_id"] == primary["owner_host_id"]
            and parent["coordinationPath"] == binding["coordination_path"],
            BACKUP_ERROR,
        )
        info = root.stat()
        result[root] = (binding, raw, live, info.st_dev, info.st_ino)
    return result


def completed_graph_access(rows, mount, source, writer_path):
    """Restore native client routes only. No import, worker or backup receipt."""
    from gbrain_schema import require_quiet

    try:
        others = [r for r in rows if r["id"] != source]
        if (
            source != "brain"
            or mount != MOUNT
            or writer_path != str(mount)
            or not others
            or len({r["id"] for r in rows}) != len(rows)
            or any(
                r["archived"] is not False
                or r["mirror_read_only"] is not False
                or (r["id"] == source and r["local_path"] != writer_path)
                for r in rows
            )
        ):
            return False
        original = legacy_graph_files(mount, completed=True)
        receipt, _ = private_record(RUN / BACKUP_PROOF)
        require_quiet()
        current = json.loads(sql(BACKUP_BINDING, source=source))
        siblings = secondary_roots(others, current)
        if (
            current["source_id"] != source
            or receipt != backup_snapshot(mount, mount, current)
            or sql(
                SCOPED_CLIENT + COMPLETED_IMPORT + COMPLETED_JOBS,
                target=source,
                mount=writer_path,
                owner=current["owner_host_id"],
            )
            != "t"
        ):
            return False
        require_quiet()
        return (
            rows == sources()
            and siblings == secondary_roots(others, current)
            and current == json.loads(sql(BACKUP_BINDING, source=source))
            and receipt == backup_snapshot(mount, mount, current)
            and original == legacy_graph_files(mount, completed=True)
        )
    except (OSError, SetupError, ValueError, KeyError, TypeError, AttributeError):
        return False


def legacy_scoped_access(rows, mount, source, writer_path, *, arm=False):
    """Allow existing clients only on the original private historical checkout."""
    from gbrain_schema import UnfinishedWork, require_quiet

    try:
        if (
            source != "my-brain"
            or writer_path != str(HISTORIC)
            or sorted(r["id"] for r in rows)
            not in (["default", source], ["conversations", "default", source])
            or not internal_only([r for r in rows if r["id"] == "default"])
            or any(
                r["archived"] is not False
                or r["mirror_read_only"] is not False
                or (r["id"] == "conversations" and r["local_path"] is not None)
                or (r["id"] == source and r["local_path"] != writer_path)
                for r in rows
            )
        ):
            return False
        original = legacy_graph_files(mount, owned=True)
        receipt, _ = private_record(RUN / BACKUP_PROOF)
        require_quiet()
        if os.path.lexists(home() / UNVERIFIED):
            # A second boot cannot erase evidence of an unsuccessful check.
            prior, _ = private_record(home() / UNVERIFIED)
            verify_effects(prior)
        evidence = sql(
            LEGACY_CLIENT + LEGACY_PRIVATE,
            target=source,
        )
        current = json.loads(sql(BACKUP_BINDING, source=source))
        return (
            evidence == "t"
            and current["source_id"] == source
            and receipt == backup_snapshot(mount, HISTORIC, current)
            and original == legacy_graph_files(mount, owned=True)
        )
    except UnfinishedWork:
        if arm:
            try:
                arm_retry(mount, original, receipt)
                print(
                    "Checking pending historical writer effects before client access.",
                    file=sys.stderr,
                )
                return False
            except (
                OSError,
                SetupError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
            ):
                pass
        print(
            "Unfinished native work blocked client access at startup. "
            "Keep writers paused. Follow Historical import hold in the upgrade guide "
            "on an isolated copy before attempting recovery.",
            file=sys.stderr,
        )
        return False
    except (OSError, SetupError, ValueError, KeyError, TypeError, AttributeError):
        return False


# One service invocation only. Never persist a retry across first boot or use
# a retry receipt as permission. Re-run the ordinary access checks at the end.
RETRY = "legacy-retry.json"
UNVERIFIED = "aio-unverified-write.json"
HELD = {"state": "legacy_import_pending", "source": "my-brain"}
CHANGED = "Historical access evidence changed. Keep clients paused."
GRANTS = """
SELECT encode(sha256(convert_to(jsonb_agg(to_jsonb(c) ORDER BY c.client_id)::text,
                                'UTF8')), 'hex')
FROM public.oauth_clients c
"""


def retry_endpoint():
    from gbrain_index import ollama_endpoint, text_only
    from gbrain_settings import automatic_embedding, ollama_url

    config = read(home() / "config.json")
    model = config.get("embedding_model")
    url = ollama_endpoint(config)
    require(
        isinstance(model, str)
        and isinstance(url, str)
        and not config.get("embedding_disabled")
        and text_only(config)
        and not config.get("embedding_columns")
        and config.get("search_embedding_column", "embedding") == "embedding"
        and sql(
            """SELECT NOT EXISTS (SELECT FROM public.config
            WHERE (key IN ('embedding_multimodal','embedding_image_ocr')
                   AND value IS DISTINCT FROM 'false')
               OR key='embedding_columns'
               OR (key='search_embedding_column' AND value IS DISTINCT FROM 'embedding'))"""
        )
        == "t"
        and automatic_embedding(model, url, os.environ)
        and not any(
            os.environ.get(k)
            for k in (
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "ALL_PROXY",
                "http_proxy",
                "https_proxy",
                "all_proxy",
            )
        ),
        "Pending historical embeddings require a verified local Ollama route. Keep clients paused.",
    )
    return ollama_url(url)


def retry_identity(mount, original, receipt):
    from gbrain_schema import current_schema, runtime_matches

    require(runtime_matches(current_schema()), CHANGED)
    config = home() / "config.json"
    require(
        read(config).get("database_url") == os.environ["GBRAIN_DATABASE_URL"], CHANGED
    )
    current = json.loads(sql(BACKUP_BINDING, source="my-brain"))
    require(
        current["source_id"] == "my-brain"
        and receipt == backup_snapshot(mount, HISTORIC, current)
        and sql(LEGACY_CLIENT + LEGACY_PRIVATE, target="my-brain") == "t",
        CHANGED,
    )
    grants = sql(GRANTS)
    require(re.fullmatch("[0-9a-f]{64}", grants), CHANGED)
    fingerprint = json.dumps(
        [original, receipt, grants, read(config)], default=str, sort_keys=True
    )
    return hashlib.sha256(fingerprint.encode()).hexdigest()


def effect_ids(keys):
    require(isinstance(keys, list) and 0 < len(keys) <= 64, CHANGED)
    ids = []
    for key in keys:
        require(
            isinstance(key, list)
            and len(key) in (3, 5)
            and type(key[0]) is int
            and key[0] > 0
            and isinstance(key[1], str)
            and (
                (len(key) == 3 and key[2] in ("git", "links"))
                or (
                    len(key) == 5
                    and key[2] in ("embedding", "facts-backstop")
                    and isinstance(key[3], str)
                    and re.fullmatch(
                        r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", key[3]
                    )
                    and type(key[4]) is int
                    and key[4] > 0
                )
            ),
            CHANGED,
        )
        ids.append(key[0])
    require(ids == sorted(set(ids)), CHANGED)
    return ids


def route_digest(keys):
    if any(key[2] == "embedding" for key in keys):
        return hashlib.sha256(retry_endpoint().encode()).hexdigest()
    return None


def arm_retry(mount, original, receipt):
    from gbrain_schema import PENDING_EFFECTS

    # Only verified post-commit work on this private incarnation.
    # Any recovery, projection, different source or nonterminal write vetoes it.
    identity = retry_identity(mount, original, receipt)
    raw = sql(PENDING_EFFECTS)
    if not raw:
        print(
            "Historical recovery refused: ineligible work or changed source.",
            file=sys.stderr,
        )
        raise SetupError(CHANGED)
    keys = json.loads(raw)
    effect_ids(keys)
    ticket = {
        "version": 2,
        "identity": identity,
        "keys": keys,
        "route": route_digest(keys),
    }
    # Keep only a veto across boots. A new supervisor ticket always requires
    # fresh admission. Never discard previous unfinished proof on a retry.
    path = home() / UNVERIFIED
    if os.path.lexists(path):
        prior, _ = private_record(path)
        require(all(key in prior["keys"] for key in keys), CHANGED)
        require(
            prior["identity"] == identity
            and prior["route"] == route_digest(prior["keys"]),
            CHANGED,
        )
    elif any(len(key) == 5 for key in keys):
        atomic(path, json.dumps(ticket).encode(), replace=False)
    save(RUN / RETRY, ticket)


def verify_effects(ticket):
    from gbrain_schema import COMMITTED_EFFECTS

    ids = effect_ids(ticket["keys"])
    original = legacy_graph_files(MOUNT, owned=True)
    receipt, _ = private_record(RUN / BACKUP_PROOF)
    require(
        ticket["version"] == 2
        and ticket["identity"] == retry_identity(MOUNT, original, receipt)
        and ticket["route"] == route_digest(ticket["keys"]),
        CHANGED,
    )
    # New permissions, vanished rows or failed effects may never unlock MCP.
    require(
        json.loads(sql(COMMITTED_EFFECTS, ids=json.dumps(ids))) == ticket["keys"],
        "Historical recovery could not verify the original effects, vectors or facts handoff.",
    )


def confirm_retry(ticket):
    require(
        read(home() / "aio-status.json") == HELD
        and empty_marker(RUN / "awaiting-import")
        and all(
            not os.path.lexists(RUN / name)
            for name in ("ready", "verified", "source", "path", "scheduled")
        ),
        CHANGED,
    )
    verify_effects(ticket)


def retry_legacy():
    import time

    from gbrain_schema import UnfinishedWork, require_quiet

    with (RUN / "setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ticket, _ = private_record(RUN / RETRY)
        (RUN / RETRY).unlink()
        # A separate process timeout also bounds slow or wedged native calls.
        clean = 0
        # A new container cannot reclaim another PID namespace's two-minute
        # native effect lease early. Never shorten or change that lease.
        wait = 150 if any(len(k) == 5 for k in ticket["keys"]) else 20
        for _ in range(wait):
            time.sleep(1)
            try:
                require_quiet()
            except UnfinishedWork:
                clean = 0
                continue
            clean += 1
            if clean == 2:
                break
        require(clean == 2, CHANGED)
        confirm_retry(ticket)
        rows = sources()
        require(
            source_at(rows, MOUNT) == "my-brain"
            and legacy_scoped_access(rows, MOUNT, "my-brain", str(HISTORIC)),
            CHANGED,
        )
        confirm_retry(ticket)
        require_quiet()
        (home() / UNVERIFIED).unlink(missing_ok=True)
        save(home() / "aio-status.json", dict(HELD, scoped_access=True))
        (RUN / "awaiting-import").unlink()


def legacy_graph_only(rows, mount):
    """Keep existing clients on an internal brain after a failed historical sync.

    Shipped wrappers submitted first-boot-sync:brain even if no such source
    existed. A leftover graph marker or a first-sync.job file cannot prove
    this happened. Require independent database and active writer evidence.
    """
    try:
        original = legacy_graph_files(mount)
        if sorted(r["id"] for r in rows) not in (
            ["default"],
            ["conversations", "default"],
        ) or any(
            r["archived"] is not False
            or r["mirror_read_only"] is not False
            or (r["id"] == "conversations" and r["local_path"] is not None)
            for r in rows
        ):
            return False
        internal = next(r["local_path"] for r in rows if r["id"] == "default")
        evidence = sql(
            LEGACY_CLIENT + LEGACY_INTERNAL,
            target="default",
        )
        return (
            evidence == "t"
            and bool(internal)
            and verify_writer("default", None) == internal
            and original == legacy_graph_files(mount)
        )
    except (OSError, SetupError, ValueError, KeyError, TypeError, AttributeError):
        return False


def boot(mount, run):
    require(not os.path.lexists(mount) or mount.is_dir(), "Unusable source mount.")
    config = home() / "config.json"
    journal = home() / "aio-setup.json"
    state = read(journal) if os.path.lexists(journal) else None
    if state is not None:
        require(
            state.get("version") == 1
            and state.get("phase")
            in (
                "starting",
                "review",
                "accepted",
                "registering",
                "settings",
                "configured",
            )
            and isinstance(state.get("plain_import_pending"), bool),
            "Unknown setup journal.",
        )
        require(
            not state.get("mount") or mount.is_dir(), "Missing original source mount."
        )
    if state is None and not os.path.lexists(config):
        empty_database()
        require(not pending_import(), "Existing import markers without configuration.")
        state = fresh_plan(mount)
        save(journal, state)
    # A pending older wrapper does not prove whether sync ran or whether
    # the content was accepted. Preserve receipts and hold API access too.
    legacy_pending = pending_import() and (
        state is None
        or (
            state.get("phase") == "configured"
            and state.get("plain_import_pending") is False
            and not {"sync", "import_kind", "embedding"}.intersection(state)
        )
    )
    if legacy_pending:
        atomic(run / "awaiting-import", b"")
    if state and state["phase"] == "configured" and state["plain_import_pending"]:
        # Keep the API blocked even when writer verification itself needs recovery.
        atomic(run / "awaiting-import", b"")
        # A previously registered plain-folder review can still be completed
        # after an upgrade. Do not infer approval from an older marker.
        state.setdefault("import_kind", "plain")
    if state and state["phase"] != "configured":
        resumed = resume(state, journal, config, mount)
        if resumed is None:
            wait_for_review(run)
            return
        source, writer_path = resumed
        state = read(journal)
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
            status = {"state": "unregistered_mount"}
            if legacy_pending:
                if legacy_graph_only(rows, mount):
                    status["graph_pending"] = True
                else:
                    status["state"] = "legacy_import_pending"
            save(home() / "aio-status.json", status)
            if status.get("graph_pending"):
                # Lift only the transient HTTP hold. Every background service,
                # first index and backup rotation still lacks a ready receipt.
                (run / "awaiting-import").unlink()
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
        if (
            state
            and not legacy_pending
            and (state["plain_import_pending"] or pending_import())
        ):
            require(
                state.get("source") == source,
                "Source identity changed before first import.",
            )
            verify_import(state, mount)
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
    if legacy_pending:
        status = {"state": "legacy_import_pending", "source": source}
        if state is None and completed_graph_access(rows, mount, source, writer_path):
            status.update(
                state="existing_configuration", graph_pending=True, scoped_access=True
            )
        elif state is None and legacy_scoped_access(
            rows, mount, source, writer_path, arm=True
        ):
            status["scoped_access"] = True
        save(home() / "aio-status.json", status)
        if status.get("scoped_access"):
            if not status.get("graph_pending"):
                (home() / UNVERIFIED).unlink(missing_ok=True)
            # Keep every durable import marker. No first index, scheduler or rotation.
            (run / "awaiting-import").unlink()
        if status.get("graph_pending"):
            print("Existing import verified. Graph backfill and automation paused.")
            return
        print(
            "Legacy import paused. Review pending sync and graph work before restarting.",
            file=sys.stderr,
        )
        return
    if mount.is_dir():
        require(
            Path(writer_path) in {mount, mount.resolve()},
            "Unrecognized registered path.",
        )
        if state and state.get("plain_import_pending"):
            wait_for_review(run)
            return
        atomic(run / "source", (source + "\n").encode())
        atomic(run / "path", (writer_path + "\n").encode())
    background = os.environ.get("AIO_BACKGROUND_TASKS", "").lower()
    if background in TRUE and mount.is_dir():
        atomic(run / "scheduled", b"")
    atomic(run / "ready", (source + "\n").encode())
    print(f"GBrain setup complete for {source}. Check aio-status.json for indexing.")


def review_import(mount, run, *, accept=None, legacy=False):
    journal = home() / "aio-setup.json"
    state = read(journal)
    registered = (
        state.get("phase") == "configured" and state.get("plain_import_pending") is True
    )
    require(
        state.get("version") == 1
        and (registered or state.get("phase") == "review")
        and state.get("source") == "brain"
        and mount.is_dir()
        and not mount.is_symlink()
        and state.get("mount") == str(mount.resolve())
        and empty_marker(run / "awaiting-import")
        and not os.path.lexists(run / "ready")
        and read(home() / "aio-status.json")
        == {"state": "awaiting_import", "source": "brain"},
        "No matching folder is waiting for first import review.",
    )
    if registered:
        state.setdefault("import_kind", "plain")
        require(
            state["import_kind"] == "plain"
            and state.get("sync", "pending") == "pending"
            and empty_marker(home() / "need-first-sync")
            and source_at(sources(), mount) == "brain"
            and Path(verify_writer("brain", mount)) == mount,
            "Check the original source and writer before accepting import.",
        )
    else:
        require(
            not legacy
            and state.get("inode") == mount.stat().st_ino
            and state.get("device") == mount.stat().st_dev
            and state.get("import_kind") in ("plain", "git"),
            "Check the original mount and use --review-import before acceptance.",
        )
        unregistered(sources(), mount)
    verify_import(state, mount)
    receipt, content = inventory(mount)
    if accept is None and not legacy:
        save(journal, {**state, "review": receipt})
        print(json.dumps(receipt))
        return
    require(
        state.get("review") == receipt and (legacy or accept == receipt["sha256"]),
        "Missing or changed inventory. Inspect the share and run --review-import again.",
    )
    state["review_content"] = content
    if registered:
        config = read(home() / "config.json")
        state.setdefault(
            "embedding",
            (
                None
                if config.get("embedding_disabled")
                else {
                    "model": config["embedding_model"],
                    "dims": config["embedding_dimensions"],
                }
            ),
        )
        state.update(plain_import_pending=False, sync="pending")
    else:
        state["phase"] = "accepted"
    save(journal, state)
    print("Accepted first import. Restart this container and check aio-status.json.")


def main(*, review=False, accept=None, approve=False):
    home().mkdir(mode=0o700, exist_ok=True)
    with (RUN / "setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if review or accept is not None or approve:
            review_import(MOUNT, RUN, accept=accept, legacy=approve)
            return
        for name in (
            "ready",
            "source",
            "path",
            "scheduled",
            "verified",
            BACKUP_PROOF,
            RETRY,
            "awaiting-import",
        ):
            (RUN / name).unlink(missing_ok=True)
        boot(MOUNT, RUN)


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        if args == ["--retry-legacy"]:
            retry_legacy()
            sys.exit(0)
        if args == ["--check-backup-writer"]:
            check_backup_writer()
            sys.exit(0)
        digest = args[1] if len(args) == 2 and args[0] == "--accept-import" else None
        require(
            args in ([], ["--review-import"], ["--accept-plain-import"])
            or (digest and re.fullmatch("[0-9a-f]{64}", digest)),
            "Use --review-import, then --accept-import with the reviewed SHA-256 digest.",
        )
        main(
            review=args == ["--review-import"],
            accept=digest,
            approve=args == ["--accept-plain-import"],
        )
    except SetupError as exc:
        print(f"GBrain setup stopped. {exc}", file=sys.stderr)
        sys.exit(1)
    except (OSError, KeyError, ValueError, TypeError) as exc:
        print(
            f"GBrain setup stopped. Invalid or inaccessible state ({type(exc).__name__}).",
            file=sys.stderr,
        )
        sys.exit(1)
