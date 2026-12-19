from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest

from tests.helpers import (
    IMAGE_TAG,
    INTERNAL_HEALTH,
    PUBLISHED_PORT,
    ContainerHandle,
    DockerRuntime,
    base_env,
    docker_available,
    docker_volume,
    run_command,
)
from tests.release.fleet_gate import qualify, verify_release_daemon

pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def runtime() -> DockerRuntime:
    verify_release_daemon()
    if not docker_available():
        pytest.skip("Docker is unavailable; integration tests require Docker.")
    runtime = DockerRuntime(IMAGE_TAG)
    runtime.build()
    return runtime


@pytest.mark.timeout(2400)
def test_release_upgrade_qualification(
    request: pytest.FixtureRequest, tmp_path: Path, capsys
) -> None:
    """Run on the existing fleet integration entrypoint, including pre-publish validation."""
    request.getfixturevalue("runtime")
    with capsys.disabled():
        qualify(IMAGE_TAG, tmp_path)


# --- 1. Image starts successfully -------------------------------------------
@pytest.mark.timeout(300)
def test_image_starts_and_reaches_internal_health(runtime: DockerRuntime) -> None:
    # The session fixture builds the image during THIS test, and first boot
    # runs init + first sync; the fleet's --timeout=90 default cap fits later
    # tests (warm image), not the cold first one.
    with runtime.container() as c:
        c.wait_for_internal_health()
        assert c.is_running()  # nosec B101


# --- 2. PostgreSQL initializes ------------------------------------------------
def test_postgres_initializes(runtime: DockerRuntime) -> None:
    with runtime.container() as c:
        c.wait_for_internal_health()
        # PG_VERSION is written by initdb on first boot.
        assert c.path_exists("/data/postgres/PG_VERSION")  # nosec B101
        # pg_isready against the loopback listener inside the container.
        result = c.exec("pg_isready -h 127.0.0.1 -p 5432")
        assert result.returncode == 0  # nosec B101
        assert "accepting connections" in result.stdout  # nosec B101


# --- 3. GBrain starts --------------------------------------------------------
def test_gbrain_http_serves_health(runtime: DockerRuntime) -> None:
    with runtime.container() as c:
        c.wait_for_internal_health()
        result = c.exec(f"curl -fsS {INTERNAL_HEALTH}")
        assert result.returncode == 0  # nosec B101
        assert '"status":"ok"' in result.stdout  # nosec B101


# --- 4. Caddy starts ---------------------------------------------------------
def test_caddy_serves_https(runtime: DockerRuntime) -> None:
    with runtime.container() as c:
        c.wait_for_https()
        # Caddy is the only process that publishes 3132.
        result = c.exec(
            "curl --cacert /config/caddy/certs/ca.pem -fsS https://127.0.0.1:3132/health"
        )
        assert result.returncode == 0  # nosec B101
        assert '"status":"ok"' in result.stdout  # nosec B101


# --- 5. External health endpoint works ---------------------------------------
def test_external_health_endpoint(runtime: DockerRuntime) -> None:
    with runtime.container(test_https_binding=True) as c:
        c.wait_for_https()
        # A peer trusts only this fixture's public CA. Connect over the private
        # bridge while retaining 127.0.0.1 for certificate verification.
        ca = c.read_text("/config/caddy/certs/ca.pem")
        if "BEGIN CERTIFICATE" not in ca or "PRIVATE KEY" in ca:
            pytest.fail("Invalid public CA")
        result = run_command(
            [
                "docker",
                "run",
                "-i",
                "--rm",
                "--network",
                c.network,
                "--tmpfs",
                "/trust:rw,noexec,nosuid,mode=0700",
                "--entrypoint",
                "/bin/sh",
                runtime.image_tag,
                "-ec",
                "cat > /trust/ca.pem && exec curl -fsS --noproxy '*' "
                '--cacert /trust/ca.pem --max-time 15 --connect-to "$1" "$2"',
                "_",
                f"127.0.0.1:{PUBLISHED_PORT}:{c.name}:{PUBLISHED_PORT}",
                f"https://127.0.0.1:{PUBLISHED_PORT}/health",
            ],
            input_text=ca,
        )
        assert result.returncode == 0  # nosec B101
        assert '"status":"ok"' in result.stdout  # nosec B101


# --- 6. PostgreSQL is not published to the host -------------------------------
def test_postgres_not_published_to_host(runtime: DockerRuntime) -> None:
    with runtime.container(test_https_binding=True) as c:
        c.wait_for_internal_health()
        # Inspect the published port map from the host. 5432 must be absent;
        # 3132 (HTTPS via Caddy) must be the only published port.
        bindings = json.loads(
            run_command(
                [
                    "docker",
                    "inspect",
                    "--format",
                    "{{json .HostConfig.PortBindings}}",
                    c.name,
                ]
            ).stdout
        )
        assert set(bindings) == {"3132/tcp"}  # nosec B101
        assert [b["HostIp"] for b in bindings["3132/tcp"]] == [
            "127.0.0.1"
        ]  # nosec B101


# --- 7. Persistent data survives restart -------------------------------------
def test_persistent_data_survives_restart(runtime: DockerRuntime) -> None:
    with runtime.container() as c:
        c.wait_for_internal_health()
        pg_version_before = c.read_text("/data/postgres/PG_VERSION").strip()
        fingerprint = "grep -q '^GBRAIN_DATABASE_URL=' /var/lib/gbrain/runtime.env && sha256sum /var/lib/gbrain/runtime.env"
        runtime_env_before = c.exec(fingerprint).stdout
        assert pg_version_before  # nosec B101
        assert runtime_env_before.strip()  # nosec B101

        c.restart()
        c.wait_for_internal_health()

        pg_version_after = c.read_text("/data/postgres/PG_VERSION").strip()
        runtime_env_after = c.exec(fingerprint).stdout
        assert pg_version_after == pg_version_before  # nosec B101
        assert runtime_env_after == runtime_env_before  # nosec B101


@pytest.mark.timeout(360)
def test_postgres_clean_stop_with_open_transaction(runtime: DockerRuntime) -> None:
    """Check the stopped PG17 control file before startup can replay WAL."""
    with runtime.container(env_overrides={"EMBEDDING_MODEL": "none"}) as c:
        c.wait_for_https()
        psql = [
            "gosu",
            "postgres",
            "/usr/lib/postgresql/17/bin/psql",
            "-XAtqw",
            "-v",
            "ON_ERROR_STOP=1",
            "-h",
            "/run/postgresql",
            "-d",
            "gbrain",
        ]

        def sql(statement: str) -> str:
            return run_command(
                ["docker", "exec", c.name, *psql, "-c", statement]
            ).stdout.strip()

        sql("CREATE TABLE aio_stop_test (id integer PRIMARY KEY)")
        sql("INSERT INTO aio_stop_test VALUES (1)")
        run_command(
            [
                "docker",
                "exec",
                "-d",
                "-e",
                "PGAPPNAME=aio-open-transaction",
                c.name,
                *psql,
                "-c",
                "BEGIN; INSERT INTO aio_stop_test VALUES (2); SELECT pg_sleep(180); COMMIT",
            ]
        )
        for _ in range(30):
            if (
                sql(
                    "SELECT count(*) FROM pg_stat_activity WHERE application_name='aio-open-transaction' "
                    "AND state='active' AND wait_event='PgSleep' AND xact_start IS NOT NULL"
                )
                == "1"
            ):
                break
            time.sleep(1)
        else:
            pytest.fail("No open transaction at shutdown")
        started = time.monotonic()
        run_command(["docker", "stop", "--time", "90", c.name])
        elapsed = time.monotonic() - started
        print(f"Stopped PostgreSQL fixture in {elapsed:.3f} seconds")
        assert elapsed < 90 and not c.is_running()  # nosec B101
        for expected in (
            "received fast shutdown request",
            "database system is shut down",
        ):
            # Do not expose startup credentials or full server logs in a failed assertion.
            if expected not in c.logs():
                pytest.fail("Incomplete PostgreSQL stop log")
        result = run_command(
            [
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--mount",
                f"type=volume,src={c.data_volume},dst=/check,readonly,volume-nocopy",
                "--entrypoint",
                "gosu",
                runtime.image_tag,
                "postgres",
                "env",
                "LC_ALL=C",
                "/usr/lib/postgresql/17/bin/pg_controldata",
                "/check",
            ]
        )
        states = [
            line.partition(":")[2].strip()
            for line in result.stdout.splitlines()
            if line.startswith("Database cluster state:")
        ]
        assert states == ["shut down"]  # nosec B101
        run_command(["docker", "start", c.name])
        c.wait_for_https()
        assert sql("SELECT id FROM aio_stop_test ORDER BY id") == "1"  # nosec B101


# --- 8. Required environment variables are enforced --------------------------
def _wait_for_container_exit(c: ContainerHandle, *, timeout: int = 60) -> None:
    """Wait for the container to stop. Bootstrap exits 64 on invalid env."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if not c.is_running():
            return
        time.sleep(1)
    raise AssertionError(f"{c.name} did not exit within {timeout}s.")


def test_missing_postgres_password_fails_boot(runtime: DockerRuntime) -> None:
    env = base_env()
    # Empty string triggers the bootstrap's `-z` check (POSTGRES_PASSWORD is
    # required). A `del` would not propagate because container() starts from a
    # fresh base_env() and merges overrides on top.
    env["POSTGRES_PASSWORD"] = ""  # nosec B105 - test fixture
    with runtime.container(env_overrides=env) as c:
        # The container should exit (bootstrap exits 64) rather than run.
        _wait_for_container_exit(c)
        if "POSTGRES_PASSWORD is required" not in c.logs():
            pytest.fail("Missing password was not rejected by bootstrap")


def test_non_alphanumeric_password_fails_boot(runtime: DockerRuntime) -> None:
    env = base_env()
    env["POSTGRES_PASSWORD"] = "has space!"  # nosec B105 - test fixture
    with runtime.container(env_overrides=env) as c:
        _wait_for_container_exit(c)
        if "must be alphanumeric" not in c.logs():
            pytest.fail("Invalid password was not rejected by bootstrap")


# --- 9. Bundled certificate is generated and reused --------------------------
def test_cert_generated_and_reused(runtime: DockerRuntime) -> None:
    with runtime.container() as c:
        c.wait_for_https()
        cert_path = "/config/caddy/certs/cert.pem"
        key_path = "/config/caddy/certs/key.pem"
        ca_path = "/config/caddy/certs/ca.pem"
        assert c.path_exists(cert_path)  # nosec B101
        assert c.path_exists(key_path)  # nosec B101
        assert c.path_exists(ca_path)  # nosec B101
        cert_before = c.read_text(cert_path)

        c.restart()
        c.wait_for_https()

        cert_after = c.read_text(cert_path)
        assert cert_after == cert_before  # nosec B101


# --- 10. Mounted brain path behaves correctly ---------------------------------
def test_mounted_brain_path_is_visible(runtime: DockerRuntime) -> None:
    # Use a Docker named volume for the brain mount rather than a host tempdir.
    # The container chowns the mounted brain to BRAIN_UID:BRAIN_GID (99:100)
    # during first boot. On CI runners (e.g. GitHub Actions) the runner user
    # cannot delete a host bind-mount directory once the container has chowned
    # it to 99:100, so a tempdir leaks and `TemporaryDirectory` cleanup raises
    # PermissionError. A named volume is owned by Docker, chowns fine, and is
    # removed cleanly regardless of the runner's user.
    with docker_volume("gbrain-aio-pytest-brain") as brain_volume:
        with runtime.container(brain_mount=brain_volume) as c:
            c.wait_for_internal_health()
            # The brain mount is exposed at the fixed target /source/brain.
            assert c.path_exists("/source/brain")  # nosec B101
            assert not c.path_exists("/source/brain/.git")  # nosec B101
            assert not c.path_exists(
                "/var/lib/gbrain/.gbrain/need-graph-backfill"
            )  # nosec B101
            assert not c.path_exists(
                "/var/lib/gbrain/.gbrain/graph-backfill.done"
            )  # nosec B101
            journal = json.loads(c.read_text("/var/lib/gbrain/.gbrain/aio-setup.json"))
            assert journal["empty_root"] is True  # nosec B101
            assert journal["sync"] == "not_required"  # nosec B101
            # Bootstrap chowns it to BRAIN_UID:BRAIN_GID (99:100).
            result = c.exec("stat -c '%u:%g' /source/brain")
            assert result.stdout.strip() == "99:100"  # nosec B101
            assert (
                c.read_text("/run/gbrain-aio/source").strip() == "default"
            )  # nosec B101
            assert not c.path_exists("/run/gbrain-aio/scheduled")  # nosec B101
            # Never include the configuration's database URL in pytest output.
            config = json.loads(c.exec("""python3 -I - <<'PY'
import json
with open('/var/lib/gbrain/.gbrain/config.json') as file:
    saved = json.load(file)
keys = ('embedding_model', 'embedding_dimensions', 'chat_model', 'expansion_model')
print(json.dumps({key: saved[key] for key in keys if key in saved}))
PY""").stdout)
            assert config["embedding_model"] == "ollama:embeddinggemma"  # nosec B101
            assert config["embedding_dimensions"] == 768  # nosec B101
            assert (
                "chat_model" not in config and "expansion_model" not in config
            )  # nosec B101
            c.exec(
                "cmp /source/.gbrain-owner-*.json "
                "/var/lib/gbrain/.gbrain/persistence/source-parent-reservation.json"
            )
            for _ in range(90):
                status = c.exec(
                    "cat /var/lib/gbrain/.gbrain/aio-status.json", check=False
                )
                if (
                    status.returncode == 0
                    and json.loads(status.stdout)["state"] == "waiting_for_ollama"
                ):
                    break
                time.sleep(1)
            else:
                pytest.fail(
                    "Service answered, but deferred provider state was never recorded"
                )
            assert c.path_exists(
                "/var/lib/gbrain/.gbrain/need-first-sync"
            )  # nosec B101


@pytest.mark.timeout(420)
@pytest.mark.parametrize("scheduled", [False, True])
def test_plain_import_stays_private_until_review_and_restart(
    runtime: DockerRuntime,
    scheduled: bool,
) -> None:
    document = "# Synthetic note\r\n\r\nPreserve these bytes.\r\n"
    with docker_volume("review-brain") as volume:
        run_command(
            [
                "docker",
                "run",
                "--rm",
                "-i",
                "--network",
                "none",
                "-v",
                f"{volume}:/fixture",
                "--entrypoint",
                "/bin/sh",
                runtime.image_tag,
                "-ec",
                "chown 99:100 /fixture && chmod 750 /fixture && "
                "exec gosu gbrain /bin/sh -ec 'umask 027; cat > /fixture/note.md'",
            ],
            input_text=document,
        )
        env = {
            "EMBEDDING_MODEL": "none",
            "AIO_BACKGROUND_TASKS": str(scheduled).lower(),
        }
        with runtime.container(brain_mount=volume, env_overrides=env) as c:
            c.wait_for_https()
            preview = json.loads(
                c.exec("/usr/local/bin/gbrain-first-boot --review-import").stdout
            )
            assert preview["kind"] == "plain" and preview["files"] == 1  # nosec B101
            assert preview["bytes"] == len(document.encode())  # nosec B101
            digest = preview["sha256"]
            if not re.fullmatch("[0-9a-f]{64}", digest):
                pytest.fail("Invalid import preview digest")
            for stage in ("review", "accepted"):
                if stage == "accepted":
                    c.exec(f"/usr/local/bin/gbrain-first-boot --accept-import {digest}")
                for method, route, expected in (
                    ("GET", "/health", "200"),
                    ("POST", "/health", "503"),
                    ("GET", "/admin/", "503"),
                    ("POST", "/token", "503"),
                    ("POST", "/mcp", "503"),
                ):
                    result = c.exec(
                        "curl -sS --max-time 10 --cacert /config/caddy/certs/ca.pem "
                        "-o /dev/null -w '%{http_code}' "
                        f"-X {method} https://127.0.0.1:3132{route}"
                    )
                    assert result.stdout == expected, (stage, route)  # nosec B101
                c.exec(
                    "cd /run/gbrain-aio && test -f awaiting-import "
                    "&& test ! -e ready && test ! -e verified && test ! -e scheduled "
                    "&& test ! -e source && test ! -e path"
                )
                info = c.exec("stat -c '%u:%g:%a' /source/brain/note.md")
                assert info.stdout.strip() == "99:100:640"  # nosec B101
                assert (
                    c.exec("ls -A /source/brain").stdout.strip() == "note.md"
                )  # nosec B101
                c.exec(
                    "test -z \"$(find /source -maxdepth 1 -name '.gbrain-owner-*' -print -quit)\""
                )
                # Compare raw CRLF bytes without subprocess text conversion.
                check = c.exec("od -An -v -tx1 /source/brain/note.md")
                assert bytes.fromhex(check.stdout) == document.encode()  # nosec B101

            # The scheduled case proves that opt-in cannot bypass review.
            # Finish the actual import with all background jobs disabled.
            if not scheduled:
                c.restart()
                c.wait_for_https()
                for _ in range(120):
                    if c.path_exists("/run/gbrain-aio/verified"):
                        break
                    time.sleep(1)
                else:
                    pytest.fail("First import did not finish after consent")
                status = json.loads(
                    c.read_text("/var/lib/gbrain/.gbrain/aio-status.json")
                )
                assert (
                    status["state"] == "keyword_only" and status["source"] == "brain"
                )  # nosec B101
                c.exec(
                    "cd /run/gbrain-aio && test -f ready && test ! -e awaiting-import "
                    "&& test ! -e scheduled && test -f /run/gbrain-aio-clients-ready "
                    '&& test "$(cat source)" = brain '
                    "&& cmp /source/.gbrain-owner-*.json "
                    "/var/lib/gbrain/.gbrain/persistence/source-parent-reservation.json"
                )
                result = c.exec(
                    "gosu postgres psql -XAtqw -v ON_ERROR_STOP=1 -h /run/postgresql -d gbrain "
                    "-c \"SELECT count(*) FROM pages WHERE source_id='brain' AND slug='note' "
                    "AND compiled_truth LIKE '%Preserve these bytes.%'\""
                )
                assert result.stdout.strip() == "1"  # nosec B101
                denied = c.exec(
                    "curl -sS --max-time 10 --cacert /config/caddy/certs/ca.pem "
                    "-o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' "
                    "-d '{}' https://127.0.0.1:3132/mcp"
                )
                assert denied.stdout in ("401", "403")  # nosec B101


# --- 11. Worker startup follows explicit opt-in -------------------------------
@pytest.mark.timeout(300)
@pytest.mark.parametrize("scheduled", [False, True])
def test_worker_process_runs(runtime: DockerRuntime, scheduled: bool) -> None:
    env = {"EMBEDDING_MODEL": "none"}
    if scheduled:
        env["AIO_BACKGROUND_TASKS"] = "true"
    with docker_volume("worker-brain") as brain:
        with runtime.container(brain_mount=brain, env_overrides=env) as c:
            c.wait_for_https()
            for _ in range(120):
                if c.path_exists("/run/gbrain-aio/verified"):
                    break
                time.sleep(1)
            else:
                pytest.fail("First sync and doctor did not settle")
            # Exact NUL-delimited arguments avoid matching the grep or shell
            # performing the check, even without ps in the image.
            probe = """for f in /proc/[0-9]*/cmdline; do
                if grep -zqx jobs "$f" && grep -zqx supervisor "$f"; then exit 0; fi
            done
            exit 1"""
            assert c.path_exists("/run/gbrain-aio/scheduled") == scheduled  # nosec B101
            for _ in range(12):
                outcome = c.exec(probe, check=False).returncode
                assert outcome in (0, 1)  # nosec B101
                if outcome == 0:
                    assert scheduled  # nosec B101
                    break
                time.sleep(1)
            else:
                assert not scheduled  # nosec B101


def _backup_after_sync(c: ContainerHandle) -> str:
    # HTTP readiness precedes the source sync and first diagnostic. Require
    # a new status from this boot. A saved status alone can predate restart.
    for _ in range(90):
        status = c.exec(
            "cd /var/lib/gbrain/.gbrain && test aio-status.json -nt /run/gbrain-aio/ready "
            "&& test ! -e need-graph-backfill && test ! -e need-first-doctor "
            "&& cat aio-status.json",
            check=False,
        )
        if status.returncode == 0:
            data = json.loads(status.stdout)
            if (
                data.get("source") == "default"
                and data["state"] == "waiting_for_ollama"
            ):
                break
        time.sleep(1)
    else:
        pytest.fail("First sync and startup diagnostics did not settle after restart")

    # Never accept an incomplete point. Only a detected live change permits a
    # fresh snapshot, with the same bounded retry used by the restore rehearsal.
    for attempt in range(3):
        result = c.exec("aio backup create", check=False)
        if result.returncode == 0:
            return result.stdout.strip()
        changed = ("Files changed during copy", "Files changed during backup")
        if any(reason in result.stderr for reason in changed) and attempt < 2:
            time.sleep(15)
            continue
        for reason in (
            *changed,
            "GBrain ownership or permissions changed during copy",
            "Linked or special file found",
            "No persistent brain mount",
            "Recovery point already exists",
            "pg_basebackup",
            "pg_verifybackup",
        ):
            if reason in result.stderr:
                pytest.fail("Backup failed during the recovery test: " + reason)
        pytest.fail(f"Backup failed with exit code {result.returncode}")
    pytest.fail("No verified backup point")


@pytest.mark.timeout(300)
def test_generated_password_survives_restart(runtime: DockerRuntime) -> None:
    env = {"POSTGRES_PASSWORD": str(), "AIO_GENERATE_SECRETS": "true"}
    with docker_volume("brain-diagnostics") as source:
        with runtime.container(
            recovery=True, env_overrides=env, brain_mount=source
        ) as c:
            c.wait_for_https()
            fingerprint = "sha256sum /var/lib/gbrain/.aio-postgres"
            before = c.exec(fingerprint).stdout
            assert before.strip()  # nosec B101
            c.restart()
            c.wait_for_https()
            assert c.exec(fingerprint).stdout == before  # nosec B101
            report = json.loads(c.exec("aio doctor --json").stdout)
            assert report["app"] == "gbrain-aio"  # nosec B101
            point = _backup_after_sync(c)
            if not re.fullmatch(r"[0-9]{8}T[0-9]{6}Z-manual", point):
                pytest.fail("Invalid recovery point identifier")
            c.exec(f"aio backup verify {point}")
            c.exec(f"aio backup restore {point}")
            c.exec(f"test -s /restore/{point}/postgres/PG_VERSION")
            for original, staged in (
                ("/var/lib/gbrain/.aio-postgres", "state/.aio-postgres"),
                ("/var/lib/gbrain/.gbrain/config.json", "state/.gbrain/config.json"),
                ("/source/brain/.gbrain-owner.json", "brain/.gbrain-owner.json"),
                ("/config/caddy/certs/cert.pem", "caddy/certs/cert.pem"),
                ("/config/caddy/certs/key.pem", "caddy/certs/key.pem"),
            ):
                c.exec(f"cmp -s {original} /restore/{point}/{staged}")
