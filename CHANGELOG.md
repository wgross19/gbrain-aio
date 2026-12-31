# Changelog

All notable changes to this project will be documented in this file.

## v0.60.896.0-aio.1 - 2026-12-31

- **Before clicking Update**, pause automatic updates. Check your image, architecture and storage against the [GBrain upgrade guide](https://github.com/wgross19/gbrain-aio/blob/main/docs/upgrading.md). Stay on your working image if your path is missing or requires assistance.
- **ARM64** users should pin their working image before replacing the container. This release and its `latest` tag are AMD64 only.
- While the original container is available, verify the source IDs, grants and writer reservation. Preserve its parent record before removing the container. Stop if ownership is missing or conflicts.
- Verify a separate restore using the matching old image, PostgreSQL data, entire GBrain home, Caddy identity, credentials and actual document share including hidden files and Git history.
- Keep the original embedding model and dimensions. Treat a model change as a separate migration even when dimensions match.

### gbrain-aio upgrade from v0.60.893.0-aio.1

Updates the bundled application to v0.60.896.0. This includes 2 upstream releases.

### Before updating

- Save your Unraid template and verify a backup of each persistent directory.
- Keep your current paths, ports and credentials. Check the service after updating.
- If recovery is needed, restore the matching data and image together. An older image cannot reverse a database migration.

### Upstream changes

- [v0.60.895.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.895.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Review changed environment variables. Verify email settings. Test data migration and restore before upgrading. Verify port mappings and client URLs. Verify your PostgreSQL backup.
- [v0.60.896.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.896.0) Keep your saved template and compare configuration options. Review changed environment variables. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.

[Selected source](https://github.com/garrytan/gbrain/commit/ac4cc1fa0d138b966bac9da7f0a27e9d7d8327df)

## v0.60.893.0-aio.1 - 2026-12-29

- **Before clicking Update**, pause automatic updates. Check your image, architecture and storage against the [GBrain upgrade guide](https://github.com/wgross19/gbrain-aio/blob/main/docs/upgrading.md). Stay on your working image if your path is missing or requires assistance.
- **ARM64** users should pin their working image before replacing the container. This release and its `latest` tag are AMD64 only.
- While the original container is available, verify the source IDs, grants and writer reservation. Preserve its parent record before removing the container. Stop if ownership is missing or conflicts.
- Verify a separate restore using the matching old image, PostgreSQL data, entire GBrain home, Caddy identity, credentials and actual document share including hidden files and Git history.
- Keep the original embedding model and dimensions. Treat a model change as a separate migration even when dimensions match.

### gbrain-aio upgrade from v0.60.890.0-aio.1

Updates the bundled application to v0.60.893.0. This includes 1 upstream releases.

### Before updating

- Save your Unraid template and verify a backup of each persistent directory.
- Keep your current paths, ports and credentials. Check the service after updating.
- If recovery is needed, restore the matching data and image together. An older image cannot reverse a database migration.

### Upstream changes

- [v0.60.893.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.893.0) Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify port mappings and client URLs. Verify your PostgreSQL backup.

[Selected source](https://github.com/garrytan/gbrain/commit/7a75cc05bfc7e82435feeac5cd20de68948e4ca4)

## v0.60.890.0-aio.1 - 2026-12-27

- **Before clicking Update**, pause automatic updates. Check your image, architecture and storage against the [GBrain upgrade guide](https://github.com/wgross19/gbrain-aio/blob/main/docs/upgrading.md). Stay on your working image if your path is missing or requires assistance.
- **ARM64** users should pin their working image before replacing the container. This release and its `latest` tag are AMD64 only.
- While the original container is available, verify the source IDs, grants and writer reservation. Preserve its parent record before removing the container. Stop if ownership is missing or conflicts.
- Verify a separate restore using the matching old image, PostgreSQL data, entire GBrain home, Caddy identity, credentials and actual document share including hidden files and Git history.
- Keep the original embedding model and dimensions. Treat a model change as a separate migration even when dimensions match.

### gbrain-aio upgrade from v0.60.881.0-aio.1

Updates the bundled application to v0.60.890.0. This includes 4 upstream releases.

### Before updating

- Save your Unraid template and verify a backup of each persistent directory.
- Keep your current paths, ports and credentials. Check the service after updating.
- If recovery is needed, restore the matching data and image together. An older image cannot reverse a database migration.

### Upstream changes

- [v0.60.886.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.886.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Review changed environment variables. Verify email settings. Test data migration and restore before upgrading. Verify port mappings and client URLs. Verify your PostgreSQL backup.
- [v0.60.887.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.887.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Review changed environment variables. Verify email settings. Test data migration and restore before upgrading. Verify port mappings and client URLs. Verify your PostgreSQL backup.
- [v0.60.889.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.889.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.890.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.890.0) Keep your saved template and compare configuration options. Verify your PostgreSQL backup.

[Selected source](https://github.com/garrytan/gbrain/commit/dc67a8c6836fd441179ebedc775574fc519bbb01)

## v0.60.881.0-aio.1 - 2026-12-23

- **Before clicking Update**, pause automatic updates. Check your image, architecture and storage against the [GBrain upgrade guide](https://github.com/wgross19/gbrain-aio/blob/main/docs/upgrading.md). Stay on your working image if your path is missing or requires assistance.
- **ARM64** users should pin their working image before replacing the container. This release and its `latest` tag are AMD64 only. If you already run the last dual-platform manual image, pin `dub19/gbrain-aio:sha-17b447a07dae69a60b79d58376404eccccb03086` or `ghcr.io/wgross19/gbrain-aio:sha-17b447a07dae69a60b79d58376404eccccb03086`. The ARM64 build of `v0.60.607.0-aio.1` cannot serve HTTPS.
- **AMD64 on `v0.60.607.0-aio.1`** requires assisted preparation. Verify a separate cold copy and prepare its PostgreSQL ownership offline before upgrading. Never change ownership in place.
- While the original container is available, verify the source IDs, grants and writer reservation. Preserve its parent record before removing the container. Stop if ownership is missing or conflicts.
- Verify a separate restore using the matching old image, PostgreSQL data, entire GBrain home, Caddy identity, credentials and actual document share including hidden files and Git history.
- Keep the original embedding model and dimensions. Treat a model change as a separate migration even when dimensions match.

### gbrain-aio upgrade from v0.60.764.0-aio.1

Updates the bundled application to v0.60.881.0. This includes 41 upstream releases.

### Before updating

- Save your Unraid template and verify a backup of each persistent directory.
- Keep your current paths, ports and credentials. Check the service after updating.
- If recovery is needed, restore the matching data and image together. An older image cannot reverse a database migration.

### Upstream changes

- [v0.60.765.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.765.0) Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.766.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.766.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Verify email settings. Verify your PostgreSQL backup.
- [v0.60.768.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.768.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup. Check Redis persistence and recovery.
- [v0.60.772.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.772.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.777.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.777.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup. Confirm every data directory maps to durable storage.
- [v0.60.778.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.778.0) Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.781.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.781.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.785.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.785.0) Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.787.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.787.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.789.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.789.0) Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.791.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.791.0) Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.793.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.793.0) Keep your saved template and compare configuration options. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.794.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.794.0) Review the linked breaking changes before updating. Review changed environment variables. Verify your PostgreSQL backup.
- [v0.60.800.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.800.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Review changed environment variables. Verify email settings. Test data migration and restore before upgrading. Verify your PostgreSQL backup. Confirm every data directory maps to durable storage.
- [v0.60.806.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.806.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup. Confirm every data directory maps to durable storage.
- [v0.60.809.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.809.0) Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.816.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.816.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.819.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.819.0) Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.823.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.823.0) Keep your saved template and compare configuration options. Review changed environment variables. Verify your PostgreSQL backup.
- [v0.60.826.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.826.0) Verify existing credentials and API clients. Test data migration and restore before upgrading. Review telemetry configuration. Verify your PostgreSQL backup.
- [v0.60.830.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.830.0) Review the linked breaking changes before updating. Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.831.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.831.0) Review the linked breaking changes before updating. Keep your saved template and compare configuration options. Verify your PostgreSQL backup.
- [v0.60.833.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.833.0) Verify existing credentials and API clients. Review the linked breaking changes before updating. Keep your saved template and compare configuration options. Review changed environment variables. Verify port mappings and client URLs. Verify your PostgreSQL backup.
- [v0.60.837.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.837.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify port mappings and client URLs. Verify your PostgreSQL backup.
- [v0.60.839.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.839.0) Verify your PostgreSQL backup.
- [v0.60.841.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.841.0) Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.843.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.843.0) Verify your PostgreSQL backup.
- [v0.60.844.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.844.0)
- [v0.60.849.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.849.0) Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.851.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.851.0) Review the linked breaking changes before updating. Keep your saved template and compare configuration options. Check container settings and persistent storage. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.853.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.853.0) Verify existing credentials and API clients. Keep your saved template and compare configuration options. Check container settings and persistent storage. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup. Confirm every data directory maps to durable storage.
- [v0.60.855.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.855.0) Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.857.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.857.0) Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.862.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.862.0) Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.865.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.865.0) Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup. Confirm every data directory maps to durable storage.
- [v0.60.868.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.868.0) Keep your saved template and compare configuration options. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.871.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.871.0) Verify existing credentials and API clients. Review the linked breaking changes before updating. Keep your saved template and compare configuration options. Check container settings and persistent storage. Review changed environment variables. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.873.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.873.0) Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup.
- [v0.60.875.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.875.0) Keep your saved template and compare configuration options.
- [v0.60.879.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.879.0) Keep your saved template and compare configuration options. Review changed environment variables. Verify email settings. Verify your PostgreSQL backup.
- [v0.60.881.0](https://github.com/garrytan/gbrain/releases/tag/v0.60.881.0) Keep your saved template and compare configuration options. Test data migration and restore before upgrading. Verify your PostgreSQL backup.

[Selected source](https://github.com/garrytan/gbrain/commit/28a0997f0088a873aaffc1d2b313d2133274f5de)

## v0.60.764.0-aio.1 - 2026-11-23

### Fixes

- Select the native Caddy image on ARM64 (#114)

### Maintenance

- Gitignore .hermes and .worktrees

- Bump gbrain to v0.60.615.0 (#99)

- Bump gbrain to v0.60.626.0 (#100)

- Bump gbrain to v0.60.712.0 (#104)

- Bump gbrain to v0.60.721.0 (#105)

- Bump gbrain to v0.60.725.0 (#106)

- Bump gbrain to v0.60.733.0 (#107)

- Bump gbrain to v0.60.737.0 (#108)

- Bump gbrain to v0.60.740.0 (#109)

- Bump gbrain to v0.60.747.0 (#110)

- Bump gbrain to v0.60.756.0 (#111)

- Bump gbrain to v0.60.764.0 (#115)

### Tests

- Qualify GBrain upgrade writes in fleet integration checks (#112)

- Adopt the fleet-wide required unit suite (#113)

## v0.60.607.0-aio.1 - 2026-11-08

### Features

- Persist source reservation, github basic push auth, and audit defaults

- 4-tier model split defaults in first-boot merge (mimo/beam/glm/deepseek)

### Maintenance

- Bump gbrain to v0.60.583.0 (#96)

- Bump gbrain to v0.60.594.0 (#97)

- Bump gbrain to v0.60.607.0 (#98)

## v0.60.574.0-aio.1 - 2026-11-05

### Fixes

- V0.60 single-root template refresh (#92)

- Pin initdb to UTF8 + source single-root runtime.env in the CLI wrapper (#94)

### Maintenance

- Bump gbrain to v0.60.574.0 (#93)

## v0.60.565.0-aio.1 - 2026-11-04

### Documentation

- Clarify catalog setup guidance (#65)

### Fixes

- Install the s6-overlay tarball for the build arch so arm64 boots

### Maintenance

- Bump gbrain to v0.60.492.0 (#86)

- Bump gbrain to v0.60.528.0 (#87)

- Bump gbrain to v0.60.565.0 (#90)

## v0.60.113.0-aio.1 - 2026-10-08

### Maintenance

- Bump GBrain to v0.60.110.0 and Bun 1.4.2 (#61)

- Bump gbrain to v0.60.113.0 (#63)

## v0.50.0.0-aio.11 - 2026-09-20

### Fixes

- BRAIN_UID default 999 -> 99 (runtime user mismatch)

## v0.50.0.0-aio.10 - 2026-09-20

### Fixes

- Load_runtime sources aio_runtime_env (the real loop root)

### style

- Nosec on multi-line contract asserts

## v0.50.0.0-aio.9 - 2026-09-20

### Fixes

- Aio_home() — AIO_APPDATA must win over the Dockerfile-baked GBRAIN_HOME

### style

- Bracket + nosec on contract additions

- Shfmt variable form in aio_home

## v0.50.0.0-aio.8 - 2026-09-20

### Fixes

- Caddy + postgres run scripts source runtime.env (AIO_APPDATA-derived)

## v0.50.0.0-aio.7 - 2026-09-16

### Documentation

- Reword changelog entry to avoid double-bracket pattern

## v0.50.0.0-aio.6 - 2026-09-16

### Documentation

- Avoid double-bracket wiki-link pattern in changelog heading

## v0.50.0.0-aio.5 - 2026-09-16

### Fixes

- Runtime.env sourcing derives from AIO_APPDATA before GBRAIN_HOME exists

### style

- shell test brackets + SC1090 directives on dynamic runtime.env source

- SC1090 directives on the remaining dynamic sources

## v0.50.0.0-aio.4 - 2026-09-14

### Features

- Option B brain mounting + GBRAIN_EXTRA_ENV passthrough

### style

- Black + nosec on contract test additions

- Prettier spec table + ruff E741 rename

## v0.50.0.0-aio.3 - 2026-09-13

### Features

- Single appdata root (AIO_APPDATA) with auto-created sub-folders

### Fixes

- Bootstrap order — derive paths before creating dirs

- Caddy renders to /etc/caddy/Caddyfile (run script read the unrendered path)

### style

- Nosec B101 on new asserts + trunk fmt

- Shfmt blank-line normalization in bootstrap

## v0.50.0.0-aio.2 - 2026-09-12

### Fixes

- Cert idempotence check matched wrong SAN rendering (IP Address: vs IP:)

- Repin debian base to multi-arch digest (arm64 build broke under qemu)

### Tests

- Accept shfmt's ${VAR-} normalization in the env-scan regex

### style

- Trunk fmt docs + shellcheck fixes; drop dead loop in contract test

- Black formatting on test files

- Nosec annotations for bandit in contract test

- Black reformat contract test

- Nosec B405 on the ET import

- Bandit nosec codes space-separated

## v0.50.0.0-aio.1 - 2026-09-12

### Documentation

- Rewrite README for readability and published-app polish

- Make CA Overview concise (1-line pitch + high-level setup)

- Rewrite spec + customization guide for the trigger model

### Features

- Universal XML-triggered setup + bake v0.50.0.0 prerequisites

### Maintenance

- Bump gbrain to v0.48.2.0 (#34)

- Bump gbrain to v0.48.5.0 (#38)

- Bump gbrain to v0.50.0.0 (#39)

### Tests

- Assert no Hermes wiring in XML, not the bare word

## v0.46.23.0-aio.1 - 2026-08-20

### Features

- Split base image ARGs and add upstream monitor config

### Fixes

- Default mcp.skills_dir to bundled catalog for MCP list_skills

- Point XML to Docker Hub repository to satisfy fleet validation

- Use named volume for brain mount to pass on CI runners

- Correct Docker Hub namespace to dub19

- Make caddy upstream monitor notify-only

### Maintenance

- Optimize app icon to satisfy trunk oxipng gate

- Bump gbrain to v0.46.23.0

### style

- Apply trunk fmt/black formatting to satisfy fleet lint gate

- Suppress intentional lint findings to pass the fleet trunk gate

## v0.46.14.0-aio.2 - 2026-08-18

### Documentation

- Lock self-sufficient gbrain-aio maintain spec

### Features

- Auto-init brain on first boot + document config gotchas

- Self-sufficient first-boot, autopilot, dream, and doctor (#2)

## v0.46.14.0-aio.1 - 2026-08-18

### Documentation

- Add AGENTS.md repository guidance

- Fix AGENTS.md security reference to centralized policy

### Fixes

- Pass aio-fleet validation

- Make Docker-backed integration tests pass against socket-proxy

### Maintenance

- Add App Factory contract files

- Align app manifest with fleet contract

- Align repo name to gbrain-aio

- Rename runtime identifiers to gbrain-aio

- Sync .aio-fleet.yml with fleet integration timeout

- Expose UPSTREAM_VERSION ARG for fleet release tagging

### Other Changes

- Initial gbrain-vanilla-aio image and Compose files

- Include Caddy unit and generalize LAN defaults

- Annotate compose.yaml and .env.example for DockerMan XML translation

- Add lifecycle and policy test suite

## v0.1.0 - 2026-08-17

### Features

- Initial gbrain-aio image and Compose files
- Include Caddy unit and generalize LAN defaults
- Annotate compose.yaml and .env.example for DockerMan XML translation
- Add lifecycle and policy test suite
- Add App Factory contract files (.aio-fleet.yml, gbrain-aio.xml, docs, SECURITY)

<!-- generated by git-cliff -->
