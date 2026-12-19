"""Validate related volumes as a set before touching application state."""

import ipaddress
import json
import os
import re
import ssl
import subprocess  # nosec B404 - fixed local CLI arguments
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit


class StorageError(Exception):
    pass


def require(ok, reason):
    if not ok:
        raise StorageError(reason)


def directory(path):
    require(
        not path.is_symlink() and (not path.exists() or path.is_dir()),
        "Invalid or linked storage directory. Verify the original mappings.",
    )
    return path.is_dir()


def regular(path):
    if not os.path.lexists(path):
        return False
    require(
        not path.is_symlink()
        and path.is_file()
        and path.stat().st_nlink == 1
        and path.stat().st_size > 0,
        "Empty, linked or invalid state file. Check your backup.",
    )
    return True


def nonempty(path, allow=()):
    if not directory(path):
        return False
    return any(p.name not in allow for p in path.iterdir())


def home_state(home, skeleton=Path("/etc/skel")):
    # Docker copies the Debian account skeleton into unused anonymous volumes.
    # Only ignore regular files which still match the packaged originals.
    if not directory(home):
        return False
    for item in home.iterdir():
        if item.name == ".bun" and directory(item):
            # The runtime may have populated its normal compilation cache
            # in the unused legacy volume. Never copy or remove that tree.
            install = item / "install"
            if not nonempty(item, ("install",)) and not nonempty(install, ("cache",)):
                directory(install / "cache")
                continue
        if item.name not in (".bashrc", ".bash_logout", ".profile"):
            return True
        source = skeleton / item.name
        if (
            not regular(item)
            or not source.is_file()
            or item.stat().st_size != source.stat().st_size
            or item.read_bytes() != source.read_bytes()
        ):
            return True
    return False


def incomplete(root):
    if not directory(root):
        return False
    return any(
        any(folder.glob(name + ".adopting.*"))
        for folder, name in (
            (root, "caddy"),
            (root, "gbrain-home"),
            (root / "data", "postgres"),
        )
    )


def present(pg, home, tls):
    return (
        nonempty(pg)
        or home_state(home)
        or nonempty(tls, ("certs",))
        or nonempty(tls / "certs")
    )


def layout(root, split, explicit):
    """Never select a partial set of volumes or copy part of a live cluster."""
    directory(root)
    directory(root / "data")
    require(not incomplete(root), "Interrupted appdata copy. Verify both locations.")
    single = (root / "data/postgres", root / "gbrain-home", root / "caddy")
    has_single = present(*single)
    has_split = present(*split)
    if not has_single:
        require(
            not nonempty(root, ("data", "gbrain-home", "caddy"))
            and not nonempty(root / "data", ("postgres",)),
            "Unexpected files in an unused appdata root. Check the original mounts.",
        )
    require(
        not ((explicit or has_single) and has_split),
        "Conflicting split and consolidated storage. Preserve the original layout.",
    )
    if not explicit and not has_single:
        require(
            not any(p.exists() for p in single),
            "Incomplete consolidated appdata. Check the saved mappings.",
        )
        return split
    return single


def check_storage(pg, home, tls):
    for folder in (
        pg,
        pg / "global",
        pg / "conf.d",
        home,
        home / ".gbrain",
        tls,
        tls / "certs",
    ):
        directory(folder)
    existing = regular(pg / "PG_VERSION")
    config = home / ".gbrain/config.json"
    journal = home / ".gbrain/aio-setup.json"
    if existing:
        require(
            directory(pg / "pg_tblspc")
            and not nonempty(pg / "pg_tblspc")
            and directory(pg / "pg_wal")
            and nonempty(pg / "pg_wal")
            and not (pg / "pg_wal").is_mount()
            and directory(pg / "base"),
            "Missing PostgreSQL files, external tablespaces or redirected WAL. Restore the complete original cluster.",
        )
        for key in ("postgresql.auto.conf", "pg_ident.conf"):
            if os.path.lexists(pg / key):
                regular(pg / key)
        for key in ("global/pg_control", "postgresql.conf", "pg_hba.conf"):
            require(
                regular(pg / key),
                "Incomplete PostgreSQL 17 cluster. Restore the original.",
            )
        require(
            (pg / "PG_VERSION").read_text().strip() == "17",
            "PostgreSQL major version mismatch.",
        )
        require(
            regular(home / "runtime.env"),
            "Missing runtime settings. Restore the original home.",
        )
        if not regular(config):
            require(
                regular(journal)
                and json.loads(journal.read_bytes()).get("phase") == "starting",
                "Missing configuration. Restore the home matching your database.",
            )
    else:
        require(
            not nonempty(pg) and not home_state(home) and not present(pg, home, tls),
            "Existing or incomplete appdata without PostgreSQL. Refusing initialization.",
        )
    for name in ("cert.pem", "key.pem", "ca.pem"):
        require(
            regular(tls / "certs" / name) == existing,
            "Incomplete TLS identity. Restore the matching certificate, CA and key.",
        )
    regular(home / ".aio-postgres")
    return existing


def dns_name(value):
    dns = value.lower().removesuffix(".")
    require(
        len(dns) <= 253
        and all(
            re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
            for part in dns.split(".")
        ),
        "Invalid TLS DNS entry.",
    )
    return dns


def validate_origin(raw):
    require(
        raw.startswith("https://") and not re.search(r"[\s\\\x00-\x1f\x7f|?#]", raw),
        "Use one HTTPS origin for the public URL.",
    )
    url = urlsplit(raw)
    # Permit a TLS-terminating reverse proxy with its own hostname.
    # Its public certificate need not be the container's LAN certificate.
    require(
        url.hostname
        and url.username is None
        and url.port != 0
        and not url.netloc.endswith(":")
        and url.path in ("", "/"),
        "Use one HTTPS origin for the public URL.",
    )
    if ":" in url.hostname:
        require(
            re.fullmatch(r"\[[0-9a-fA-F:.]+\](?::[0-9]+)?", url.netloc),
            "Invalid public IPv6 origin.",
        )
        ipaddress.IPv6Address(url.hostname)
    elif re.fullmatch(r"[0-9.]+", url.hostname):
        ipaddress.IPv4Address(url.hostname)
    else:
        dns_name(url.hostname)


def tailnet_identity(socket):
    require(
        socket.is_absolute() and socket.is_socket(),
        "Tailscale unavailable. Verify the socket or set a trusted HTTPS origin.",
    )
    binary = next(
        (
            candidate
            for candidate in ("/usr/bin/tailscale", "/usr/local/bin/tailscale")
            if os.access(candidate, os.X_OK)
        ),
        None,
    )
    require(
        binary,
        "Tailscale CLI unavailable. Verify integration or set a trusted HTTPS origin.",
    )
    # Unraid may inject the daemon after process startup. Do not pick a
    # peer or switch an existing issuer to the LAN if discovery fails.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            result = subprocess.run(  # nosec B603 - fixed local CLI, no shell
                [binary, "--socket=" + str(socket), "status", "--json"],
                stdin=subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin"},
                capture_output=True,
                check=False,
                timeout=3,
            )
            if result.returncode == 0:
                device = json.loads(result.stdout).get("Self") or {}
                name = device.get("DNSName")
                if name:
                    addresses = device.get("TailscaleIPs") or []
                    require(isinstance(addresses, list), "Unexpected tailnet address.")
                    ip = str(ipaddress.ip_address(addresses[0])) if addresses else ""
                    return dns_name(name), ip
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
        time.sleep(1)
    raise StorageError(
        "No local MagicDNS identity. Verify Tailscale or set a trusted HTTPS origin."
    )


def network(env):
    lan = str(ipaddress.IPv4Address(env["GBRAIN_LAN_BIND"]))
    port = int(env.get("GBRAIN_HTTP_PORT") or 3132)
    require(0 < port < 65536, "Invalid published HTTPS port.")
    origin = env.get("GBRAIN_PUBLIC_URL") or ""
    name = address = ""
    if not origin:
        policy = env.get("TS_PUBLIC_URL") or ""
        sock = Path(env.get("TS_SOCKET") or "/var/run/tailscale/tailscaled.sock")
        if policy == "auto" or (not policy and sock.is_socket()):
            name, address = tailnet_identity(sock)
            origin = f"https://{name}:{port}"
        elif policy in ("", "off"):
            origin = f"https://{lan}:{port}"
        else:
            origin = policy
    validate_origin(origin)
    return origin, name, address


def origins(env):
    lan = str(ipaddress.IPv4Address(env["GBRAIN_LAN_BIND"]))
    port = int(env.get("GBRAIN_HTTP_PORT") or 3132)
    require(0 < port < 65536, "Invalid published HTTPS port.")
    raw = env.get("GBRAIN_PUBLIC_URL") or ""
    if raw:
        validate_origin(raw)
    names = {"DNS:gbrain-aio.lan", "DNS:localhost", "IP:127.0.0.1", "IP:" + lan}
    for key in ("CERT_EXTRA_DNS", "TS_DERIVED_DNS_NAME"):
        for entry in (env.get(key) or "").split(","):
            if entry.strip():
                names.add("DNS:" + dns_name(entry.strip()))
    for key in ("CERT_EXTRA_IPS", "TS_DERIVED_IP"):
        for entry in (env.get(key) or "").split(","):
            if entry.strip():
                names.add("IP:" + str(ipaddress.ip_address(entry.strip())))
    return names


def openssl(*args):
    return subprocess.run(  # nosec B603 - no shell, fixed executable
        ["/usr/bin/openssl", *args],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=60,
    ).stdout.decode("ascii")


def verify(directory, names):
    cert, ca, key = (directory / f"{stem}.pem" for stem in ("cert", "ca", "key"))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # Never prompt on stdin for an unsupported encrypted private key.
    context.load_cert_chain(cert, key, password=lambda: b"")
    openssl("verify", "-CAfile", ca, "-purpose", "sslserver", cert)
    actual = set()
    for entry in openssl(
        "x509", "-noout", "-in", cert, "-ext", "subjectAltName"
    ).splitlines()[1:]:
        for item in entry.split(","):
            kind, _, value = item.strip().partition(":")
            if kind == "DNS":
                actual.add("DNS:" + value.lower().removesuffix("."))
            elif kind == "IP Address":
                actual.add("IP:" + str(ipaddress.ip_address(value)))
    require(
        names <= actual,
        "TLS identity differs. Verify the saved LAN address and certificate names.",
    )


def create_certs(directory, names):
    require(
        not nonempty(directory),
        "Unexpected TLS state. Refusing to replace certificates.",
    )
    with tempfile.TemporaryDirectory(dir=directory) as folder:
        stage = Path(folder)
        cert = stage / "cert.pem"
        key = stage / "key.pem"
        openssl(
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-sha256",
            "-days",
            "825",
            "-nodes",
            "-keyout",
            key,
            "-out",
            cert,
            "-subj",
            "/CN=gbrain-aio.lan",
            "-addext",
            "subjectAltName=" + ",".join(sorted(names)),
        )
        (stage / "ca.pem").write_bytes(cert.read_bytes())
        verify(stage, names)
        for file in stage.iterdir():
            file.chmod(0o600 if file == key else 0o644)
            os.link(file, directory / file.name)


def validate_options(env):
    for key in ("AIO_BACKUP_ENABLED", "AIO_GENERATE_SECRETS"):
        require(
            env.get(key) in (None, "", "true", "false"),
            f"Use true or false for {key}.",
        )
    if env.get("AIO_BACKUP_ENABLED") == "true":
        for key, maximum in (("AIO_BACKUP_DAILY", 365), ("AIO_BACKUP_WEEKLY", 104)):
            raw = env.get(key)
            require(
                not raw
                or (re.fullmatch("[0-9]{1,3}", raw) and 1 <= int(raw) <= maximum),
                f"Use a retention period from 1 to {maximum} for {key}.",
            )
    for key in ("BRAIN_UID", "BRAIN_GID"):
        value = env.get(key) or "99"
        require(
            re.fullmatch("[0-9]{1,10}", value) and 0 < int(value) < 4294967295,
            "Use non-root numeric IDs for the empty document mount.",
        )


def prepare_empty_source(path, env):
    """On fresh storage only, inspect and set ownership on the same directory."""
    validate_options(env)
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        before = os.fstat(fd)
        with os.scandir(fd) as entries:
            if next(entries, None) is not None:
                return False
        current = path.lstat()
        require(
            os.path.samestat(before, current)
            and current.st_ctime_ns == before.st_ctime_ns,
            "The document directory changed. Stop writers and verify the mapping.",
        )
        pair = (int(env.get("BRAIN_UID") or "99"), int(env.get("BRAIN_GID") or "100"))
        if (current.st_uid, current.st_gid) != pair:
            os.fchown(fd, *pair)
        return True
    finally:
        os.close(fd)


def validate_mounts(info, root, paths, env):
    """Reject live aliases visible through Linux mounts before creating state."""
    pg, home, _ = paths
    primary = (root,) if root == home.parent else paths
    sessions = Path("/session-logs")
    backups = Path("/backups")
    targets = {
        *primary,
        # Include inactive Docker mounts too. A later start must not
        # mistake files written through an alias for another cluster.
        Path("/data/aio"),
        Path("/data/postgres"),
        Path("/var/lib/gbrain"),
        Path("/config/caddy"),
        Path("/my-brain"),
        Path("/source/brain"),
        sessions,
        backups,
        Path("/restore"),
    }
    rows = {}
    for line in info.splitlines():
        fields = line.split()
        require(len(fields) >= 10, "Unreadable mount information.")
        path = Path(fields[4])
        require(
            path != Path("/source"),
            "Mount the document directory at /source/brain directly.",
        )
        if path.is_relative_to(pg / "pg_wal") or path.is_relative_to(pg / "pg_tblspc"):
            raise StorageError("External WAL or tablespaces require separate recovery.")
        require(
            not any(target in path.parents for target in targets),
            "Unexpected nested mount. Preserve complete, separate storage roots.",
        )
        if path not in targets:
            continue
        require(path not in rows, "Conflicting mount targets.")
        flags = fields[5].split(",")
        if path == sessions:
            require("ro" in flags, "Mount session logs read-only.")
        if path == backups and env.get("AIO_BACKUP_ENABLED") == "true":
            require("rw" in flags, "Scheduled backups require writable /backups.")
        if path in primary:
            require("rw" in flags, "Original writable appdata storage is required.")
        device, backing = fields[2], Path(fields[3])
        for other_device, other in rows.values():
            require(
                device != other_device
                or not (backing.is_relative_to(other) or other.is_relative_to(backing)),
                "Overlapping data, document, session or recovery mounts. Check the saved paths.",
            )
        rows[path] = (device, backing)
    require(all(p in rows for p in primary), "Missing original appdata mount.")
    if env.get("AIO_BACKUP_ENABLED") == "true":
        require(backups in rows, "Scheduled backups require a separate /backups mount.")


def preflight(env):
    validate_options(env)
    require(not Path("/source").is_symlink(), "Unsafe document mount parent.")
    explicit = env.get("AIO_APPDATA", "")
    root = Path(explicit or "/data/aio")
    default = Path("/data/aio")
    split = (Path("/data/postgres"), Path("/var/lib/gbrain"), Path("/config/caddy"))
    if explicit:
        require(
            re.fullmatch(r"/[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", explicit)
            and root.resolve() == root
            and all(
                root != p and p not in root.parents and root not in p.parents
                for p in (
                    *split,
                    Path("/my-brain"),
                    Path("/source/brain"),
                    Path("/backups"),
                    Path("/restore"),
                    Path("/session-logs"),
                )
            )
            and any(
                line.split()[4] == explicit
                for line in Path("/proc/self/mountinfo").read_text().splitlines()
            ),
            "Map Appdata Mode to its own persistent mount.",
        )
        require(root == default or not nonempty(default), "Conflicting appdata roots.")
    paths = layout(root, split, bool(explicit))
    validate_mounts(Path("/proc/self/mountinfo").read_text(), root, paths, env)
    existing = check_storage(*paths)
    names = origins(env)
    if existing:
        verify(paths[2] / "certs", names)
        for line in (paths[1] / "runtime.env").read_text().splitlines():
            key, _, value = line.partition("=")
            if key in ("OLLAMA_API_KEY", "TOGETHER_API_KEY") and value not in (
                "",
                "''",
            ):
                if key == "TOGETHER_API_KEY" and value == "ollama":
                    continue
                require(
                    env.get(key),
                    "Restore the original provider settings before upgrading.",
                )
    print("" if paths == split else root)


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["network"]:
            print("|".join(network(os.environ)))
        elif sys.argv[1:] == ["preflight"]:
            preflight(os.environ)
        elif sys.argv[1:] == ["prepare-empty-source"]:
            empty = prepare_empty_source(Path("/source/brain"), os.environ)
            print("empty" if empty else "populated")
        elif sys.argv[1:] == ["tls"]:
            target = Path(os.environ["CERT_DIR"])
            if Path("/run/gbrain-aio-initdb").is_file():
                create_certs(target, origins(os.environ))
            else:
                verify(target, origins(os.environ))
        else:
            raise StorageError("Expected a storage operation.")
    except StorageError as error:
        sys.exit(str(error))
    except (
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        OSError,
        subprocess.SubprocessError,
    ):
        sys.exit(
            "Storage, TLS or network validation failed. Verify mounts, saved addresses and credentials."
        )
