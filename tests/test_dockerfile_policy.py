from __future__ import annotations

from tests.conftest import REPO_ROOT


def _compose() -> str:
    return (REPO_ROOT / "compose.yaml").read_text()


def _compose_ports_block() -> str:
    """Return only the lines under the `ports:` key (actual mappings, not comments)."""
    lines = _compose().splitlines()
    out: list[str] = []
    in_ports = False
    for ln in lines:
        stripped = ln.strip()
        if stripped.startswith("ports:"):
            in_ports = True
            continue
        if in_ports:
            if (
                stripped
                and not stripped.startswith("#")
                and not stripped.startswith("-")
            ):
                break
            if stripped.startswith("-"):
                out.append(stripped)
    return "\n".join(out)


def _compose_env_block() -> str:
    """Return only the lines under the `environment:` key (actual vars, not comments)."""
    lines = _compose().splitlines()
    out: list[str] = []
    in_env = False
    for ln in lines:
        stripped = ln.strip()
        if stripped.startswith("environment:"):
            in_env = True
            continue
        if in_env:
            if (
                stripped
                and not stripped.startswith("#")
                and not stripped.startswith("-")
            ):
                break
            if stripped.startswith("-"):
                out.append(stripped)
    return "\n".join(out)


def _dockerfile() -> str:
    return (REPO_ROOT / "Dockerfile").read_text()


def _bootstrap() -> str:
    return (REPO_ROOT / "rootfs/etc/cont-init.d/01-bootstrap.sh").read_text()


def _postgres_init() -> str:
    return (REPO_ROOT / "rootfs/etc/cont-init.d/02-init-postgres.sh").read_text()


def _caddy_tls() -> str:
    return (REPO_ROOT / "rootfs/etc/cont-init.d/03-init-caddy-tls.sh").read_text()


def _worker() -> str:
    return (REPO_ROOT / "rootfs/etc/services.d/gbrain-worker/run").read_text()


def _autopilot() -> str:
    return (REPO_ROOT / "rootfs/etc/services.d/gbrain-autopilot/run").read_text()


# --- Security invariants (static, no Docker needed) ---------------------------


def test_postgres_5432_is_never_published() -> None:
    ports = _compose_ports_block()
    # No host port mapping for 5432 anywhere in the ports block.
    assert "5432" not in ports  # nosec B101


def test_no_agent_database_url_in_compose() -> None:
    # Agents/Hermes must never receive DATABASE_URL. It is only written to
    # /var/lib/gbrain/runtime.env inside the container by the bootstrap script.
    env = _compose_env_block()
    assert "DATABASE_URL" not in env  # nosec B101


def test_only_3132_is_published() -> None:
    ports = _compose_ports_block()
    # The only published port is 3132 (HTTPS via Caddy).
    assert "3132" in ports  # nosec B101
    # No other host port mappings.
    for port in ("8080", "3000", "5432", "3131"):
        assert f":{port}" not in ports  # nosec B101


def test_postgres_listens_on_loopback_only() -> None:
    init = _postgres_init()
    service = (REPO_ROOT / "rootfs/etc/services.d/postgres/run").read_text()
    assert "-c listen_addresses=127.0.0.1 -c port=5432" in service  # nosec B101
    assert "-c unix_socket_directories=/run/postgresql" in service  # nosec B101
    assert "postgresql.conf" not in init and "chown -R" not in init  # nosec B101


def test_postgres_password_is_required_and_alphanumeric() -> None:
    bootstrap = _bootstrap()
    assert "POSTGRES_PASSWORD is required" in bootstrap  # nosec B101
    assert "must be alphanumeric" in bootstrap  # nosec B101


def test_cert_is_reused_when_present() -> None:
    tls = _caddy_tls()
    storage = (REPO_ROOT / "rootfs/usr/local/lib/gbrain_storage.py").read_text()
    assert "gbrain_storage.py tls" in tls  # nosec B101
    assert "gbrain-aio-initdb" in storage  # nosec B101
    assert (
        "context.load_cert_chain" in storage and "names <= actual" in storage
    )  # nosec B101
    assert "os.link(file, directory / file.name)" in storage  # nosec B101


def test_worker_is_supervised_and_waits_for_postgres() -> None:
    worker = _worker()
    assert "gbrain jobs supervisor" in worker  # nosec B101
    assert "wait_postgres" in worker or "pg_isready" in worker  # nosec B101
    assert worker.index("wait_background") < worker.index(
        "gbrain jobs supervisor"
    )  # nosec B101


def test_autopilot_service_waits_for_postgres_and_uses_no_worker() -> None:
    auto = _autopilot()
    assert "wait_postgres" in auto  # nosec B101
    assert "--no-worker" in auto  # nosec B101
    assert '--interval "${INTERVAL}"' in auto  # nosec B101


def test_dockerfile_pins_upstream_sha() -> None:
    dockerfile = _dockerfile()
    assert "GBRAIN_GIT_SHA" in dockerfile  # nosec B101
    assert "checkout --detach" in dockerfile  # nosec B101
    assert "rev-parse HEAD" in dockerfile  # nosec B101


def test_dockerfile_uses_s6_overlay() -> None:
    dockerfile = _dockerfile()
    assert "s6-overlay" in dockerfile  # nosec B101
    assert 'ENTRYPOINT ["/init"]' in dockerfile  # nosec B101


def test_dockerfile_runs_gbrain_as_unraid_99_100() -> None:
    """gbrain must run as Unraid's nobody:users (99:100), not 999:999.

    The brain bind mount is owned by 99:100 on Unraid. If gbrain runs as a
    different uid/gid it cannot read 640-permission files in the brain,
    causing EACCES during sync. This guards against regressing to 999.

    ARG values are upstream pins (git shas, versions, image digests) that can
    legitimately contain any digits: GBRAIN_GIT_SHA a1164052...c5c509995
    broke a bare whole-file substring search on "999" during the
    v0.60.712.0 bump (GST false positive). No identity selector is an ARG --
    the runtime uid/gid is fixed by the useradd RUN line asserted below -- so
    the "999" guard scans everything except ARG pin lines.
    """
    dockerfile = _dockerfile()
    assert "useradd --system --uid 99 --gid users" in dockerfile  # nosec B101
    non_pin_lines = "\n".join(
        ln for ln in dockerfile.splitlines() if not ln.lstrip().startswith("ARG ")
    )
    assert "999" not in non_pin_lines  # nosec B101
    # chown targets must use the users group, not a gbrain group.
    assert "gbrain:users" in dockerfile  # nosec B101
    assert "gbrain:gbrain" not in dockerfile  # nosec B101


def test_local_overlay_is_independent_of_umask_and_bytecode() -> None:
    ignored = (REPO_ROOT / ".dockerignore").read_text().splitlines()
    assert ignored.index("**") < ignored.index("!rootfs/**")  # nosec B101
    for excluded in ("**/__pycache__/", "**/*.py[cod]"):
        assert ignored.index("!rootfs/**") < ignored.index(excluded)  # nosec B101
    dockerfile = (REPO_ROOT / "Dockerfile").read_text()
    for path in (
        "etc/cont-init.d",
        "etc/services.d",
        "etc/caddy",
        "usr/local/bin",
        "usr/local/lib",
    ):
        assert f"COPY rootfs/{path}/ /{path}/" in dockerfile  # nosec B101
    assert "chmod 644 /usr/local/lib/gbrain_*.py" in dockerfile  # nosec B101
    assert "COPY rootfs/ /" not in dockerfile  # nosec B101


def test_postgres_stops_cleanly_with_an_open_client() -> None:
    service = REPO_ROOT / "rootfs/etc/services.d/postgres"
    assert (service / "down-signal").read_bytes() == b"2\n"  # nosec B101
    assert "exec gosu postgres env" in (service / "run").read_text()  # nosec B101
    dockerfile = (REPO_ROOT / "Dockerfile").read_text()
    assert "S6_SERVICES_GRACETIME=60000" in dockerfile  # nosec B101
    assert "/etc/services.d/postgres/down-signal" in dockerfile  # nosec B101
    assert "stop_grace_period: 90s" in _compose()  # nosec B101
