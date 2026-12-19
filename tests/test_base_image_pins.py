"""Verify the current OCI pins offline and preserve the original Caddy evidence.

AMD64 is the production target. Distinct ARM64 children prevent the original
cross-platform selection error and do not establish ARM64 qualification.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re

import pytest

from tests.conftest import REPO_ROOT

EVIDENCE = REPO_ROOT / "docs/base-images"
CURRENT = EVIDENCE / "production-pins.json"
HISTORICAL = EVIDENCE / "base-image-pins.json"
INDEX = "application/vnd.oci.image.index.v1+json"
MANIFEST = "application/vnd.oci.image.manifest.v1+json"

# The initial multi-platform change retained this exact Caddy 2.10.2 child.
LEGACY_CADDY_AMD64 = (
    "sha256:d8c17a862962def15cde69863a3a463f25a2664942eafd7bdbf050e9c3116b83"
)


def _dockerfile() -> str:
    return (REPO_ROOT / "Dockerfile").read_text()


def _args() -> dict[str, str]:
    args: dict[str, str] = {}
    for line in _dockerfile().split("\nFROM ", 1)[0].splitlines():
        match = re.fullmatch(r"ARG ([A-Z0-9_]+)=(.*)", line.strip())
        if match:
            assert match.group(1) not in args  # nosec B101
            args[match.group(1)] = match.group(2).strip()
    return args


def _receipt() -> dict:
    return json.loads(HISTORICAL.read_text())


def _digest(body: bytes) -> str:
    return "sha256:" + hashlib.sha256(body).hexdigest()


def _read_body(record: dict, expected: str, media_type: str) -> dict:
    body = record["body"].encode()
    assert _digest(body) == record["digest"] == expected  # nosec B101
    assert len(body) == record["size"]  # nosec B101
    parsed = json.loads(body)
    assert parsed["schemaVersion"] == 2  # nosec B101
    assert parsed["mediaType"] == media_type  # nosec B101
    return parsed


def _platforms(index: dict) -> dict[str, dict]:
    selected = {}
    for entry in index["manifests"]:
        platform = entry["platform"]
        arch = platform["architecture"]
        kind = entry.get("annotations", {}).get("vnd.docker.reference.type")
        if kind == "attestation-manifest" or platform["os"] == "unknown":
            assert kind == "attestation-manifest"  # nosec B101
            assert platform["os"] == arch == "unknown"  # nosec B101
            continue
        if platform["os"] != "linux" or arch not in {"amd64", "arm64"}:
            continue
        assert arch not in selected  # nosec B101
        variants = {None, "v8"} if arch == "arm64" else {None}
        assert platform.get("variant") in variants  # nosec B101
        assert entry["mediaType"] == MANIFEST  # nosec B101
        selected[arch] = entry
    assert set(selected) == {"amd64", "arm64"}  # nosec B101
    assert selected["arm64"]["digest"] != selected["amd64"]["digest"]  # nosec B101
    return selected


def test_dockerfile_uses_the_reviewed_indexes() -> None:
    args = _args()
    pins = json.loads(CURRENT.read_bytes())
    assert set(pins) == {"oven/bun", "library/caddy", "library/debian"}  # nosec B101
    bun = pins["oven/bun"]
    caddy = pins["library/caddy"]
    debian = pins["library/debian"]
    assert args["BUN_IMAGE"] == "oven/bun:${BUN_VERSION}"  # nosec B101
    assert args["BUN_VERSION"] == bun["tag"] == "1.4.5"  # nosec B101
    assert args["BUN_DIGEST"] == bun["hub_digest"]  # nosec B101
    assert args["CADDY_IMAGE"] == "caddy:${CADDY_VERSION}-alpine"  # nosec B101
    assert args["CADDY_VERSION"] == "2.11.9"  # nosec B101
    assert caddy["tag"] == args["CADDY_VERSION"] + "-alpine"  # nosec B101
    assert args["CADDY_DIGEST"] == caddy["hub_digest"]  # nosec B101
    assert debian["tag"] == "bookworm-slim"  # nosec B101
    assert (
        args["DEBIAN_IMAGE"] == "debian:bookworm-slim@" + debian["hub_digest"]
    )  # nosec B101
    stages = [line for line in _dockerfile().splitlines() if line.startswith("FROM ")]
    assert stages[-3:] == [
        "FROM ${BUN_IMAGE}@${BUN_DIGEST} AS bun",
        "FROM ${CADDY_IMAGE}@${CADDY_DIGEST} AS caddy",
        "FROM ${DEBIAN_IMAGE}",
    ]  # nosec B101


@pytest.mark.parametrize("repository", ["oven/bun", "library/caddy", "library/debian"])
def test_current_index_and_both_child_bodies(repository: str) -> None:
    pin = json.loads(CURRENT.read_bytes())[repository]
    index = _read_body(pin["index"], pin["hub_digest"], INDEX)
    platforms = _platforms(index)
    assert set(pin["linux"]) == set(platforms)  # nosec B101
    for arch, descriptor in platforms.items():
        record = pin["linux"][arch]
        child = _read_body(record, descriptor["digest"], MANIFEST)
        assert descriptor["size"] == record["size"]  # nosec B101
        config = child["config"]
        assert (
            config["mediaType"] == "application/vnd.oci.image.config.v1+json"
        )  # nosec B101
        assert child["layers"]  # nosec B101
        for component in [config, *child["layers"]]:
            assert re.fullmatch(
                r"sha256:[0-9a-f]{64}", component["digest"]
            )  # nosec B101
            assert component["size"] > 0  # nosec B101
        if repository == "library/debian":
            data = base64.b64decode(config["data"], validate=True)
            assert _digest(data) == config["digest"]  # nosec B101
            assert len(data) == config["size"]  # nosec B101
            assert json.loads(data)["architecture"] == arch  # nosec B101
        if repository == "library/caddy":
            assert descriptor["digest"] != LEGACY_CADDY_AMD64  # nosec B101
            assert (
                child["annotations"]["org.opencontainers.image.version"] == pin["tag"]
            )  # nosec B101


def test_rejects_swapped_or_altered_children() -> None:
    pin = json.loads(CURRENT.read_bytes())["library/caddy"]
    platforms = _platforms(json.loads(pin["index"]["body"]))
    expected = platforms["amd64"]["digest"]
    with pytest.raises(AssertionError):
        _read_body(pin["linux"]["arm64"], expected, MANIFEST)
    changed = pin["linux"]["amd64"]
    changed["body"] += " "
    with pytest.raises(AssertionError):
        _read_body(changed, expected, MANIFEST)


def test_rejects_ambiguous_or_mislabeled_platforms() -> None:
    index = json.loads(json.loads(CURRENT.read_bytes())["oven/bun"]["index"]["body"])
    index["manifests"].append(_platforms(index)["amd64"])
    with pytest.raises(AssertionError):
        _platforms(index)
    index["manifests"].pop()
    _platforms(index)["arm64"]["platform"]["variant"] = "v7"
    with pytest.raises(AssertionError):
        _platforms(index)


def _linux_children(index: dict) -> dict[str, dict]:
    return {
        f"{m['platform']['os']}/{m['platform']['architecture']}"
        + (f"/{m['platform']['variant']}" if m["platform"].get("variant") else ""): m
        for m in index["manifests"]
        if m["platform"].get("os") == "linux"
    }


def test_every_captured_child_manifest_matches_its_digest() -> None:
    """A digest that does not hash its own body is not an immutable pin."""
    indexes = [_receipt()["caddy"]["index"], *_receipt()["other_base_pins"].values()]
    for index in indexes:
        for child in index["manifests"]:
            assert child["manifest_body_sha256"] == child["digest"]  # nosec B101
            assert child["digest_matches_body"] is True  # nosec B101


def test_historical_caddy_index() -> None:
    caddy = _receipt()["caddy"]
    assert caddy["version"] == "2.10.2"  # nosec B101
    assert caddy["index"]["body_sha256"] == (
        "sha256:4c6e91c6ed0e2fa03efd5b44747b625fec79bc9cd06ac5235a779726618e530d"
    )  # nosec B101
    assert caddy["tag"] == "caddy:2.10.2-alpine"  # nosec B101
    assert caddy["index"]["reference"] == "2.10.2-alpine"  # nosec B101
    assert caddy["index"]["is_index"] is True  # nosec B101
    assert (
        caddy["index"]["media_type"] == "application/vnd.oci.image.index.v1+json"
    )  # nosec B101


def test_historical_caddy_amd64_child_matched_the_initial_pin() -> None:
    caddy = _receipt()["caddy"]
    assert caddy["legacy_single_arch_pin"] == LEGACY_CADDY_AMD64  # nosec B101
    amd64 = _linux_children(caddy["index"])["linux/amd64"]
    assert amd64["digest"] == LEGACY_CADDY_AMD64  # nosec B101
    assert amd64["manifest_body_sha256"] == LEGACY_CADDY_AMD64  # nosec B101
    assert (
        amd64["media_type"] == "application/vnd.oci.image.manifest.v1+json"
    )  # nosec B101


def test_caddy_index_selects_a_native_arm64_child() -> None:
    caddy = _receipt()["caddy"]
    children = _linux_children(caddy["index"])
    assert "linux/arm64/v8" in children  # nosec B101
    arm64 = children["linux/arm64/v8"]
    assert arm64["digest"] != children["linux/amd64"]["digest"]  # nosec B101
    assert arm64["platform"]["architecture"] == "arm64"  # nosec B101
    assert arm64["platform"]["variant"] == "v8"  # nosec B101
    # The receipt records the exact digests each build platform will select.
    assert caddy["selected_platforms"] == {
        "linux/amd64": children["linux/amd64"]["digest"],
        "linux/arm64/v8": arm64["digest"],
    }  # nosec B101


def test_no_attestation_manifest_is_selectable_as_a_platform() -> None:
    """buildx attestations are index entries under os=unknown; never a base image."""
    caddy = _receipt()["caddy"]
    for child in caddy["index"]["manifests"]:
        if child["platform"].get("os") == "unknown":
            assert child.get("reference_type") == "attestation-manifest"  # nosec B101
    assert set(caddy["selected_platforms"]) == {
        "linux/amd64",
        "linux/arm64/v8",
    }  # nosec B101


def test_historical_bun_and_debian_indexes() -> None:
    pins = _receipt()["other_base_pins"]
    for repo in ("oven/bun", "library/debian"):
        index = pins[repo]
        assert index["reference"] == index["body_sha256"]  # nosec B101
        assert index["is_index"] is True  # nosec B101
        children = _linux_children(index)
        assert "linux/amd64" in children, repo  # nosec B101
        assert any(k.startswith("linux/arm64") for k in children), repo  # nosec B101
        assert children["linux/amd64"]["digest"] != next(
            c["digest"] for k, c in children.items() if k.startswith("linux/arm64")
        ), repo  # nosec B101


def test_s6_overlay_is_fetched_per_architecture() -> None:
    """s6 is a tarball stage: its arch map must cover native amd64 and arm64."""
    dockerfile = _dockerfile()
    assert 'S6_ARCH="$(dpkg --print-architecture)"' in dockerfile  # nosec B101
    mapping = _receipt()["s6_overlay"]["arch_mapping"]
    for arch, uname in mapping.items():
        assert f"{arch}) S6_UNAME={uname}" in dockerfile  # nosec B101
    assert mapping == {"amd64": "x86_64", "arm64": "aarch64"}  # nosec B101
