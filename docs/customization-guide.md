# GBrain configuration reference

Use [installation](../README.md) for the published form and [upgrading](upgrading.md) for existing systems. This reference describes [the source template](../gbrain-aio.xml). Check the [catalog](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml) and target image before using newer fields.

## When settings take effect

On a new installation the wrapper passes explicit choices to `gbrain init`. It selects a source with `gbrain sources default` and applies individual settings through `gbrain config set`. On later starts, the saved brain owns those choices. Changing the initial fields in Unraid does not silently rewrite a populated database. Runtime fields such as provider endpoints, keys and schedules still apply at startup.

For a plain folder with existing files, [review the first import](self-sufficient-spec.md#review-a-plain-folder-before-import). Automatic indexing waits for your approval. Confirm the installed image implements these options.

## Field reference

### Values to supply on the published form

| Field                          | Why                                                                 |
| ------------------------------ | ------------------------------------------------------------------- |
| `POSTGRES_PASSWORD`            | Alphanumeric secret                                                 |
| `GBRAIN_LAN_BIND`              | Unraid LAN IP. Feeds the TLS cert SAN and derives the public origin |
| `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` | First `/admin` login, 32+ chars                                     |

### Storage and port

| Target          | New installation                                                                                                                 |
| --------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `/data/aio`     | Map `/mnt/user/appdata/gbrain-aio` and keep `AIO_APPDATA=/data/aio`. Contains `data/postgres`, `gbrain-home` and `caddy`.        |
| `/source/brain` | Map a separate document share, by default `/mnt/user/my-brain`. Use `default` for an empty folder or `brain` for an adopted one. |
| `/session-logs` | Optional read-only input. Limit access to the intended directory.                                                                |
| `3132/tcp`      | HTTPS via Caddy. Match the external URL to the actual host mapping.                                                              |

Existing installs can have split storage and a different document mount. Preserve those mappings. Do not combine a layout change with an image upgrade. [Storage validation](../rootfs/usr/local/lib/aio-layout.sh) can refuse ambiguous or incomplete data. Stop and check the backup if it does.

Newer builds can generate a database password on **fresh** storage with `AIO_GENERATE_SECRETS` and support `/backups` with `AIO_BACKUP_ENABLED`, `AIO_BACKUP_DAILY` and `AIO_BACKUP_WEEKLY`. Follow [backup and recovery](../README.md#backup-and-recovery) only when the released image supports those commands.

### Models on first install

| Field                            | Choice                                                                                                                                                                                                                                                                                 |
| -------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `OLLAMA_BASE_URL`                | Use an endpoint reachable from inside the container. A host URL such as `http://ollama:11434` is normalized to `/v1`. Credentials, query strings and fragments are refused. Verify where the provider sends data.                                                                      |
| `EMBEDDING_MODEL`                | Empty uses `ollama:embeddinggemma`. Choose a supported `provider:model` or `none` for keyword-only mode.                                                                                                                                                                               |
| `EMBEDDING_DIMENSIONS`           | The preset uses 768. Other models use native inference when available. Specify a correct width for custom models. Leave blank with `none`.                                                                                                                                             |
| `SCHEMA_PACK`                    | Empty selects `gbrain-everything`.                                                                                                                                                                                                                                                     |
| `CHAT_PROVIDER` and `CHAT_MODEL` | Supply both for chat and query expansion. Example values are `ollama` and `gemma3:4b` if installed locally. A model value alone is ignored because older forms supplied a cloud model by default. The legacy `together` option redirects to the configured Ollama-compatible endpoint. |

The URL can be supplied later for the Ollama preset. On restart, the first-index service uses the selected source for catch-up. Search by keyword while waiting. Selecting `none` instead asks GBrain to disable embeddings. On the tested PostgreSQL releases this created a 1024-dimensional column. Moving to a 768-dimensional model then needs an explicit migration. Never use forced init to change an existing model.

### Schedules

`AIO_BACKGROUND_TASKS` controls the wrapper's autopilot and dream schedules. Empty keeps them enabled on installations from earlier wrappers and disabled on new installations. Use `true` or `false` to override. Native jobs, the job supervisor, the weekly doctor and first sync are separate. Check provider choices and costs before enabling any model-based work.

| Field                                                                  | Default                                                                                                                      |
| ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `AUTOPILOT_INTERVAL`                                                   | 1800 seconds when enabled                                                                                                    |
| `DREAM_AT`                                                             | 02:00 container time when enabled                                                                                            |
| `DOCTOR_DAY` and `DOCTOR_AT`                                           | Monday at 06:00                                                                                                              |
| `DOCTOR_REMEDIATE_MAX_USD`                                             | Blank runs the exam only.                                                                                                    |
| `BRAIN_GIT_PUSH_URL` and `BRAIN_GIT_PUSH_TOKEN`                        | Off. Review remote access and which files will be committed before using push with autopilot. Keep disabled during recovery. |
| `SKILLOPT_ENABLED`, `NIGHTLY_QUALITY_PROBE` and `PARSER_PROBE_ENABLED` | Empty skips the initial enable flag. Enable explicitly on a new install for the relevant native task.                        |

### Origin, TLS, Tailscale (advanced)

| Field                               | Empty →                                        |
| ----------------------------------- | ---------------------------------------------- |
| `GBRAIN_PUBLIC_URL`                 | `https://<LAN_BIND>:3132` (derived)            |
| `TS_PUBLIC_URL`                     | `auto` when per-container Tailscale is enabled |
| `CERT_EXTRA_DNS` / `CERT_EXTRA_IPS` | base SAN only (+ auto-derived tailnet entries) |

Single-origin rule: one input (`GBRAIN_LAN_BIND`) drives both the cert identity and the OAuth origin. Override `GBRAIN_PUBLIC_URL` only for a custom port, DNS name, reverse proxy, or Tailscale origin.

With per-container Tailscale, verify the authenticated MagicDNS name, certificate names and resulting origin after restart. `TS_PUBLIC_URL=off` keeps the LAN origin.

### Keys (advanced, masked)

Key fields exist **only** for providers whose recipes require keys: `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`, `VOYAGE_API_KEY`. Empty = provider off.

No key field for Ollama (its recipe requires none) or Together (script-managed placeholder in legacy mode). Hosted provider endpoints are hardcoded upstream in the recipe registry; only local endpoints (`OLLAMA_BASE_URL`) are user-fillable.

### Additional settings

`GBRAIN_EXTRA_CONFIG` supplies non-secret, comma-separated initial settings. The wrapper accepts dotted settings under `models`, `dream`, `cycle`, `autopilot`, `agent`, `conversation_parser`, `link_resolution`, `search` and `mcp`, subject to native validation. Credentials, provider URLs, embedding identity, database and source selection stay outside this field. Use the native CLI for later changes. The bundled skills directory is `/opt/gbrain/skills`. To disable publication of either optional MCP feature on first install, set its own gate.

```text
GBRAIN_EXTRA_CONFIG=mcp.publish_skills=false,mcp.publish_advisor=false
```

`GBRAIN_EXTRA_ENV` supplies allowlisted environment-only options on each start. See [the bootstrap allowlist](../rootfs/etc/cont-init.d/01-bootstrap.sh). Check provider needs and costs before enabling image OCR or model fallback. Keep tokens in dedicated masked fields.

### Adding a setting

Update the [source XML](../gbrain-aio.xml), [Compose](../compose.yaml), [example environment](../.env.example), setup code and tests together. Classify it as initial or runtime. Check saved templates and make sure the released image supports it before catalog distribution.

## CI and Publishing

Use [the release checklist](release-checklist.md). Fleet checks on an app PR do not prove registry publication, catalog synchronization or migration on an installed Unraid server.

## Security invariants (do not relax in the XML)

- Postgres listens on 127.0.0.1 inside the container. Never publish 5432.
- Agents never receive `DATABASE_URL`; MCP is the only agent path.
- The only published port is 3132 (HTTPS via Caddy).
- `provider_base_urls` never passes through `GBRAIN_EXTRA_CONFIG`.
