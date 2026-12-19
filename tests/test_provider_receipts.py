"""Exercise the release suite's secret-free, disconnected provider checks."""

import json
from types import SimpleNamespace

import pytest

from tests.release import release_ops as ops

FIXTURE = "AIO_APPDATA=/data/aio\0POSTGRES_DB=gbrain\0"
SAFE = '{"engine":"postgres"}'


def receipt(monkeypatch, env=FIXTURE, config=SAFE):
    def read(name, *args, **kwargs):
        assert name == "fixture" and kwargs == {"check": False}  # nosec B101
        if args == ("printenv", "-0"):
            return env
        assert args == (
            "cat",
            "/data/aio/gbrain-home/.gbrain/config.json",
        )  # nosec B101
        return config

    monkeypatch.setattr(ops, "exec_container", read)
    return ops.paid_model_surface("fixture")


@pytest.mark.parametrize(
    "value", [None, "", "A=B", "missing\0", "A=B\0", FIXTURE + "POSTGRES_DB=other\0"]
)
def test_environment_failure_is_never_clean(monkeypatch, value):
    with pytest.raises(ops.ReleaseChoreographyError):
        receipt(monkeypatch, env=value)


@pytest.mark.parametrize("value", [None, "", "{", "{}", "[]", '{"engine":"pglite"}'])
def test_configuration_failure_is_never_clean(monkeypatch, value):
    with pytest.raises(ops.ReleaseChoreographyError):
        receipt(monkeypatch, config=value)


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost.example.invalid",
        "http://127.0.0.1.example.invalid:5500",
        "https://localhost@public.invalid",
        "http://10.bad.example",
        "https://10.0.0.2:0",
        "https://10.0.0.2:99999",
        "https://10.0.0.2:bad",
        "http://0.0.0.0",
        "http://[::1",
        "https://models.invalid",
        "http://localhost?key=synthetic",
        "http://localhost#synthetic",
        "file:///etc/hosts",
        "https://user:synthetic@localhost",
        "http://[::1]@public.invalid",
    ],
)
def test_no_private_prefix_match_or_url_disclosure(monkeypatch, url):
    state = receipt(
        monkeypatch,
        env=FIXTURE + "OLLAMA_BASE_URL=" + url + "\0",
        config=json.dumps(
            {"engine": "postgres", "provider_base_urls": {"ollama": url}}
        ),
    )
    assert state["ollama_base_url"] == "unverified"  # nosec B101
    assert state["config_flagged_keys"] == [
        "unverified provider endpoint"
    ]  # nosec B101
    assert url not in str(state)  # nosec B101


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434",
        "http://127.0.0.1:11434",
        "http://[::1]",
        "http://192.168.12.76/v1",
        "https://10.12.31.40",
        "http://172.31.0.2",
    ],
)
def test_local_endpoints_classified_in_offline_fixture(monkeypatch, url):
    state = receipt(
        monkeypatch,
        env=FIXTURE + "OLLAMA_BASE_URL=" + url + "\0",
        config=json.dumps(
            {"engine": "postgres", "provider_base_urls": {"ollama": url}}
        ),
    )
    assert state == {
        "provider_env_keys_present": [],
        "ollama_base_url": "private",
        "config_flagged_keys": [],
    }  # nosec B101


@pytest.mark.parametrize(
    "key",
    ["AZURE_OPENAI_API_KEY", "OLLAMA_API_KEY", "TOGETHER_API_KEY", "OTHER_API_KEY"],
)
def test_secret_values_never_enter_receipts(monkeypatch, key):
    marker = "synthetic-not-a-credential"
    info = receipt(
        monkeypatch,
        env=FIXTURE + key + "=\n" + marker + "\0",
        config=json.dumps(
            {
                "engine": "postgres",
                "providers": [{marker: {"apiKey": marker}}],
            }
        ),
    )
    assert (
        info["provider_env_keys_present"] and info["config_flagged_keys"]
    )  # nosec B101
    assert marker not in str(info)  # nosec B101


@pytest.mark.parametrize("fail", [False, True])
def test_fixture_credentials_stay_out_of_arguments_and_errors(monkeypatch, fail):
    marker = "synthetic-fixture"
    env = ops.runtime_env(marker, marker)

    def mock(argv, **kwargs):
        assert marker not in " ".join(argv)  # nosec B101
        if argv[1] == "run":
            for key, value in env.items():
                assert (
                    argv[argv.index(key) - 1] == "-e" and kwargs["env"][key] == value
                )  # nosec B101
            return SimpleNamespace(returncode=int(fail), stdout=marker, stderr=marker)
        assert argv[1] == "inspect"  # nosec B101
        return SimpleNamespace(returncode=0, stdout="none")

    monkeypatch.setattr(ops, "assert_absent", lambda *_: None)
    monkeypatch.setattr(ops.subprocess, "run", mock)
    if fail:
        with pytest.raises(ops.ReleaseChoreographyError) as result:
            ops.boot("test", "fixture", env, {})
        assert marker not in str(result.value)  # nosec B101
    else:
        ops.boot("test", "fixture", env, {})
