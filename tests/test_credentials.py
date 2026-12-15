import re
import subprocess  # nosec B404 - execute the checked-in helper against test fixtures
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "rootfs/usr/local/lib/aio-credentials.sh"


def secret(tmp_path, provided="", key="POSTGRES_PASSWORD"):
    (tmp_path / "cluster").mkdir(exist_ok=True)
    return subprocess.run(  # nosec B603
        [
            "/bin/bash",
            "-euc",
            '. "$1"; aio_secret "./$3" "$2" cluster runtime.env "$3"',
            "_",
            str(LIB),
            provided,
            key,
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=5,
    )


def test_generate_once_and_refuse_conflicts(tmp_path):
    item = secret(tmp_path)
    assert item.returncode == 0  # nosec B101
    assert re.fullmatch("[0-9a-f]{64}", item.stdout)  # nosec B101
    mode = (tmp_path / "POSTGRES_PASSWORD").stat().st_mode
    assert mode & 0o777 == 0o600  # nosec B101
    (tmp_path / "cluster/PG_VERSION").write_text("17")
    assert secret(tmp_path).stdout == item.stdout  # nosec B101
    conflict = secret(tmp_path, "different")
    assert (  # nosec B101
        conflict.returncode
        and "different" not in conflict.stderr
        and item.stdout not in conflict.stderr
    )
    assert secret(tmp_path).stdout == item.stdout  # nosec B101


def test_explicit_and_missing_existing_key(tmp_path):
    assert secret(tmp_path, "previous").stdout == "previous"  # nosec B101
    assert not (tmp_path / "POSTGRES_PASSWORD").exists()  # nosec B101
    (tmp_path / "cluster/PG_VERSION").write_text("17")
    assert secret(tmp_path).returncode == 64  # nosec B101
    assert secret(tmp_path, "previous").stdout == "previous"  # nosec B101


def test_truncated_and_partial_state(tmp_path):
    (tmp_path / "cluster").mkdir()
    (tmp_path / "cluster/.partial").touch()
    assert secret(tmp_path).returncode == 64  # nosec B101
    (tmp_path / "POSTGRES_PASSWORD").touch()
    assert secret(tmp_path).returncode == 64  # nosec B101


def test_recover_previous_signing_key_without_running_shell(tmp_path):
    key = "x" * 128
    (tmp_path / "runtime.env").write_text(
        "AUTH_JWT_SECRET=" + key + "\nOTHER=$(touch unsafe)\n"
    )
    assert secret(tmp_path, key="AUTH_JWT_SECRET").stdout == key  # nosec B101
    assert not (tmp_path / "unsafe").exists()  # nosec B101
