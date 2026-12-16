# GBrain configuration reference

Use [installation](../README.md) for the published form and [upgrading](upgrading.md) for existing systems. This reference describes [the source template](../gbrain-aio.xml). Check the [catalog](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml) and target image before using newer fields.

## The trigger model

```text
XML <Config>  →  container env  →  01-bootstrap.sh  →  runtime.env
                                        │
                                        ├─→ gbrain-merge-file-config → config.json (file plane)
                                        └─→ s6 services (schedules, serve flags)
```

Precedence: explicit XML/env value > existing brain `config.json` > script default. Empty optional field = default behavior.

## Field reference

### Values to supply on the published form

| Field                          | Why                                                                 |
| ------------------------------ | ------------------------------------------------------------------- |
| `POSTGRES_PASSWORD`            | Alphanumeric secret                                                 |
| `GBRAIN_LAN_BIND`              | Unraid LAN IP. Feeds the TLS cert SAN and derives the public origin |
| `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` | First `/admin` login, 32+ chars                                     |

### Storage and port

| Target          | New installation                                                                                                          |
| --------------- | ------------------------------------------------------------------------------------------------------------------------- |
| `/data/aio`     | Map `/mnt/user/appdata/gbrain-aio` and keep `AIO_APPDATA=/data/aio`. Contains `data/postgres`, `gbrain-home` and `caddy`. |
| `/source/brain` | Map a separate document share, by default `/mnt/user/my-brain`. The source ID is `brain`.                                 |
| `/session-logs` | Optional read-only input. Limit access to the intended directory.                                                         |
| `3132/tcp`      | HTTPS via Caddy. Match the external URL to the actual host mapping.                                                       |

Existing installs can have split storage and a different document mount. Preserve those mappings. Do not combine a layout change with an image upgrade. [Storage validation](../rootfs/usr/local/lib/aio-layout.sh) can refuse ambiguous or incomplete data. Stop and check the backup if it does.

Newer builds can generate a database password on **fresh** storage with `AIO_GENERATE_SECRETS` and support `/backups` with `AIO_BACKUP_ENABLED`, `AIO_BACKUP_DAILY` and `AIO_BACKUP_WEEKLY`. Follow [backup and recovery](../README.md#backup-and-recovery) only when the released image supports those commands.

### Models

| Field                  | Empty →                                | Set →                                           |
| ---------------------- | -------------------------------------- | ----------------------------------------------- |
| `EMBEDDING_MODEL`      | `ollama:embeddinggemma`                | any `provider:model` supported by `gbrain init` |
| `EMBEDDING_DIMENSIONS` | `768`                                  | must match the model's native width             |
| `SCHEMA_PACK`          | `gbrain-everything`                    | any schema pack id                              |
| `CHAT_PROVIDER`        | `ollama` when Ollama Base URL is set   | `together` = legacy redirect mode               |
| `CHAT_MODEL`           | `deepseek-v4-flash:cloud`              | any model your Ollama serves                    |
| `OLLAMA_BASE_URL`      | local Ollama off (keyword search only) | e.g. `http://<host>:11434/v1`                   |

### Schedules (advanced, empty = baked defaults)

| Field                      | Empty →                                              |
| -------------------------- | ---------------------------------------------------- |
| `AUTOPILOT_INTERVAL`       | 1800 seconds (upstream default is 300; ours is 1800) |
| `DREAM_AT`                 | 02:00 local                                          |
| `DOCTOR_DAY` / `DOCTOR_AT` | monday / 06:00                                       |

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

### Universal passthrough

`GBRAIN_EXTRA_CONFIG` — comma-separated `key=value` pairs for **any** gbrain config key. Applied after built-in defaults; explicit entries win. `provider_base_urls` is refused (mount safety).

Worked examples:

```text
# Pin the dream drift judge to the local model (removes the Anthropic requirement)
GBRAIN_EXTRA_CONFIG=models.drift=ollama:deepseek-v4-flash:cloud

# Enable image OCR on import
GBRAIN_EXTRA_CONFIG=GBRAIN_EMBEDDING_IMAGE_OCR=true
```

After adding an expansion-capable key, optionally switch search mode:

```text
GBRAIN_EXTRA_CONFIG=search.mode=tokenmax
```

### First-boot behavior: fresh vs preexisting repos

The XML brain path decides everything at first boot:

- **Fresh/empty folder:** the chain git-inits it, registers the source, syncs, and runs the one-time graph backfill (no-op on an empty graph — auto-link populates as pages are written).
- **Preexisting repo (existing share):** same chain, plus the idempotent backfill (`extract links --source db`, `extract timeline --source db`) runs **after the first sync completes**, populating `links` + `timeline_entries` per upstream docs Step 4.5. No manual exec.
- **Existing install (config.json present):** init, markers, and one-shots are skipped entirely; only source re-registration/federation is checked.

Look in `gbrain-home/.gbrain/` under the consolidated root or `/var/lib/gbrain/.gbrain/` in a split container for `first-doctor.done`, `graph-backfill.done`, `last-doctor.json` (also written by the weekly doctor).

## Files You Will Almost Always Touch

- `Dockerfile` (upstream pin + Bun/base ARGs)
- `gbrain-aio.xml` (trigger surface)
- `rootfs/etc/cont-init.d/01-bootstrap.sh` (derivation + runtime.env)
- `rootfs/usr/local/bin/gbrain-merge-file-config` (config.json writer)
- `rootfs/etc/services.d/*/run` (s6 services)
- `tests/test_xml_env_contract.py` (parity contract — extend when adding a field)

## Adding a new trigger field (checklist)

1. Read it in `01-bootstrap.sh` with a generic default; add it to the `runtime.env` heredoc.
2. Consume it in the merge engine (config key) or the relevant s6 script (schedule/flag).
3. Add the XML `<Config Type="Variable">` entry (advanced unless first-boot-critical).
4. Add it to compose.yaml's environment map.
5. The contract test fails if any layer is missed — run `pytest tests/test_xml_env_contract.py`.

## CI and Publishing

Use [the release checklist](release-checklist.md). Fleet checks on an app PR do not prove registry publication, catalog synchronization or migration on an installed Unraid server.

## Security invariants (do not relax in the XML)

- Postgres listens on 127.0.0.1 inside the container. Never publish 5432.
- Agents never receive `DATABASE_URL`; MCP is the only agent path.
- The only published port is 3132 (HTTPS via Caddy).
- `provider_base_urls` never passes through `GBRAIN_EXTRA_CONFIG`.
