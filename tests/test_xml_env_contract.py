"""XML <-> bootstrap <-> runtime.env parity contract tests.

The Unraid XML <Config Type="Variable"> surface is the trigger surface.
Every var the setup chain reads must be reachable from the XML, and every
XML variable must be consumed (or passed through) by the chain.

XML parsing here uses stdlib ElementTree on OUR OWN repo file (not untrusted
input), so defusedxml is unnecessary; noted to satisfy the lint rule.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET  # nosec B405 B406 B314  # own repo file, no external entities
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
XML = APP / "gbrain-aio.xml"
BOOTSTRAP = APP / "rootfs/etc/cont-init.d/01-bootstrap.sh"
LIB = APP / "rootfs/usr/local/lib/gbrain-aio-lib.sh"
SERVICES = APP / "rootfs/etc/services.d"


def xml_vars() -> dict[str, bool]:
    tree = ET.parse(XML)  # nosec B406 B314  # own repo file, trusted source
    out: dict[str, bool] = {}
    for el in tree.iter("Config"):
        if el.get("Type") == "Variable":
            out[el.get("Target", "")] = el.get("Required") == "true"
    return out


def _bootstrap_env_reads() -> set[str]:
    s = BOOTSTRAP.read_text()
    return set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}]*)?-?\}", s))


def _runtime_env_keys() -> set[str]:
    return set(
        re.findall(
            r"^\s*runtime ([A-Z][A-Z0-9_]*) ", BOOTSTRAP.read_text(), re.MULTILINE
        )
    )


def _s6_env_reads() -> set[str]:
    reads: set[str] = set()
    for run in SERVICES.rglob("run"):
        s = run.read_text()
        reads |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}]*)?-?\}", s))
    return reads


def test_required_xml_vars_have_no_default() -> None:
    tree = ET.parse(XML)  # nosec B406 B314  # own repo file, trusted source
    for el in tree.iter("Config"):
        if el.get("Required") == "true" and el.get("Type") == "Variable":
            assert not (  # nosec B101 # test assertions
                el.text or ""
            ).strip(), f"required var {el.get('Target')} must have empty default"


def test_bootstrap_required_vars_exposed_in_xml() -> None:
    xml_targets = set(xml_vars())
    for var in ("POSTGRES_PASSWORD", "GBRAIN_LAN_BIND", "GBRAIN_ADMIN_BOOTSTRAP_TOKEN"):
        assert (  # nosec B101
            var in xml_targets
        ), f"{var} must be settable from the XML"  # nosec B101 # test assertions


def test_no_homelab_ip_defaults_in_rootfs() -> None:
    for path in [BOOTSTRAP, *SERVICES.rglob("run"), LIB]:
        s = path.read_text()
        assert (  # nosec B101
            "192.168.1." not in s
        ), f"homelab IP default leaked into {path}"  # nosec B101 # test assertions


def test_every_xml_variable_target_is_consumed_by_chain() -> None:
    chain_reads = set(_bootstrap_env_reads())
    chain_reads |= set(
        re.findall(r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}]*)?-?\}", (LIB.read_text()))
    )
    for run in SERVICES.rglob("run"):
        chain_reads |= set(
            re.findall(r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}]*)?-?\}", run.read_text())
        )
    consumed_by_first_boot = set(
        re.findall(
            r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}]*)?-?\}",
            (APP / "rootfs/usr/local/bin/gbrain-first-boot").read_text(),
        )
    )
    consumed_by_setup = set()
    for helper in LIB.parent.glob("gbrain_*.py"):
        consumed_by_setup |= set(re.findall(r'"([A-Z][A-Z0-9_]+)"', helper.read_text()))
    # Other service helpers also consume XML-triggered variables.
    for helper in (APP / "rootfs/usr/local/bin").iterdir():
        consumed_by_setup |= set(
            re.findall(r"\$\{([A-Z][A-Z0-9_]+)(?::-[^}]*)?-?\}", helper.read_text())
        )
    # Vars the gbrain runtime itself consumes via container env passthrough
    # (sourced by with-contenv, never by a setup script).
    runtime_consumed = {
        "GBRAIN_ADMIN_BOOTSTRAP_TOKEN",
        "POSTGRES_PASSWORD",
        "TOGETHER_API_KEY",
        # Vendor keys are read by the gbrain gateway directly from the
        # container env (with-contenv passthrough), never by setup scripts.
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "OPENROUTER_API_KEY",
        "GEMINI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GROQ_API_KEY",
        "VOYAGE_API_KEY",
    }

    known = chain_reads | consumed_by_first_boot | consumed_by_setup | runtime_consumed
    for target in xml_vars():
        assert (  # nosec B101
            target in known
        ), f"XML var {target} is not consumed by any setup script"  # nosec B101 # test assertions


def test_only_key_required_providers_have_xml_key_fields() -> None:
    tree = ET.parse(XML)  # nosec B406 B314  # own repo file, trusted source
    key_targets = {
        el.get("Target")
        for el in tree.iter("Config")
        if el.get("Type") == "Variable" and "API_KEY" in (el.get("Target") or "")
    }
    assert (  # nosec B101
        "OLLAMA_API_KEY" not in key_targets
    ), "ollama needs no key; do not expose"  # nosec B101 # test assertions
    assert (  # nosec B101
        "TOGETHER_API_KEY" not in key_targets
    ), "together key is script-managed"  # nosec B101 # test assertions
    expected = {
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "DEEPSEEK_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "VOYAGE_API_KEY",
    }
    assert (  # nosec B101
        key_targets == expected
    ), f"key fields mismatch: {key_targets ^ expected}"  # nosec B101 # test assertions


def template_fields() -> dict[str, ET.Element]:
    tree = ET.parse(XML)  # nosec B314  # local checked-in file only
    fields = {}
    for field in tree.iter("Config"):
        target = field.get("Target", "")
        assert target and target not in fields  # nosec B101
        fields[target] = field
    return fields


def test_v2_template_defaults_and_secrets() -> None:
    fields = template_fields()
    assert len(fields) == 47  # nosec B101
    for target, mode in (
        ("/backups", "rw"),
        ("/data/aio", "rw"),
        ("/source/brain", "rw"),
        ("/session-logs", "ro"),
    ):
        field = fields[target]
        assert field.get("Type") == "Path" and field.get("Mode") == mode  # nosec B101
    assert fields["3132"].get("Mode") == "tcp"  # nosec B101
    assert (
        fields["GBRAIN_ADMIN_BOOTSTRAP_TOKEN"].get("Required") == "true"
    )  # nosec B101
    assert fields["POSTGRES_PASSWORD"].get("Required") == "false"  # nosec B101
    assert fields["AIO_GENERATE_SECRETS"].text == "true"  # nosec B101
    assert fields["AIO_BACKUP_ENABLED"].text == "false"  # nosec B101
    for key in (
        "/backups",
        "AIO_BACKGROUND_TASKS",
        "DOCTOR_REMEDIATE_MAX_USD",
        "SKILLOPT_ENABLED",
        "NIGHTLY_QUALITY_PROBE",
        "PARSER_PROBE_ENABLED",
        "OLLAMA_BASE_URL",
        "CHAT_PROVIDER",
        "CHAT_MODEL",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIMENSIONS",
    ):
        assert not fields[key].get("Default") and not fields[key].text  # nosec B101
    for target, field in fields.items():
        if target.endswith(("_PASSWORD", "_TOKEN", "_API_KEY")):
            assert field.get("Mask") == "true"  # nosec B101
            assert not field.get("Default") and not field.text  # nosec B101


def test_legacy_git_fields_remain_masked_and_inert() -> None:
    fields = template_fields()
    for name in ("BRAIN_GIT_PUSH_URL", "BRAIN_GIT_PUSH_TOKEN"):
        field = fields[name]
        assert field.get("Display") == "advanced"  # nosec B101
        assert field.get("Mask") == "true" and not field.get("Default")  # nosec B101
        assert "retired" in field.get("Description", "").lower()  # nosec B101
        assert (
            name in _bootstrap_env_reads() and name not in _runtime_env_keys()
        )  # nosec B101
        for path in (LIB, APP / "rootfs/usr/local/bin/gbrain"):
            assert any(
                line.strip().startswith("unset ") and name in line
                for line in path.read_text().splitlines()
            )  # nosec B101


def test_runtime_env_matches_xml_surface() -> None:
    runtime_keys = _runtime_env_keys()
    xml_targets = set(xml_vars())
    # Every runtime.env key must be an XML var, a fixed internal, or a
    # bootstrap-internal (DATABASE_URL/encoded values, derived tailnet names).
    internal = {
        "DATABASE_URL",
        "GBRAIN_DATABASE_URL",
        "GBRAIN_DIRECT_DATABASE_URL",
        "GBRAIN_SELF_UPGRADE_MODE",
        "GBRAIN_EMBEDDING_MODEL",
        "GBRAIN_EMBEDDING_DIMENSIONS",
        "GBRAIN_SWEEP",
        "GBRAIN_NOTIFIER",
        "GBRAIN_HOME",
        "GBRAIN_HTTP_PORT",
        "GBRAIN_HTTP_BIND",
        "TS_SOCKET",
        "OLLAMA_API_KEY",
        "PGDATA",
        "CERT_DIR",
        "AIO_APPDATA",
        "TOGETHER_API_KEY",
        "TS_DERIVED_DNS_NAME",
        "TS_DERIVED_IP",
    }
    for key in runtime_keys:
        assert (  # nosec B101 # test assertions
            key in xml_targets or key in internal
        ), f"runtime.env key {key} has no XML trigger"


def test_native_settings_reads_all_xml_model_vars() -> None:
    s = (LIB.parent / "gbrain_settings.py").read_text()
    for var in (
        "CHAT_PROVIDER",
        "CHAT_MODEL",
        "EMBEDDING_MODEL",
        "EMBEDDING_DIMENSIONS",
        "SCHEMA_PACK",
        "GBRAIN_EXTRA_CONFIG",
    ):
        assert (  # nosec B101
            f'"{var}"' in s
        ), f"setup does not read {var}"  # nosec B101 # test assertions


def test_s6_scripts_read_schedule_vars() -> None:
    dream = (SERVICES / "gbrain-dream/run").read_text()
    doctor = (SERVICES / "gbrain-doctor/run").read_text()
    autopilot = (SERVICES / "gbrain-autopilot/run").read_text()
    assert "dream_at" in dream and "DREAM_AT" in (  # nosec B101
        LIB.read_text()
    )  # nosec B101 # test assertions
    assert (  # nosec B101
        "doctor_day" in doctor and "doctor_at" in doctor
    )  # nosec B101 # test assertions
    assert "AUTOPILOT_INTERVAL" in autopilot  # nosec B101 # test assertions


def test_first_boot_marks_doctor_and_backfill() -> None:
    s = (LIB.parent / "gbrain_setup.py").read_text()
    assert "need-first-doctor" in s  # nosec B101 # test assertions
    assert "need-graph-backfill" in s  # nosec B101 # test assertions


def test_graph_backfill_is_idempotent_and_source_scoped() -> None:
    s = (APP / "rootfs/usr/local/bin/gbrain-graph-backfill").read_text()
    assert "extract links --source db --source-id" in s  # nosec B101 # test assertions
    assert (  # nosec B101
        "extract timeline --source db --source-id" in s
    )  # nosec B101 # test assertions
    assert "graph-backfill.done" in s  # nosec B101 # test assertions


def test_index_and_doctor_markers_follow_verified_sync() -> None:
    post = (APP / "rootfs/usr/local/bin/gbrain-first-sync-post").read_text()
    assert post.index("gbrain_index.py") < post.index(
        "gbrain-graph-backfill"
    )  # nosec B101
    assert "set -euo pipefail" in post  # nosec B101
    graph = (APP / "rootfs/usr/local/bin/gbrain-graph-backfill").read_text()
    assert '|| log "warn' not in graph  # nosec B101
    assert "source_name" in graph  # nosec B101
    assert "wait_config" in post  # nosec B101


def test_single_appdata_root_field_present() -> None:
    tree = ET.parse(XML)  # nosec B406,B314  # own repo file, trusted source
    targets = {
        el.get("Target") for el in tree.iter("Config") if el.get("Type") == "Path"
    }
    assert "/data/aio" in targets, "single appdata root must be exposed"  # nosec B101
    assert (  # nosec B101
        "/data/postgres" not in targets
        and "/var/lib/gbrain" not in targets
        and "/config/caddy" not in targets
    )  # nosec B101


def test_bootstrap_derives_paths_from_aio_appdata() -> None:
    s = BOOTSTRAP.read_text()
    assert "AIO_APPDATA" in s  # nosec B101
    assert (  # nosec B101
        "POSTGRES_DATA=" in s and "GBRAIN_HOME_DIR=" in s and "CADDY_CERTS=" in s
    )  # nosec B101
    # Changing layouts is an offline recovery operation. Inspect both roots
    # together before touching a persistent directory or generating a secret.
    preflight = s.index("gbrain_storage.py preflight")
    assert "adopt_tree" not in s and "migrating gbrain-home" not in s  # nosec B101
    assert preflight < s.index("if [[ -s ${POSTGRES_DATA}/PG_VERSION ]]")  # nosec B101
    for value in (
        'POSTGRES_DATA="${AIO_APPDATA}/data/postgres"',
        'GBRAIN_HOME_DIR="${AIO_APPDATA}/gbrain-home"',
        'CADDY_CERTS="${AIO_APPDATA}/caddy"',
        'POSTGRES_DATA="/data/postgres"',
        'GBRAIN_HOME_DIR="/var/lib/gbrain"',
        'CADDY_CERTS="/config/caddy"',
    ):
        assert preflight < s.index(value) < s.index("aio_secret ")  # nosec B101


def test_runtime_env_carries_derived_paths() -> None:
    keys = _runtime_env_keys()
    assert {"GBRAIN_HOME", "PGDATA", "CERT_DIR"} <= keys  # nosec B101


def test_catalog_explains_first_install_and_saved_sources() -> None:
    tree = ET.parse(XML)  # nosec B406 B314  # own repo file, trusted source
    overview = tree.findtext("Overview", "").lower()
    assert "first install" in overview and "custom" in overview  # nosec B101
    assert "empty brain path" in overview and "default source" in overview  # nosec B101
    assert "source ids" in overview and "back up" in overview  # nosec B101


def test_dynamic_source_id_and_fixed_mount() -> None:
    lib = LIB.read_text()
    assert "cat /run/gbrain-aio/source" in lib  # nosec B101
    assert "printf 'brain'" not in lib  # nosec B101
    assert "/source/brain" in lib  # nosec B101
    tree = ET.parse(XML)  # nosec B406,B314  # own repo file, trusted source
    targets = {el.get("Target") for el in tree.iter("Config")}
    assert (  # nosec B101
        "SOURCE_NAME" not in targets
    ), "the saved binding determines the ID"  # nosec B101
    # brain path config mounts at the fixed target
    brain = [el for el in tree.iter("Config") if el.get("Name") == "Brain Path"]
    assert brain and brain[0].get("Target") == "/source/brain"  # nosec B101


def test_extra_env_allowlist_enforced_in_bootstrap() -> None:
    s = BOOTSTRAP.read_text()
    assert "GBRAIN_EXTRA_ENV" in s  # nosec B101
    for allowed in (
        "GBRAIN_EMBEDDING_MULTIMODAL",
        "GBRAIN_EMBEDDING_IMAGE_OCR",
        "GBRAIN_SEARCH_EXCLUDE",
        "GBRAIN_RETRIEVAL_REFLEX_VOLUNTEER",
    ):
        assert allowed in s, f"allowlist missing {allowed}"  # nosec B101
    # dangerous gates must NOT be allowlisted
    for banned in (
        "GBRAIN_ALLOW_SHELL_JOBS",
        "GBRAIN_ALLOW_PRIVATE_REMOTES",
        "GBRAIN_ALLOW_UNVERIFIED_REMOTE",
    ):
        banned_line = [
            line for line in s.splitlines() if banned in line and "refused" not in line
        ]
        assert not banned_line, f"{banned} must not be allowlisted"  # nosec B101


def test_derived_paths_prefer_aio_appdata_over_baked_env() -> None:
    """Dockerfile bakes ENV GBRAIN_HOME=/var/lib/gbrain into every process, so any
    ${GBRAIN_HOME:-default} fallback is dead — AIO_APPDATA must win first."""
    lib = LIB.read_text()
    assert "aio_home()" in lib  # nosec B101
    # config_json must derive via aio_home, not a GBRAIN_HOME fallback
    assert "printf '%s' \"$(aio_home)/.gbrain/config.json\"" in lib  # nosec B101


def test_load_runtime_uses_aio_runtime_env() -> None:
    lib = LIB.read_text()
    # load_runtime must source the derived path, not a GBRAIN_HOME fallback
    # (Dockerfile bakes GBRAIN_HOME=/var/lib/gbrain, defeating any fallback).
    body = lib[lib.index("load_runtime() {") : lib.index("source_name()")]
    assert (  # nosec B101
        "aio_runtime_env" in body
    ), "load_runtime must use aio_runtime_env"
    assert (  # nosec B101
        "GBRAIN_HOME:-/var/lib/gbrain" not in body
    ), "baked-env fallback must be gone"
