# GBrain runtime image pins

The [Dockerfile](../../Dockerfile) uses these three OCI indexes. The
[receipt](production-pins.json) records Docker Hub responses from 19 December 2026. Each row shows the first 12 hexadecimal digits of its SHA-256 digests.

| Stage  | Tag                                                                                       | Index          | Linux AMD64    | Linux ARM64    |
| ------ | ----------------------------------------------------------------------------------------- | -------------- | -------------- | -------------- |
| Bun    | [1.4.5](https://hub.docker.com/v2/repositories/oven/bun/tags/1.4.5)                       | `3aa040e5445e` | `7c8e62d7fb0b` | `ecd90f2f6589` |
| Caddy  | [2.11.9-alpine](https://hub.docker.com/v2/repositories/library/caddy/tags/2.11.9-alpine)  | `003a97808e78` | `fc9cbc100585` | `9ee998103a2b` |
| Debian | [bookworm-slim](https://hub.docker.com/v2/repositories/library/debian/tags/bookworm-slim) | `8fc23199a669` | `89752e4ca018` | `898b9f95fe67` |

AMD64 is the production target. The ARM64 metadata checks guard against
repeating the [original cross-platform Caddy failure](caddy-multiarch-pin.md).
They establish no new ARM64 release or runtime support. Existing ARM64 users
should follow the [upgrade guide](../upgrading.md) before changing any tag.

## Selection

- The [GBrain runtime](https://github.com/garrytan/gbrain/blob/0ea2ef9700f1f7451ae6262267ceeb5c8fba7656/package.json#L285-L287)
  requires **Bun 1.4.4 or later**. [1.4.5](https://bun.com/blog/bun-v1.4.5)
  fixes the [bundled LSQUIC advisory](https://github.com/oven-sh/bun/security/advisories/GHSA-p268-p2w7-qr8x).
  The HTTPS proxy uses HTTP/1.1 and HTTP/2. This advisory alone does not
  establish HTTP/3 exposure. Keep the 1.4 line for this change because
  [Bun 1.5](https://bun.com/blog/bun-v1.5) changes `Bun.serve()` defaults.
- [Caddy 2.11.9](https://github.com/caddyserver/caddy/releases/tag/v2.11.9)
  includes the earlier [upgrade response fix](https://github.com/caddyserver/caddy/security/advisories/GHSA-8qx7-j2v2-x6q5)
  and [2.11.8 hardening](https://github.com/caddyserver/caddy/releases/tag/v2.11.8).
  The wrapper copies the [official binary](https://github.com/caddyserver/caddy-docker/blob/d322e6686bbce5622d98a04c84fadd43b5eb8c58/2.11/alpine/Dockerfile).
  Both platform digests changed from 2.10.2. Test configuration validation,
  preserved certificates, blocked and ready routes, custom HTTPS ports,
  scoped MCP requests and graceful shutdown on the actual image.
- Stay on [Debian Bookworm LTS](https://www.debian.org/releases/bookworm/)
  and PostgreSQL 17. The dated Bookworm build is 2026-12-18. Both Debian
  manifests matched the corresponding source artifacts for
  [AMD64](https://github.com/debuerreotype/docker-debian-artifacts/blob/487d9833dca11a746bb161bf9c7d7277a17c41b3/bookworm/slim/oci/index.json)
  and [ARM64](https://github.com/debuerreotype/docker-debian-artifacts/blob/c6456e3451089a15330de6fa33c75d47fa1ef247/bookworm/slim/oci/index.json).
  The Debian digest does not freeze packages installed later by APT.

## Qualification and refresh

Record actual package versions on each built image and the installed and
available vector extension versions on every restored database.
[PostgreSQL 17.12](https://www.postgresql.org/docs/release/17.12/) identifies
specific older index risks. [pgvector 1.0](https://github.com/pgvector/pgvector/tree/v1.0.0#10)
changes HNSW iterative scans and IVFFlat probe defaults. Compare indexed
and exact results on known documents, check source visibility and measure
filtered retrieval latency. Preserve the original cluster and a full backup.
Stop for review if a database needs repair or an explicit extension migration.
Never automatically rebuild indexes, re-embed pages or change an existing
extension version to make a qualification check pass.

When updating a pin, compare the Hub tag API and registry manifest headers.
Fetch the index and each selected Linux child by digest. Keep the exact
UTF-8 response string in each `body` field. Exclude authorization headers
and tokens. Preserve the [historical receipt](base-image-pins.json).

Run `python -m pytest -q tests/test_base_image_pins.py` offline. The
[checks](../../tests/test_base_image_pins.py) recompute the nine manifest
digests and lengths, verify platform selection and check Dockerfile bindings.
They do not download layers or validate executable behavior. Build once,
confirm each binary and its version, test the frozen Bun dependency install
and run native qualification on the exact candidate before promotion.
