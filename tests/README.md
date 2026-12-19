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
  the worker follows explicit consent and a reviewed plain import reaches the chosen source. The stop test holds a transaction open, checks a read-only copy of the stopped PostgreSQL control data, and confirms only committed changes survive restart.

## Run

Run the static policy checks without Docker.

```bash
python -m pytest tests/test_dockerfile_policy.py
```

### Isolated container tests

Use the [verified daemon contract](release/README.md#contract-strict-fail-fast) and disposable storage. The integration suite includes the slower digest-pair rehearsal. Check the combined budget for all live services, mounted data, databases, models and backup copies before starting. Confirm the backing storage type, free disk and available host memory. Per-container memory limits cannot bound external copies. Use disk-backed volumes and run history cases serially on constrained hosts. Stop early if headroom approaches the agreed limit. Never use installed data, a host app's Docker socket or a real provider key.

Run the container cases with the verified prerequisites in place.

```bash
python -m pytest tests/integration -m integration
```

To use a prebuilt image, load the expected image and run the following command.

```bash
AIO_PYTEST_USE_PREBUILT_IMAGE=true python -m pytest tests/integration -m integration
```

## Notes

- Integration tests build the image as `gbrain-aio:pytest` unless
  `AIO_PYTEST_USE_PREBUILT_IMAGE=true` is set.
- The tests use disposable Docker volumes, including separate backup and restore volumes. Check for leftover labeled fixtures after an interruption and remove only resources created by that run. The local test image and build cache can persist.
- `POSTGRES_PASSWORD` and `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` in the test env are
  freshly generated fixture values. Credentials are passed by environment name. The provider check rejects unavailable readings and records classifications only.
