import subprocess  # nosec B404 - execute the checked-in helper against test fixtures
from pathlib import Path

LIB = Path(__file__).resolve().parents[1] / "rootfs/usr/local/lib/aio-layout.sh"


def run(tmp_path, code):
    return subprocess.run(  # nosec B603
        ["/bin/bash", "-euc", '. "$1"\n' + code, "_", str(LIB)],
        cwd=tmp_path,
        text=True,
        capture_output=True,
        timeout=8,
    )


def test_adopt_never_publishes_partial_copy(tmp_path):
    (tmp_path / "source").mkdir()
    (tmp_path / "source/marker").write_text("original")
    failed = run(tmp_path, "cp() { return 1; }; adopt_tree source dest marker")
    assert failed.returncode != 0  # nosec B101
    assert not (tmp_path / "dest").exists()  # nosec B101
    assert run(tmp_path, "adopt_tree source dest marker").returncode == 0  # nosec B101
    (tmp_path / "dest/marker").write_text("new")
    assert run(tmp_path, "adopt_tree source dest marker").returncode == 0  # nosec B101
    assert (tmp_path / "dest/marker").read_text() == "new"  # nosec B101
    assert (tmp_path / "source/marker").read_text() == "original"  # nosec B101


def test_prior_partial_copy_stops(tmp_path):
    result = run(
        tmp_path,
        "mkdir old new; touch old/marker new/partial; adopt_tree old new marker",
    )
    assert result.returncode != 0  # nosec B101
    assert not (tmp_path / "new/marker").exists()  # nosec B101


def test_select_existing_layout_and_reject_ambiguous_or_damaged(tmp_path):
    select = "select_layout single split"
    assert run(tmp_path, select).stdout == ""  # nosec B101
    pg = tmp_path / "single/data/postgres"
    (pg / "global").mkdir(parents=True)
    (pg / "PG_VERSION").write_text("17")
    assert run(tmp_path, select).returncode != 0  # nosec B101
    (pg / "global/pg_control").write_text("test fixture")
    assert run(tmp_path, select).stdout == "single"  # nosec B101
    (tmp_path / "split").mkdir()
    (tmp_path / "split/PG_VERSION").write_text("17")
    assert run(tmp_path, select).returncode != 0  # nosec B101


def test_refuse_nonempty_invalid_cluster(tmp_path):
    assert (  # nosec B101
        run(tmp_path, "mkdir old; touch old/.partial; validate_cluster old").returncode
        != 0
    )
    assert (  # nosec B101
        run(tmp_path, "echo 16 > old/PG_VERSION; validate_cluster old").returncode != 0
    )
