"""Run receipt-writing, timer and service gates with offline fixtures."""

import json
import subprocess  # nosec B404
from pathlib import Path

import pytest

BIN = Path(__file__).resolve().parents[1] / "rootfs/usr/local/bin"


def run_gate(tmp_path, script, **options):
    """Map runtime state to the fixture and fail on the first wait."""
    pause = tmp_path / "sleep"
    pause.write_text("#!/bin/bash\nexit 41\n")
    pause.chmod(0o700)
    return subprocess.run(  # nosec B603
        ["/bin/bash", "-c", script.replace("/run/gbrain-aio", "./runtime")],
        cwd=tmp_path,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", **options},
        check=False,
        timeout=5,
        text=True,
        capture_output=True,
    )


@pytest.mark.parametrize("function", ["wait_background", "wait_scheduled"])
@pytest.mark.parametrize(
    "state",
    [
        "valid",
        "disabled",
        "pending",
        "awaiting-import",
        "broken-import-link",
        "scheduled-link",
        "verified-link",
        "mismatch",
        "source-missing",
        "ready-missing",
        "source-link",
        "ready-link",
        "reserved",
        "multiline",
    ],
)
def test_background_gates_require_matching_verified_source(tmp_path, function, state):
    directory = tmp_path / "runtime"
    directory.mkdir(mode=0o700)
    source = {"reserved": "__all__", "multiline": "first\nsecond"}.get(
        state, "my-brain"
    )
    for marker in ("ready", "source"):
        target = directory / marker
        if state == f"{marker}-missing":
            continue
        if state == f"{marker}-link":
            other = tmp_path / "copy"
            target.symlink_to(other)
            target = other
        if state == "mismatch" and marker == "ready":
            target.write_text("secondary\n")
        else:
            target.write_text(source + "\n")
    if state != "disabled":
        (directory / "scheduled").touch()
    if state != "pending":
        (directory / "verified").touch()
    if state == "awaiting-import":
        (directory / "awaiting-import").touch()
    if state == "broken-import-link":
        (directory / "awaiting-import").symlink_to(tmp_path / "missing")
    if state in ("scheduled-link", "verified-link"):
        marker = directory / state.removesuffix("-link")
        other = tmp_path / "other"
        marker.rename(other)
        marker.symlink_to(other)
    library = (BIN.parent / "lib/gbrain-aio-lib.sh").read_text()
    body = (
        "set -eu\nwait_config() { :; }\n"
        + library[library.index("source_name()") : library.index("source_path()")]
        + library[library.index("wait_background()") :]
        + f"\n{function}\n"
        + 'printf "%s" "${GBRAIN_SOURCE-unset}"\n'
    )
    result = run_gate(tmp_path, body)
    if state != "valid":
        assert result.returncode != 0 and not result.stdout  # nosec B101
    else:
        assert result.returncode == 0, result.stderr  # nosec B101
        expected = source if function == "wait_scheduled" else "unset"
        assert result.stdout == expected  # nosec B101


@pytest.mark.parametrize(
    "state",
    ["valid", "disabled", "no-clients", "pending", "unverified", "link", "broken"],
)
def test_scheduled_backup_preserves_good_copies_during_holds(tmp_path, state):
    directory = tmp_path / "runtime"
    directory.mkdir(mode=0o700)
    if state != "no-clients":
        (tmp_path / "runtime-clients-ready").touch()
    if state == "pending":
        (directory / "awaiting-import").touch()
    if state == "broken":
        (directory / "awaiting-import").symlink_to(tmp_path / "missing")
    if state == "link":
        ready = tmp_path / "other"
        ready.touch()
        (directory / "verified").symlink_to(ready)
    elif state != "unverified":
        (directory / "verified").touch()
    launcher = BIN.parents[2] / "etc/services.d/aio-backup/run"
    script = launcher.read_text()
    command = "/usr/local/bin/aio backup schedule"
    assert script.count(command) == 1  # nosec B101
    result = run_gate(
        tmp_path,
        script.replace(command, 'printf "%s" scheduled'),
        AIO_BACKUP_ENABLED="false" if state == "disabled" else "true",
    )
    if state == "valid":
        assert result.returncode == 0 and result.stdout == "scheduled"  # nosec B101
    else:
        assert result.returncode == 41 and not result.stdout  # nosec B101


@pytest.mark.parametrize("result", ["invalid", "incomplete", "unhealthy", "healthy"])
def test_doctor_reports_are_private_and_preserve_last_good_report(tmp_path, result):
    directory = tmp_path / ".gbrain"
    directory.mkdir(mode=0o700)
    report = directory / "last-doctor.json"
    report.write_bytes(b"old report")
    protected = tmp_path / "unrelated"
    protected.write_bytes(b"unchanged")
    old_temporary = directory / "last-doctor.json.tmp"
    old_temporary.symlink_to(protected)
    fake = tmp_path / "gbrain"
    fake.write_text(
        "#!/bin/bash\n"
        '[[ "$WITH_SERVICE_ACCOUNT" == yes && "$*" == "doctor --json" ]] || exit 33\n'
        'printf "%s" "$REPORT"\n'
        'exit "$VERDICT"\n'
    )
    fake.chmod(0o700)
    body = (
        (BIN / "gbrain-doctor-once")
        .read_text()
        .replace(
            ". /usr/local/lib/gbrain-aio-lib.sh",
            'load_runtime() { :; }\ngbrain_as() { WITH_SERVICE_ACCOUNT=yes "$@"; }',
        )
    )
    program = tmp_path / "exam"
    program.write_text(body)
    output = {
        "invalid": "truncated",
        "incomplete": "{}",
        "unhealthy": '{"status":"unhealthy","checks":[{"status":"fail"}]}',
        "healthy": '{"status":"healthy","checks":[{"status":"ok"}]}',
    }[result]
    process = subprocess.run(  # nosec B603
        ["/bin/bash", str(program), "--exam-only"],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "GBRAIN_HOME": str(tmp_path),
            "REPORT": output,
            "VERDICT": "0" if result == "healthy" else "1",
            "DOCTOR_REMEDIATE_MAX_USD": "5",
        },
    )
    if result in ("invalid", "incomplete"):
        assert process.returncode and report.read_bytes() == b"old report"  # nosec B101
    else:
        assert process.returncode == 0, process.stderr  # nosec B101
        assert json.loads(report.read_bytes()) == json.loads(output)  # nosec B101
        assert report.stat().st_mode & 0o777 == 0o600  # nosec B101
    assert directory.stat().st_mode & 0o777 == 0o700  # nosec B101
    assert protected.read_bytes() == b"unchanged"  # nosec B101
    assert list(directory.glob("last-doctor.json.*")) == [old_temporary]  # nosec B101


def test_first_boot_exam_cannot_request_remediation():
    script = (BIN / "gbrain-first-doctor").read_text()
    assert "gbrain-doctor-once --exam-only" in script  # nosec B101
    for file in ("gbrain-first-doctor", "gbrain-graph-backfill"):
        script = (BIN / file).read_text()
        assert 'gbrain_as install -m 0600 /dev/null "${DONE}"' in script  # nosec B101
        assert 'gbrain_as rm -f -- "${MARKER}"' in script  # nosec B101
        assert "chown" not in script  # nosec B101


@pytest.mark.parametrize(
    "args,expected",
    [
        (["3 days ago"], None),
        (["monday", "3 days ago"], None),
        (["monday", "24:00"], None),
        (["monday", "08:61"], None),
        (["invalid", "01:00"], None),
        (["2:00"], "200"),
        (["02:00"], "200"),
        (["1", "06:00"], "300"),
        (["monday", "06:00"], "300"),
        (["tue", "23:59"], "600"),
        (["00:00"], None),
    ],
)
def test_paid_timers_refuse_unbounded_date_parsing(tmp_path, args, expected):
    # A stub clock avoids delays and platform-specific date syntax.
    clock = tmp_path / "date"
    clock.write_text(
        "#!/bin/bash\n"
        'case "$*" in\n'
        '"+%s") echo 100 ;;\n'
        '"+%A") echo Monday ;;\n'
        '"-d today 2:00 +%s"|"-d today 02:00 +%s") echo 300 ;;\n'
        '"-d today 06:00 +%s"|"-d today 23:59 +%s") echo 400 ;;\n'
        '"-d next tuesday 23:59 +%s") echo 700 ;;\n'
        "*) echo 10 ;;\n"
        "esac\n"
    )
    pause = tmp_path / "sleep"
    pause.write_text('#!/bin/bash\nprintf "%s" "$1"\n')
    for binary in (clock, pause):
        binary.chmod(0o700)
    result = subprocess.run(  # nosec B603
        ["/bin/bash", str(BIN / "gbrain-sleep-until"), *args],
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
        check=False,
        timeout=5,
        text=True,
        capture_output=True,
    )
    if expected is None:
        assert result.returncode == 64 and not result.stdout  # nosec B101
    else:
        assert result.returncode == 0 and result.stdout == expected  # nosec B101


@pytest.mark.parametrize(
    "seconds,expected",
    [
        ("", "1800"),
        ("1", "1"),
        ("00300", "00300"),
        ("1073741", "1073741"),
        ("0", None),
        ("-1", None),
        ("5min", None),
        ("1.5", None),
        ("1073742", None),
        ("999999999999999999999999", None),
    ],
)
def test_autopilot_requires_safe_whole_seconds(tmp_path, seconds, expected):
    launcher = BIN.parents[2] / "etc/services.d/gbrain-autopilot/run"
    script = launcher.read_text().replace(
        ". /usr/local/lib/gbrain-aio-lib.sh",
        "load_runtime() { :; }\nwait_postgres() { :; }\nwait_scheduled() { :; }\n"
        "source_path() { echo /source/brain; }\nlog() { :; }",
    )
    for name in ("gosu", "sleep"):
        fake = tmp_path / name
        fake.write_text('#!/bin/bash\necho "$@"\n')
        fake.chmod(0o700)
    result = subprocess.run(  # nosec B603
        ["/bin/bash", "-c", script],
        cwd=tmp_path,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin", "AUTOPILOT_INTERVAL": seconds},
        check=False,
        timeout=5,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 0, result.stderr  # nosec B101
    if expected is None:
        assert result.stdout.strip() == "infinity"  # nosec B101
    else:
        assert f"--interval {expected} --no-worker" in result.stdout  # nosec B101


@pytest.mark.parametrize("valid", [True, False])
def test_dream_keeps_private_output_out_of_logs(tmp_path, valid):
    script = (
        (BIN / "gbrain-dream-once")
        .read_text()
        .replace(
            ". /usr/local/lib/gbrain-aio-lib.sh",
            "load_runtime() { :; }\nsource_path() { echo /source/brain; }\n"
            'source_name() { [ "$VERIFIED" = yes ] || return 17; echo selected; }\n'
            'gbrain_as() { echo "private fixture" >&2; return 23; }',
        )
    )
    result = subprocess.run(  # nosec B603
        ["/bin/bash", "-c", script],
        cwd=tmp_path,
        env={"PATH": "/usr/bin:/bin", "VERIFIED": "yes" if valid else "no"},
        check=False,
        timeout=5,
        text=True,
        capture_output=True,
    )
    assert result.returncode == (23 if valid else 17)  # nosec B101
    assert "private fixture" not in result.stdout + result.stderr  # nosec B101
