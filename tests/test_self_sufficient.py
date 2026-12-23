from __future__ import annotations

from tests.conftest import REPO_ROOT


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text()


def _first_boot() -> str:
    return _read("rootfs/usr/local/bin/gbrain-first-boot")


def _http() -> str:
    return _read("rootfs/etc/services.d/gbrain-http/run")


def _worker() -> str:
    return _read("rootfs/etc/services.d/gbrain-worker/run")


def _autopilot() -> str:
    return _read("rootfs/etc/services.d/gbrain-autopilot/run")


def _dream_svc() -> str:
    return _read("rootfs/etc/services.d/gbrain-dream/run")


def _doctor_svc() -> str:
    return _read("rootfs/etc/services.d/gbrain-doctor/run")


def _xml() -> str:
    return _read("gbrain-aio.xml")


def _rootfs_blob() -> str:
    parts = [
        _first_boot(),
        _http(),
        _worker(),
        _autopilot(),
        _dream_svc(),
        _doctor_svc(),
        _read("rootfs/usr/local/lib/gbrain_index.py"),
        _read("rootfs/usr/local/bin/gbrain-dream-once"),
        _read("rootfs/usr/local/bin/gbrain-doctor-once"),
        _read("rootfs/usr/local/bin/gbrain-first-sync-post"),
        _read("rootfs/usr/local/lib/gbrain_settings.py"),
        _read("rootfs/usr/local/lib/gbrain_setup.py"),
        _read("rootfs/usr/local/lib/gbrain-aio-lib.sh"),
        _read("gbrain-aio.xml"),
        _read("compose.yaml"),
        _read(".env.example"),
    ]
    return "\n".join(parts)


def test_native_setup_before_services() -> None:
    http = _http()
    script = _first_boot()
    setup = _read("rootfs/usr/local/lib/gbrain_setup.py")
    assert (
        "gbrain_as python3 -Es /usr/local/lib/gbrain_setup.py" in script
    )  # nosec B101
    assert http.index("gbrain-first-boot") < http.index(
        "gbrain serve --http"
    )  # nosec B101
    assert "gbrain-first-boot ||" not in http  # nosec B101
    assert "gbrain-first-sync-post" not in http  # nosec B101
    assert "git init" not in script and "add -A" not in setup  # nosec B101
    assert "--force" not in setup and '"federate"' not in setup  # nosec B101
    assert (
        "INSERT INTO" not in setup and "default_transaction_read_only=on" in setup
    )  # nosec B101
    assert (
        "wait_scheduled" in _autopilot() and "wait_scheduled" in _dream_svc()
    )  # nosec B101


def test_index_service_waits_for_readiness_and_health() -> None:
    service = _read("rootfs/etc/services.d/gbrain-index/run")
    assert service.index("wait_config") < service.index(
        "/usr/local/bin/gbrain-health"
    )  # nosec B101
    assert service.index("/usr/local/bin/gbrain-health") < service.index(
        "gbrain-first-sync-post"
    )  # nosec B101
    for probe in (service, _read("rootfs/usr/local/bin/gbrain-first-doctor")):
        assert (
            "timeout 180 bash -c 'until /usr/local/bin/gbrain-health" in probe
        )  # nosec B101
        assert "curl -" not in probe  # nosec B101
    dream = _read("rootfs/usr/local/bin/gbrain-dream-once")
    assert dream.index('NAME="$(source_name)"') < dream.index("set +e")  # nosec B101
    assert (
        'gbrain dream --dir "${PATH_BRAIN}" --source "${NAME}"' in dream
    )  # nosec B101


def test_worker_and_doctor_require_explicit_consent_and_verified_setup() -> None:
    worker = _worker()
    assert "gbrain jobs supervisor --nice 10" in worker  # nosec B101
    assert worker.index("wait_background") < worker.index(
        "gbrain jobs supervisor"
    )  # nosec B101
    doctor = _doctor_svc()
    assert doctor.index("wait_background") < doctor.index(
        "gbrain-doctor-once"
    )  # nosec B101
    lib = _read("rootfs/usr/local/lib/gbrain-aio-lib.sh")
    body = lib[lib.index("wait_background()") : lib.index("wait_scheduled()")]
    assert (
        body.index("wait_config") < body.index("/scheduled") < body.index("/verified")
    )  # nosec B101
    assert "GBRAIN_SOURCE" not in body  # nosec B101
    assert "wait_background" in lib[lib.index("wait_scheduled()") :]  # nosec B101
    post = _read("rootfs/usr/local/bin/gbrain-first-sync-post")
    assert post.index("gbrain-first-doctor") < post.index("/verified")  # nosec B101
    for marker in ("need-first-sync", "need-first-doctor", "need-graph-backfill"):
        assert post.index(marker) < post.index("/verified")  # nosec B101
    assert "autopilot" not in worker  # nosec B101


def test_autopilot_is_s6_longrun_configurable_no_worker() -> None:
    auto = _autopilot()
    assert "--repo" in auto  # nosec B101
    assert '--interval "${INTERVAL}"' in auto  # nosec B101
    assert 'INTERVAL="${AUTOPILOT_INTERVAL:-1800}"' in auto  # nosec B101
    assert "--no-worker" in auto  # nosec B101
    assert "--install" not in auto  # nosec B101
    assert "gbrain-push-after-cycle" not in auto  # nosec B101


def test_dream_and_doctor_are_in_container_timers() -> None:
    dream = _dream_svc()
    doctor = _doctor_svc()
    assert 'gbrain-sleep-until "$(dream_at)"' in dream  # nosec B101
    assert "gbrain-dream-once" in dream  # nosec B101
    assert 'gbrain-sleep-until "$(doctor_day)" "$(doctor_at)"' in doctor  # nosec B101
    assert "gbrain-doctor-once" in doctor  # nosec B101
    assert "gbrain dream --dir" in _read(
        "rootfs/usr/local/bin/gbrain-dream-once"
    )  # nosec B101
    assert "cycle_already_running" in _read(
        "rootfs/usr/local/bin/gbrain-dream-once"
    )  # nosec B101
    assert "gbrain doctor --json" in _read(
        "rootfs/usr/local/bin/gbrain-doctor-once"
    )  # nosec B101
    assert "last-doctor.json" in _read(
        "rootfs/usr/local/bin/gbrain-doctor-once"
    )  # nosec B101
    assert "--remediate --max-usd" in _read(
        "rootfs/usr/local/bin/gbrain-doctor-once"
    )  # nosec B101


def test_retired_git_fields_cannot_stage_or_push_user_files() -> None:
    root = REPO_ROOT / "rootfs"
    assert not (root / "usr/local/bin/gbrain-push-after-cycle").exists()  # nosec B101
    for path in root.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        script = path.read_text()
        for forbidden in (
            "add -A",
            "remote set-url",
            "push origin",
            "git push",
            "http.extraHeader",
        ):
            assert forbidden not in script, path  # nosec B101


def test_no_hermes_jsonl_and_no_crontab_install() -> None:
    blob = _rootfs_blob()
    assert "session_corpus" not in blob  # nosec B101
    assert "autopilot --install" not in blob  # nosec B101
    assert ".jsonl" not in _xml()  # nosec B101
    # Guard against Hermes *wiring* (session capture / cron install / home
    # mounts) in the template. Product prose naming compatible agents (e.g.
    # the Overview) is allowed — that wording is not coupling.
    for marker in ("session_corpus", ".jsonl", "crontab", "HERMES_HOME"):
        assert marker not in _xml()  # nosec B101


def test_xml_has_optional_fields_empty_by_default() -> None:
    xml = _xml()
    for name in (
        "BRAIN_GIT_PUSH_URL",
        "BRAIN_GIT_PUSH_TOKEN",
        "DOCTOR_REMEDIATE_MAX_USD",
        "SKILLOPT_ENABLED",
        "NIGHTLY_QUALITY_PROBE",
        "PARSER_PROBE_ENABLED",
    ):
        assert f'Target="{name}"' in xml  # nosec B101
        assert f'Target="{name}" Default=""' in xml  # nosec B101
    assert 'Target="CHAT_MODEL"' in xml  # nosec B101
    assert (
        'Target="CHAT_MODEL" Default=""' in xml
        and ":cloud" not in xml.split('<Config Name="Chat Model"')[1].split("\n")[0]
    )  # nosec B101
    assert 'Target="BRAIN_GIT_PUSH_TOKEN"' in xml and 'Mask="true"' in xml  # nosec B101


def test_stay_off_flags_are_not_enabled() -> None:
    blob = _rootfs_blob()
    assert "dream.auto_think" not in blob  # nosec B101
    assert "unified_multimodal" not in blob  # nosec B101
    assert "tokenmax" not in blob  # nosec B101
    assert "reranker.enabled" not in blob  # nosec B101


def test_compose_and_env_example_include_optional_fields() -> None:
    compose = _read("compose.yaml")
    env = _read(".env.example")
    for name in (
        "CHAT_MODEL",
        "DOCTOR_REMEDIATE_MAX_USD",
        "SKILLOPT_ENABLED",
        "NIGHTLY_QUALITY_PROBE",
        "PARSER_PROBE_ENABLED",
    ):
        assert name in compose  # nosec B101
        assert name in env  # nosec B101


def test_retry_service_lifecycle(tmp_path):
    """Exercise the actual service tail with disposable processes and no network."""
    import subprocess  # nosec B404
    import time

    tail = _http().split("# Keep the normal exec path", 1)[1].split("\n", 1)[1]
    assert "timeout -k 2 165 gosu gbrain" in tail  # nosec B101
    for result in ("pass", "timeout", "terminate"):
        work = tmp_path / result
        run = work / "gbrain-aio"
        run.mkdir(parents=True)
        (run / "legacy-retry.json").touch()
        hold = run / "awaiting-import"
        hold.touch()
        # Only replace process providers and the volatile run directory.
        script = r"""
set -eu
log(){ echo "$*" >>events; }
gosu(){
    trap 'touch stopped; exit 0' TERM
    touch started
    while true; do sleep 0.05; done
}
timeout(){
    trap 'touch cancelled; exit 143' TERM
    touch checking
    while ! test -e started; do sleep 0.02; done
    case "$1" in -k) :;; *) exit 1;; esac
    case "$scenario" in
        pass) unlink gbrain-aio/awaiting-import;;
        timeout) exit 124;;
        terminate) while true; do sleep 0.05; done;;
    esac
}
"""
        command = script + f"scenario={result}\n" + tail.replace("/run/", "./")
        with subprocess.Popen(  # nosec B603 - fixed fixture and local service
            ["/bin/bash", "-c", command], cwd=work
        ) as service:
            try:
                target = "checking" if result == "terminate" else "events"
                for _ in range(150):
                    if (work / target).exists() and (work / "started").exists():
                        break
                    time.sleep(0.02)
                assert (work / target).exists()  # nosec B101
                assert (work / "gbrain-aio-clients-ready").exists() == (
                    result == "pass"
                )  # nosec B101
                assert hold.exists() == (result != "pass")  # nosec B101
            finally:
                service.terminate()
                service.wait(timeout=5)
        assert (work / "stopped").exists()  # nosec B101
        if result == "terminate":
            assert (work / "cancelled").exists()  # nosec B101
