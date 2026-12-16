# Tests

The application suite covers lifecycle and policy. See the [release qualification suite](release/README.md) for digest-based replacement, [update guide](../docs/upgrading.md) for user checks and [release checklist](../docs/release-checklist.md) for promotion requirements.

## Layout

- `tests/test_native_setup.py` exercises provider choices, source binding, interruption, recovery and vector coverage. Run `python -m pytest tests/test_*.py` for the local suite. Use the [first-boot verification matrix](../docs/self-sufficient-spec.md#release-verification) for the additional database and container work.

- `tests/test_legacy_storage.py`, `tests/test_credentials.py` and `tests/test_xml_env_contract.py` cover layout checks, credential handling and the XML contract.
- `tests/test_dockerfile_policy.py` — static checks (no Docker). Verifies the
  security invariants in `compose.yaml`, `Dockerfile`, and `rootfs/`: Postgres
  is never published, no agent `DATABASE_URL`, only 3132 is published, the
  cert is reused, the worker is supervised, and the upstream SHA is pinned.
- `tests/integration/test_container_runtime.py` — Docker-backed lifecycle
  tests. Checks include the following behaviors. The container starts, Postgres initializes,
  GBrain starts, Caddy starts, external health works, Postgres is not
  published, persistent data survives restart, required env is enforced,
  the bundled cert is generated and reused, the mounted brain path behaves,
  and the worker does not silently fail.

## Run

Static policy tests (no Docker):

```bash
python -m pytest tests/test_dockerfile_policy.py
```

Docker-backed integration tests (requires Docker + the image build):

```bash
python -m pytest tests/integration -m integration
```

To run against a prebuilt image instead of building:

```bash
AIO_PYTEST_USE_PREBUILT_IMAGE=true python -m pytest tests/integration -m integration
```

## Notes

- Integration tests build the image as `gbrain-aio:pytest` unless
  `AIO_PYTEST_USE_PREBUILT_IMAGE=true` is set.
- The tests use ephemeral Docker volumes and remove the container + volumes
  after each run. Nothing persists.
- `POSTGRES_PASSWORD` and `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` in the test env are
  throwaway alphanumeric values, never real secrets.
