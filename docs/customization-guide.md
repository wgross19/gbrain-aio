# GBrain configuration reference

This guide describes the [source template](../gbrain-aio.xml), [Compose example](../compose.yaml) and [example environment](../.env.example). Check the [catalog template](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml) and the release notes for the image you use. Older releases have different defaults. **Before updating an existing installation, read [Upgrading GBrain](upgrading.md) and verify a separate recovery copy.** Keep the original saved template and credentials private.

## When settings take effect

On a fresh installation GBrain initializes its own database and home. The AIO supplies native setup options and records the selected source. The first import can change documents. Review the folder before accepting it.

On later starts the saved brain retains its model, vector width, source IDs, routing, visibility and grants. Initial setup fields do not rewrite those choices or trigger a full reindex on upgrade. Endpoint addresses, API keys, environment overrides and schedules can still change behavior at the next start. Clearing a template field can leave a saved native choice active.

## Storage and credentials

- Map a private appdata directory to `/data/aio` and keep `AIO_APPDATA=/data/aio` for a new installation. It contains `data/postgres`, `gbrain-home` and `caddy`. The Compose example uses `APPDATA_ROOT` on the host. Preserve the original split mounts or custom path and the saved value or absence of `AIO_APPDATA` on upgrades.
- Map the separate Brain Path to `/source/brain`. Compose calls the host path `BRAIN_PATH`. Keep an existing `/my-brain` mount at its original target. Preserve the writer reservation and hidden ownership records. Stop if you encounter an empty-looking brain, conflicting ownership or ambiguous storage.
- `BRAIN_UID` and `BRAIN_GID` default to 99 and 100. They apply to a new empty document root. The service runs as UID 99 and GID 100. Check its access to existing files and Git metadata without recursively changing ownership.
- The optional `/session-logs` mapping must be read-only. Review the prefilled Unraid host path and remove the mapping if you do not want to expose transcripts to the container. Read-only access still permits a configured tool to read or transmit data.
- Keep `POSTGRES_USER` and `POSTGRES_DB` at `gbrain` on new installations. Preserve existing role and database names. PostgreSQL stays on loopback. Never publish port 5432 or give agents a database URL.
- The older 41-field template requires an alphanumeric `POSTGRES_PASSWORD`. With compatible builds and empty storage, `AIO_GENERATE_SECRETS=true` allows a blank password and stores the generated credential in GBrain home. Keep the original home, private credential files and supplied password on upgrades. Generation cannot recover a lost password.
- Supply a private `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` on every installation. The token needs at least 32 letters, digits, underscores or hyphens. On a new installation, generate one privately with `openssl rand -hex 32`. Keep the existing token on upgrades. Use separate source-scoped MCP credentials for clients.

## First import and existing libraries

A genuinely empty Brain Path gets the native `default` source. A **new** installation with a populated plain folder or a supported Git checkout waits for explicit review before registering `brain` without federation. Make a separate backup, stop other writers and follow the [first import procedure](self-sufficient-spec.md). Review the inventory with `gbrain-first-boot --review-import`. Only after approving that exact inventory should you use `--accept-import` with its SHA-256 digest and restart. If the files change, review again. Native sync can rewrite Markdown and front matter.

Read `.gbrain/aio-status.json` in GBrain home. During `awaiting_import`, HTTPS health can succeed while client routes remain closed. A deferred embedding provider does not prevent document changes after acceptance. Check a known document with a client authorized for the intended source before allowing other writers.

An existing installation may have an unregistered document mount. If the status shows `unregistered_mount` with `graph_pending` set to `true`, the wrapper verified an older internal server with a pending graph update. Access stays within the existing clients' source grants. The external folder remains unclaimed. Automatic maintenance, indexing and backup rotation stay paused. For a pending import or writer recovery, preserve the evidence and follow [the upgrade guide](upgrading.md). Never clear markers, transfer a reservation or run a global sync to bypass a hold.

## Local embeddings and search

For a new installation with local semantic search, run `ollama pull embeddinggemma` on your own Ollama server. Confirm the model runs locally and the service is reachable from the container. No paid provider key is required.

1. Leave `EMBEDDING_MODEL` and `EMBEDDING_DIMENSIONS` blank to select `ollama:embeddinggemma` with 768 dimensions and its native query prefix. Leave `SCHEMA_PACK` blank for `gbrain-everything`.
2. Set `OLLAMA_BASE_URL` to your trusted server, for example `http://ollama:11434` on a shared private network. The wrapper normalizes the URL to end in `/v1`. Keep credentials, query strings and fragments out of the URL. Verify the actual server and model before sending text. A private address alone cannot prove local inference.
3. To defer the default first index, leave the URL blank. When ready, set it and restart. A pending first index can then send the accepted documents to that server. Check the status, vector coverage and semantic retrieval of a known document. If the service fails or returns the wrong width, correct the provider and review the saved identity before retrying.

For intentional keyword-only operation on a new installation, set `EMBEDDING_MODEL=none` and leave the width blank. For another supported model, use its native `provider:model` identifier and verify the exact supported width before importing anything. An authenticated, remote or unrecognized endpoint can require manual verification. The `manual_embeddings` status means the automatic first pass deferred vector work. Native searches, user actions and explicitly enabled jobs still have their own provider routes.

**A change of model requires a separate migration, even at the same width.** Preserve the original provider, model, dimensions and query settings. Verify source-scoped retrieval and restoration before considering a change. The setup fields cannot convert existing vectors. Avoid hidden `GBRAIN_EMBEDDING_MODEL` and `GBRAIN_EMBEDDING_DIMENSIONS` overrides. Fresh setup refuses them. An existing vector store requires matching values.

## Chat, expansion and provider keys

Set both `CHAT_PROVIDER` and `CHAT_MODEL` only if you want to select chat and query expansion during first setup. For example, choose `ollama` and an installed local model name without a provider prefix. Specify your Ollama endpoint. Leave both fields blank to skip the initial choice. Check old saved model names for a cloud suffix before selecting a provider.

The native gateway can resolve models from its own configuration and available keys. Inspect the private home, environment, database settings, model tiers, fallback chain and pending jobs. Check for `GBRAIN_CHAT_MODEL`, `GBRAIN_EXPANSION_MODEL` and `GBRAIN_MODEL` outside the template. Older wrappers could set cloud models, enrichment and fact extraction when an Ollama URL was present. Preserve deliberate choices and check costs before the first request.

Unraid masks `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY` and `VOYAGE_API_KEY`. A populated `GOOGLE_GENERATIVE_AI_API_KEY` takes precedence over the Gemini alias. A Voyage key can let native search rerank results through a paid service. Keep keys out of logs, URLs and extra settings. Masking protects the display only.

Compose also accepts `OLLAMA_API_KEY` and `TOGETHER_API_KEY`. Keyless local Ollama needs neither. Check saved `provider_base_urls` before reusing any credential. Some older installations redirect Together to Ollama. Never send a real Together credential to that endpoint.

## Scheduled work and data retention

`AIO_BACKGROUND_TASKS` defaults to off on both fresh installs and upgrades. Enabling it with `true` starts the worker, autopilot, dream and weekly doctor once setup is ready. The first import, first exam and separately scheduled AIO backups have their own controls.

**Before enabling background work**, verify a cold restore and review every eligible source, private grants, queued jobs, remote Git settings, transcript handling, provider costs and native purge rules. Autopilot can process non-federated sources. A dream cycle for `default` can include global work. A named source on a scheduled command cannot limit every worker job.

- In [upstream v0.60.862.0](https://github.com/garrytan/gbrain/blob/0ea2ef9700f1f7451ae6262267ceeb5c8fba7656/src/core/mcp-request-log-retention.ts), an unset `cycle.purge.mcp_request_log_retention_days` allows the PostgreSQL purge cycle to prune detailed MCP request history after 90 days. In [v0.60.784.0](https://github.com/garrytan/gbrain/blob/fbad92a1cdef8ee36ef45c6d168bfc9d08d18ab5/src/core/mcp-request-log-retention.ts) the unset value disabled pruning. Aggregate counts and designated audit events cannot reconstruct lost details. To keep the details, use `gbrain config set cycle.purge.mcp_request_log_retention_days off` in a private container terminal before running cycles. Unsetting the key restores the version's default.
- Native cycles can also permanently remove expired archived sources and eligible soft-deleted pages. The automatic page window starts at 72 hours and can be extended with `purge.retention_hours`. Review pending deletions separately. The AIO backup counts have no effect on these policies.
- `AUTOPILOT_INTERVAL` defaults to 1800 seconds. Use whole seconds from 1 to 1073741. Native adaptive timing can lengthen the wait. `DREAM_AT` defaults to 02:00. `DOCTOR_DAY` defaults to Monday and accepts weekday names or Monday through Sunday as 1 to 7. `DOCTOR_AT` defaults to 06:00. Check the container's local clock for these tasks.
- Keep `DOCTOR_REMEDIATE_MAX_USD` blank for a weekly exam only. Supplying a numeric estimate limit can authorize paid remediation jobs. The amount does not bound all provider charges.
- Eligible [autopilot runs](https://github.com/garrytan/gbrain/blob/0ea2ef9700f1f7451ae6262267ceeb5c8fba7656/src/commands/autopilot-dispatch.ts#L690-L773) can also process pending work automatically. Review `autopilot.auto_drain.enabled` and its budget before turning on the scheduler.
- On first installation, `SKILLOPT_ENABLED`, `NIGHTLY_QUALITY_PROBE` and `PARSER_PROBE_ENABLED` can set the corresponding native flags to true. Blank or false leaves existing native settings alone. The [native parser probe](https://github.com/garrytan/gbrain/blob/0ea2ef9700f1f7451ae6262267ceeb5c8fba7656/src/core/conversation-parser/nightly-probe.ts#L112-L141) can run under autopilot when `search.mode=tokenmax` even if its own flag is false. Review model availability and budgets before enabling the scheduler.

The wrapper has retired automatic Git staging and pushes. It ignores `BRAIN_GIT_PUSH_URL` and `BRAIN_GIT_PUSH_TOKEN`. Keep a private recovery record, remove obsolete active credentials and publish only reviewed files yourself. Native backup checks can still read remote Git references. Autopilot can pull eligible repositories.

## HTTPS and Tailscale

Supply `GBRAIN_LAN_BIND` as the LAN IPv4 address. Caddy exposes HTTPS on container port 3132. Restrict access on the host. For a custom Unraid host port set `GBRAIN_PUBLIC_URL` to the full external HTTPS origin including the port. Compose uses `GBRAIN_HOST_PORT` to derive the port. Keep the existing OAuth origin and TLS identity on upgrades.

The launcher fixes internal HTTP on `127.0.0.1:3131`. The legacy `GBRAIN_HTTP_BIND` value has no effect on that listener. `GBRAIN_HTTP_PORT` feeds the external origin calculation. Leave both alone when mapping a new host port.

1. An explicit `GBRAIN_PUBLIC_URL` overrides Tailscale discovery. Use an HTTPS origin without a path, query, fragment or credentials.
2. With that field blank, `TS_PUBLIC_URL=off` selects LAN. A complete HTTPS origin sets a specific address. The value `auto` requires the local Tailscale socket, CLI and this device's MagicDNS identity.
3. With both fields blank, discovery starts only if the local socket exists at startup. Otherwise the origin uses LAN. Check the resulting issuer after recreation, especially when Tailscale starts later.

For direct TLS, include any extra DNS names and IP addresses in `CERT_EXTRA_DNS` and `CERT_EXTRA_IPS` as comma-separated lists. An explicit origin alone does not add certificate names. Automatic discovery includes the device's MagicDNS name and its first reported Tailscale address. A proxy terminating TLS must present a trusted certificate for the public name. Verify the saved certificate and CA before trusting them. If an existing certificate lacks a required name, stop and review the original identity.

## Backups

Use a separate private writable share at `/backups`, outside all live storage. Test independent restoration before setting `AIO_BACKUP_ENABLED=true`. The default is false. When enabled and ready, the scheduler checks hourly for the day's recovery point at or after 02:00 UTC. Keep writes quiet during a backup. Each scheduled check compares a temporary startup receipt with the current document directory, active host and writer, source incarnation, permissions and paired reservations. A changed, missing or invalid record, read-only source or active administration lock pauses rotation. Check the original source and storage before restarting. Do not copy a different writer’s marker to clear the warning. A manual point can still preserve material for inspection, including a conflicted writer. A valid archive alone cannot prove that writer is usable. Check for errors and preserve an additional offline copy.

`AIO_BACKUP_DAILY` defaults to 7 distinct backup days and accepts 1 to 365. `AIO_BACKUP_WEEKLY` defaults to 4 ISO weeks and accepts 1 to 104. A daily point can count toward a week. Manual copies stay outside scheduled rotation. Protect the original template, external credentials and the exact previous image separately. Follow [the recovery procedure](upgrading.md).

## Additional settings

`GBRAIN_EXTRA_CONFIG` accepts comma-separated non-secret settings during first setup. Use supported lower-case dotted names under `models`, `dream`, `cycle`, `autopilot`, `agent`, `conversation_parser`, `link_resolution`, `search` or `mcp`. Later assignments can override an earlier toggle. Keep provider URLs, credentials, embedding identity, database routing and source selection outside this field. Use the native CLI for later changes.

For example, a new installation can disable remote publication of skills and advisor tools with the following value.

```text
GBRAIN_EXTRA_CONFIG=mcp.publish_skills=false,mcp.publish_advisor=false
```

`GBRAIN_EXTRA_ENV` accepts one line of comma-separated `KEY=VALUE` pairs at each start. Use a single value without whitespace or commas per key. The [bootstrap allowlist](../rootfs/etc/cont-init.d/01-bootstrap.sh) accepts the following names.

- `GBRAIN_EMBEDDING_MULTIMODAL` and `GBRAIN_EMBEDDING_IMAGE_OCR` accept `true` to enable eligible image processing. Check `GBRAIN_EMBEDDING_MULTIMODAL_MODEL` and `GBRAIN_EMBEDDING_IMAGE_OCR_MODEL` for provider support, privacy and costs separately from text embeddings. Enabling either image feature puts the initial vector catch-up in manual mode, even with local text embeddings. Older native CLIs can still sweep images during a text catch-up. For automatic local text indexing, leave image features off through first setup. Review the separate image provider before enabling them.
- `GBRAIN_SEARCH_EXCLUDE` and `GBRAIN_SOURCE_BOOST` affect retrieval. Enforce private access with grants. From upstream v0.60.785.0, a bare `none` in the boost variable removes built-in ranking boosts.
- `GBRAIN_CHAT_FALLBACK_CHAIN` can route prompts to another provider. Use supported native configuration for a list with multiple entries.
- `GBRAIN_BACKUP_CHECK` and `GBRAIN_BACKUP_CHECK_DAYS` affect native Git recovery checks. The interval defaults to 30 days. The value `GBRAIN_BACKUP_CHECK=0` disables that check independently of AIO backups.
- `GBRAIN_TRAJECTORY_REGRESSION_THRESHOLD` accepts a number strictly between 0 and 1. `GBRAIN_EMBED_CONCURRENCY` tunes embedding workers within the pool limits. `GBRAIN_RETRIEVAL_REFLEX_VOLUNTEER` and `GBRAIN_RETRIEVAL_REFLEX_WINDOW_TURNS` affect context retrieval.
- `GBRAIN_AUTOPILOT_LABEL` is retained for compatibility with native launchd configuration. It has no effect on the container's service schedule.
