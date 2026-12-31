# GBrain AIO maintainer instructions

This repository owns the GBrain wrapper, Dockerfile, rootfs, source XML, application tests and user documentation. [Fleet](https://github.com/wgross19/aio-fleet/blob/main/fleet.yml) owns shared validation, release, upstream and distribution policy. Export [.aio-fleet.yml](.aio-fleet.yml) from Fleet when its inputs change.

## Working on the package

- Keep `UPSTREAM_VERSION` and `GBRAIN_GIT_SHA` verified in the [Dockerfile](Dockerfile). Preserve the [Dockerfile security tests](tests/test_dockerfile_policy.py) and central security policy.
- Preserve document ownership, TLS identity, database credentials and the actual appdata layout. Refuse ambiguous clusters and partial destinations. Never create a replacement writer reservation over existing data. Keep PostgreSQL private and preserve the HTTPS and MCP interface.
- Consider the saved Unraid template an existing user interface. Compare old settings with the [source XML](gbrain-aio.xml) and [catalog XML](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml). Keep names, targets, modes, protocols and secret masking compatible.
- Update the [README](README.md) and [upgrade guide](docs/upgrading.md) together when user behavior changes. Distinguish public images from source builds. Describe any manual steps and recovery limits. Keep credentials, actual templates, data and private logs out of examples and issues.

## Native configuration and compatibility

Keep the [first-boot contract](docs/self-sufficient-spec.md) and [settings](docs/customization-guide.md) aligned with the source XML, Compose, example environment and tests. Use native initialization and settings. Preserve existing source IDs, explicit defaults, grants, visibility, credentials, writer records and embedding identity. Do not infer chat from a provider endpoint. Require explicit background consent on new and existing installations. Preserve the saved model and exact embedding identity. A matching width cannot establish model equivalence.

Keep runtime fixes upstream. The AIO layer owns lifecycle, recovery and checks around supported native operations. Use its native source list, writer, setup, provider, sync and migration commands. Never rewrite user rows to satisfy a gate. Hold a schema transition before native startup if writes, effects, projections or source recovery remain unresolved. Keep both the active runtime receipt and the durable migration marker covered by tests.

Test an empty mount, a populated Git checkout and a plain folder. Keep populated folders byte-identical and unclaimed until the owner accepts the reviewed inventory. Require a new review after a change and exercise restart before and after acceptance. Check original modes and Git history. Hold external client routes and automation during review. A legacy graph-only hold may retain native client access only with the documented matching evidence. Add a second source before the first write. Check delayed Ollama, a failed or mismatched endpoint, intentional keyword-only mode, interrupted setup, legacy source names, missing and conflicting reservations, and a directory copy. Require a known document read and write over scoped MCP before and after recreation. Keep the recovery path available for a fenced writer. Never automatically claim, transfer or reindex an existing library.

## Before merging or publishing

Use signed commits, Conventional Commit titles and pull requests against protected `main`. Follow [the release checklist](docs/release-checklist.md), on the effective Fleet publish platforms. The schema-v1 manifest records historical capability. Current publication targets native Linux AMD64. Preserve ARM64 pins and require a separate decision and native qualification for new ARM64 releases. Check [Fleet's required producer](https://github.com/wgross19/aio-fleet/blob/main/docs/required-checks.md) on the exact PR head. A successful PR does not authorize a registry or catalog update.

Test both consolidated and split storage, the historical document target and all six groups of saved settings. Verify TLS, a known page, authenticated MCP reads and writes, source ownership and embeddings. Exercise interrupted migrations, verify the old image and cold-restore that database, home, TLS and separate document tree independently. Compare grants, queued work, owner metadata, document, edge and vector hashes across container replacement. Reject overlapping backups. Check the native writer at startup and compare the current database binding and both private reservations before scheduled creation, publication and expiry. Keep scheduled inspection read-only. Native writer status can add Git exclude entries. Verify every intended expiration before deletion. Check clean shutdown with an open transaction, an offline PG17 control-file read and a committed-data probe after restart.

Keep formal changelogs release-driven. Let Fleet generate the date-first XML `<Changes>` block. Check `Project`, `Support`, `TemplateURL`, `ReadMe`, `Icon`, `Overview` and `Category` against the released package. Sync the catalog only after the [release requirements](docs/releases.md) are met.

## Code Review Rules

Report concrete regressions introduced by the diff. Point to the changed line, describe the affected scenario and explain the impact. Distinguish repository evidence from live Unraid testing.

- Flag paths that claim, rewrite or reindex a populated mount before the owner accepts its current inventory. Preserve source IDs, grants and writer identity across restart and restore. Changed inventories require fresh consent.
- Flag migrations that resume writes before source recovery, pending effects and migration markers agree. Preserve a recoverable pre-migration copy. Changing the image tag alone cannot restore a changed schema.
- Check that saved XML settings and provider choices survive recreation. Equal vector width cannot establish embedding identity. Flag silent model substitution, unintended background processing or newly exposed MCP access.
