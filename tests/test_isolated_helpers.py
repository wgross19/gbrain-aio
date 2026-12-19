"""Inspect synthetic Docker argv without contacting a daemon."""

from types import SimpleNamespace

import pytest

from tests import helpers
from tests.integration import test_container_runtime as integration


@pytest.mark.parametrize("https", [False, True])
def test_runtime_uses_isolated_network_and_ephemeral_credentials(monkeypatch, https):
    calls = []

    def capture(argv, **kwargs):
        calls.append((argv, kwargs))
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(helpers, "run_command", capture)
    runtime = helpers.DockerRuntime("test-only")
    with runtime.container(test_https_binding=https) as item:
        command, options = calls[-1]
        assert command[:2] == ["docker", "run"]  # nosec B101
        assert command[command.index("--network") + 1] == item.network  # nosec B101
        if https:
            assert command[command.index("-p") + 1] == "127.0.0.1::3132"  # nosec B101
            assert ["docker", "network", "create", "--internal", item.network] in [
                args for args, _ in calls
            ]  # nosec B101
        else:
            assert item.network == "none" and "-p" not in command  # nosec B101
        secret_values = options["env"]
        for key in ("POSTGRES_PASSWORD", "GBRAIN_ADMIN_BOOTSTRAP_TOKEN"):
            assert (
                secret_values[key] and secret_values[key] != helpers.base_env()[key]
            )  # nosec B101
            assert secret_values[key] not in " ".join(command)  # nosec B101
            assert command[command.index(key) - 1] == "-e"  # nosec B101
    if https:
        assert ["docker", "network", "rm", item.network] in [
            args for args, _ in calls
        ]  # nosec B101
    assert ["docker", "rm", "-fv", item.name] in [
        args for args, _ in calls
    ]  # nosec B101


@pytest.mark.parametrize("unsafe", [False, True])
def test_peer_requires_the_fixture_public_ca(monkeypatch, unsafe):
    from contextlib import nullcontext

    ca = "-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----"
    supplied = ca + ("\n-----BEGIN PRIVATE KEY-----" if unsafe else "")
    peer = SimpleNamespace(
        network="internal-only",
        name="test-fixture",
        wait_for_https=lambda: None,
        read_text=lambda _: supplied,
    )
    runtime = SimpleNamespace(
        image_tag="test-only",
        container=lambda **kwargs: nullcontext(peer),
    )

    def capture(argv, **kwargs):
        assert not unsafe and kwargs["input_text"] == ca  # nosec B101
        assert argv[argv.index("--network") + 1] == peer.network  # nosec B101
        assert "127.0.0.1:3132:test-fixture:3132" in argv  # nosec B101
        assert "--cacert /trust/ca.pem" in " ".join(argv)  # nosec B101
        assert "-k" not in " ".join(argv)  # nosec B101
        return SimpleNamespace(stdout='{"status":"ok"}', returncode=0)

    monkeypatch.setattr(integration, "run_command", capture)
    if unsafe:
        with pytest.raises(pytest.fail.Exception, match="Invalid public CA"):
            integration.test_external_health_endpoint(runtime)
    else:
        integration.test_external_health_endpoint(runtime)


@pytest.mark.parametrize("fail_at", [0, 3, 5])
def test_recovery_uses_separate_storage_and_releases_partial_allocations(
    monkeypatch, fail_at
):
    calls = []
    volumes = []

    def capture(argv, **kwargs):
        calls.append(argv)
        if argv[:3] == ["docker", "volume", "create"]:
            if fail_at == len(volumes) + 1:
                raise RuntimeError("fixture allocation failed")
            volumes.append(argv[-1])
        return SimpleNamespace(stdout="", returncode=0)

    monkeypatch.setattr(helpers, "run_command", capture)
    runtime = helpers.DockerRuntime("synthetic")
    if fail_at:
        with pytest.raises(RuntimeError, match="allocation failed"):
            with runtime.container(recovery=True):
                pytest.fail("Incomplete recovery fixture started")
    else:
        with runtime.container(recovery=True) as item:
            command = calls[-1]
            assert "--tmpfs" not in command  # nosec B101
            assert len(set(volumes)) == 5  # nosec B101
            assert volumes[3] + ":/backups" in command  # nosec B101
            assert volumes[4] + ":/restore" in command  # nosec B101
            item.restart()
            assert calls[-1] == [
                "docker",
                "restart",
                "--time",
                "90",
                item.name,
            ]  # nosec B101
        assert ["docker", "stop", "--time", "90", item.name] in calls  # nosec B101
    assert [
        cmd[-1] for cmd in calls if cmd[:3] == ["docker", "volume", "rm"]
    ] == volumes[
        ::-1
    ]  # nosec B101
