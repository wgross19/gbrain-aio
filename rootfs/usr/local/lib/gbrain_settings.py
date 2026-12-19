"""First-install options. The running brain owns its settings after setup."""

import json
import os
import re
import sys
from ipaddress import ip_address, ip_network
from pathlib import Path
from urllib.parse import urlsplit

PRESET = "ollama:embeddinggemma"
QUERY_PREFIX = "task: search result | query: "
SKILLS = "/opt/gbrain/skills"
TRUE = {"1", "true", "yes", "on"}


class SetupError(Exception):
    """A diagnostic safe to print without leaking CLI output or credentials."""


def ollama_url(raw):
    base = raw.strip().rstrip("/")
    if not base:
        return ""
    try:
        parts = urlsplit(base)
        valid = parts.hostname and parts.port != 0 and parts.scheme in ("http", "https")
    except ValueError:
        valid = False
    if (
        not valid
        or parts.username is not None
        or parts.query
        or parts.fragment
        or re.search(r"[\s\\]", base)
    ):
        raise SetupError(
            "Check OLLAMA_BASE_URL. Use http(s) without credentials, query or fragment."
        )
    return base if base.endswith("/v1") else base + "/v1"


def automatic_embedding(model, url, env):
    """Limit automatic first-run requests. DNS names are not proof of locality."""
    if (
        not model.startswith("ollama:")
        or not url
        or env.get("OLLAMA_API_KEY")
        # Older native CLIs can sweep images even with --no-images.
        # Treat an explicitly configured image provider as a manual route.
        or env.get("GBRAIN_EMBEDDING_MULTIMODAL") == "true"
        or env.get("GBRAIN_EMBEDDING_IMAGE_OCR") == "true"
        or re.search(r"(?:^|[.:_/-])cloud(?:$|[.:_/-])", model.lower())
        # A native environment file can select different credentials. Do not
        # parse or export them here. Leave that case to the native CLI.
        or (
            env.get("GBRAIN_HOME")
            and os.path.lexists(Path(env["GBRAIN_HOME"]) / ".gbrain/.env")
        )
    ):
        return False
    try:
        host = urlsplit(ollama_url(url)).hostname
    except SetupError:
        return False
    if not host:
        return False
    try:
        address = ip_address(host)
    except ValueError:
        return bool(
            re.fullmatch(r"[a-z][a-z0-9-]*", host)
            or host.endswith((".local", ".lan", ".internal", ".home.arpa"))
        )
    return address.is_loopback or any(
        address in ip_network(cidr)
        for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
    )


def check_together_redirect(env):
    if env.get("TOGETHER_API_KEY") not in (None, "", "ollama"):
        raise SetupError(
            "Do not forward a Together credential to Ollama. "
            "Choose CHAT_PROVIDER=ollama or remove TOGETHER_API_KEY."
        )


def runtime_endpoint(config, env):
    """A saved Together-to-Ollama redirect may still need its dummy gateway key."""
    url = ollama_url(env.get("OLLAMA_BASE_URL", ""))
    together = (config.get("provider_base_urls") or {}).get("together")
    legacy = bool(
        together
        and any(
            str(config.get(k, "")).startswith("together:")
            for k in ("chat_model", "expansion_model")
        )
    )
    enabling = not config and env.get("CHAT_PROVIDER", "").lower() == "together" and url
    if enabling:
        check_together_redirect(env)
    return url, bool(legacy or enabling)


def setting(value, name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._:/@+-]*", value):
        raise SetupError(f"Invalid {name}.")
    return value


def fresh_options(env):
    """Return native init flags and ordinary, non-secret CLI configuration."""
    model = env.get("EMBEDDING_MODEL") or PRESET
    dims = env.get("EMBEDDING_DIMENSIONS") or ""
    pack = setting(env.get("SCHEMA_PACK") or "gbrain-everything", "SCHEMA_PACK")
    args = ["init", "--non-interactive", "--schema-pack", pack]
    # Native init owns the publication defaults. Point the catalog at the
    # bundled skills without enabling additional remote diagnostics.
    flags = {"mcp.skills_dir": SKILLS}
    if model == PRESET and dims and dims != "768":
        raise SetupError(
            "EmbeddingGemma expects 768 dimensions. Check EMBEDDING_DIMENSIONS."
        )
    if model == "none":
        if dims:
            raise SetupError("Leave EMBEDDING_DIMENSIONS empty in keyword-only mode.")
        args.append("--no-embedding")
    else:
        if not re.fullmatch(r"[a-z0-9_-]+:.+", setting(model, "EMBEDDING_MODEL")):
            raise SetupError("Choose provider:model or none for EMBEDDING_MODEL.")
        args += ["--embedding-model", model]
        if model == PRESET:
            dims = dims or "768"
            flags["embedding_query_prefix"] = QUERY_PREFIX
        if dims:
            if not re.fullmatch(r"[1-9][0-9]{0,4}", dims) or int(dims) > 16000:
                raise SetupError("Invalid EMBEDDING_DIMENSIONS.")
            args += ["--embedding-dimensions", dims]
        if not automatic_embedding(model, env.get("OLLAMA_BASE_URL"), env):
            args.append("--skip-embed-check")

    # Older saved XMLs supplied a cloud model even when chat was never selected.
    provider = env.get("CHAT_PROVIDER", "").lower()
    if provider:
        if provider == "together":
            check_together_redirect(env)
        name = setting(env.get("CHAT_MODEL", ""), "CHAT_MODEL")
        if provider in ("ollama", "together") and not env.get("OLLAMA_BASE_URL"):
            raise SetupError("Set OLLAMA_BASE_URL for Ollama or legacy Together chat.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", provider):
            raise SetupError("Invalid CHAT_PROVIDER.")
        choice = provider + ":" + name
        args += ["--chat-model", choice, "--expansion-model", choice]

    for key, target in (
        ("SKILLOPT_ENABLED", "cycle.skillopt.enabled"),
        ("NIGHTLY_QUALITY_PROBE", "autopilot.nightly_quality_probe.enabled"),
        ("PARSER_PROBE_ENABLED", "autopilot.conversation_parser_probe.enabled"),
    ):
        if env.get(key, "").lower() in TRUE:
            flags[target] = "true"
    for pair in re.split(r"[,\n]", env.get("GBRAIN_EXTRA_CONFIG", "")):
        if not pair.strip():
            continue
        key, _, value = map(str.strip, pair.partition("="))
        if (
            not re.fullmatch(
                r"(?:models|dream|cycle|autopilot|agent|conversation_parser|link_resolution|search|mcp)\.[a-z0-9_.]+",
                key,
            )
            or ".." in key
            or re.search(
                r"key|secret|token|password|base_url|__|prototype|constructor", key
            )
            or not value
            or value.startswith("-")
            or len(value) > 1000
        ):
            raise SetupError(
                "Invalid or reserved GBRAIN_EXTRA_CONFIG entry. Use ordinary non-secret settings."
            )
        flags[key] = value
    return args, flags


def first_install_file(cfg, env):
    """Only changes without a native init switch. Never apply this on upgrades."""
    result = cfg.copy()
    provider = env.get("CHAT_PROVIDER", "").lower()
    if not provider:
        # GBrain may pick a chat provider simply because an API key was supplied.
        result.pop("chat_model", None)
        result.pop("expansion_model", None)
    elif provider == "together":
        check_together_redirect(env)
        result["provider_base_urls"] = {
            **cfg.get("provider_base_urls", {}),
            "together": ollama_url(env["OLLAMA_BASE_URL"]),
        }
    return result


if __name__ == "__main__":
    path = Path(sys.argv[1]) / ".gbrain/config.json"
    try:
        if os.path.lexists(path):
            if path.is_symlink() or not path.is_file():
                raise SetupError("Expected the original native config.json file.")
            config = json.loads(path.read_bytes())
            if not isinstance(config, dict) or not config:
                raise SetupError("Check the existing native config.json file.")
        else:
            # This preflight precedes credentials and PostgreSQL creation.
            # A saved brain, however, owns its settings over template defaults.
            fresh_options(os.environ)
            config = {}
        url, legacy = runtime_endpoint(config, os.environ)
        print(int(legacy), url, sep=":")
    except SetupError as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, TypeError, AttributeError):
        sys.exit("Check the existing configuration and OLLAMA_BASE_URL.")
