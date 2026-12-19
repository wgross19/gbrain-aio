"""Pin the release harness's previous-container-only Git fixture consent."""

import json

import pytest

from tests.release import release_ops as ops
from tests.release.release_contract import build_fixture

RUN_ID = "aio-rel-ee01fe02"
PREVIOUS = RUN_ID + "-previous"
CANDIDATE = RUN_ID + "-candidate"
DIGEST = "f" * 64
HELPER = "/usr/local/bin/gbrain-first-boot"


def rehearsal(monkeypatch, mode, *, change_at=None, **values):
    fixture = build_fixture(RUN_ID)
    files = {"/source/brain/" + p["path"]: p["sha256"] for p in fixture["git_pages"]}
    events = []
    preview = dict(kind="git", files=27, bytes=65536, sha256=DIGEST)
    preview.update(values)

    def execute(name, *args, **kwargs):
        assert name == PREVIOUS  # nosec B101
        if args[:2] == ("sh", "-ec"):
            script = args[-1]
            if "echo legacy" in script:
                return mode
            if "test -f /run/gbrain-aio/awaiting-import" in script:
                events.append("held")
            else:
                assert "test -f /run/gbrain-aio-clients-ready" in script  # nosec B101
                events.append("ready")
        elif args[0] == "sha256sum":
            return "mismatch" if events.count("held") == change_at else files[args[1]]
        elif args == (HELPER, "--review-import"):
            events.append("review")
            return json.dumps(preview)
        elif args == (HELPER, "--accept-import", DIGEST):
            events.append("accept")
        elif args == ("chown", "99:100", "/source"):
            events.append("grant")
        elif args == ("bash", HELPER):
            events.append("legacy")
        else:
            pytest.fail(f"Unexpected Docker command {args}")
        return ""

    def restart(*args, **kwargs):
        assert args == ("restart", "-t", "60", PREVIOUS)  # nosec B101
        events.append("restart")

    def health(name, secrets):
        assert name == PREVIOUS and not secrets  # nosec B101
        events.append("health")

    monkeypatch.setattr(ops, "exec_container", execute)
    monkeypatch.setattr(ops, "d", restart)
    monkeypatch.setattr(ops, "wait_https_health", health)
    return fixture, events


def test_previous_fixture_digest_approval_and_restart(monkeypatch):
    fixture, events = rehearsal(monkeypatch, "review")
    result = ops.seed_previous_git(PREVIOUS, fixture, ())
    assert result == {"mode": "review", "review_sha256": DIGEST}  # nosec B101
    assert events == [  # nosec B101
        "held",
        "review",
        "held",
        "accept",
        "held",
        "restart",
        "health",
        "ready",
    ]


def test_legacy_grant_and_replay_never_touch_replacement(monkeypatch):
    fixture, events = rehearsal(monkeypatch, "legacy")
    with pytest.raises(ops.ReleaseChoreographyError):
        ops.seed_previous_git(CANDIDATE, fixture, ())
    assert events == []  # nosec B101
    result = ops.seed_previous_git(PREVIOUS, fixture, ())
    assert result == {"mode": "legacy"}  # nosec B101
    assert events == ["grant", "legacy"]  # nosec B101


@pytest.mark.parametrize(
    "kwargs",
    [
        {"mode": None},
        {"mode": "unexpected"},
        {"mode": "review", "change_at": 1},
        {"mode": "review", "change_at": 2},
        {"mode": "review", "files": 2},
        {"mode": "review", "bytes": 50},
        {"mode": "review", "kind": "plain"},
        {"mode": "review", "sha256": "invalid"},
    ],
)
def test_rehearsal_refuses_unreviewed_seed(monkeypatch, kwargs):
    fixture, events = rehearsal(monkeypatch, **kwargs)
    with pytest.raises(ops.ReleaseChoreographyError):
        ops.seed_previous_git(PREVIOUS, fixture, ())
    assert not set(events).intersection({"grant", "accept", "restart"})  # nosec B101


@pytest.mark.parametrize(
    "name,legacy", [(PREVIOUS, False), (CANDIDATE, True), (CANDIDATE, False)]
)
def test_missing_page_fails_without_candidate_resync(monkeypatch, name, legacy):
    monkeypatch.setattr(ops, "_page_rows", lambda *_: "0")
    monkeypatch.setattr(
        ops, "gbrain_cli", lambda *_args, **_kwargs: pytest.fail("sync")
    )
    with pytest.raises(ops.ReleaseChoreographyError, match="never registered"):
        ops.wait_page_registered(name, "notes/example", budget=0, legacy_seed=legacy)


def test_legacy_seed_limits_manual_baseline_sync_to_one_attempt(monkeypatch):
    calls = []

    def record(*args, **kwargs):
        calls.append(args)

    monkeypatch.setattr(ops, "_page_rows", lambda *_: "0")
    monkeypatch.setattr(ops, "gbrain_cli", record)
    with pytest.raises(ops.ReleaseChoreographyError, match="never registered"):
        ops.wait_page_registered(PREVIOUS, "notes/example", budget=0, legacy_seed=True)
    assert calls == [  # nosec B101
        (
            PREVIOUS,
            "sync",
            "--source",
            "brain",
            "--no-pull",
            "--no-embed",
            "--no-extract",
        )
    ]
