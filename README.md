# gbrain-aio

Run [GBrain](https://github.com/garrytan/gbrain) as one container — a hosted knowledge base **and MCP server** for AI agents. No Postgres setup, no reverse proxy, no worker to manage. Install the [Unraid template](gbrain-aio.xml), set a few values, and it's ready on first boot.

## What this is for

GBrain is a self-hosted second brain. Point an AI agent harness at it and it becomes your persistent memory and knowledge store. **`gbrain-aio` packages GBrain so you can run it as a hosted GBrain MCP server** for agent frameworks like **Hermes Agent, OpenClaw, Codex**, and any harness that speaks MCP. Agents connect to it over HTTPS and get queryable memory — not a raw database.

## The problem it solves

GBrain will not just run. A real deployment needs five things bolted together:

1. **PostgreSQL + pgvector** — all data + vector embeddings live here
2. **A reverse proxy** — the admin UI and MCP endpoint need HTTPS
3. **A job worker** — background maintenance, nightly "dream," weekly doctor
4. **Embedding + chat models** — Ollama for embeddings, plus a chat model
5. **A build** — GBrain has no official Docker image

Wiring those by hand on Unraid is the whole problem. `gbrain-aio` does it for you.

## What you get in this container

**GBrain, running with its full default setup** — the reason you're here:

- **The GBrain HTTP + MCP server** on `127.0.0.1:3131`, fronted by Caddy TLS on `3132`
- **The job supervisor** — runs background work
- **Autopilot** — self-maintenance every 30 min
- **Nightly dream** (02:00) and **weekly doctor** (Monday 06:00)
- **Schema + sources pre-wired** — `gbrain-everything`, your source federated, sync queued

Plus the supporting infrastructure, all in the same container:

- **PostgreSQL 17 + pgvector** — loopback only, never published
- **Caddy TLS** — the public face
- **Embedding support** — `ollama:embeddinggemma` @ 768d

Pinned to official `garrytan/gbrain` releases. Agents connect only through HTTPS — Postgres is never handed to them.

## Embeddings & models

**A local Ollama is required** for embedding — the container indexes every document into vector space and needs `ollama:embeddinggemma` @ 768d to do it. **Only `embeddinggemma` is supported today.**

- **Ollama (required)** — the container uses `ollama:embeddinggemma` @ 768d. Point `OLLAMA_BASE_URL` at your local Ollama (e.g. `http://<lan>:11434`). A GPU is strongly recommended — large brains index and query much faster with GPU-backed embeddings.
- **Chat / expansion models** — add an Anthropic, OpenAI, Gemini, DeepSeek, Groq, or Voyage API key, or route through the same Ollama instance. Leave chat model fields empty to keep defaults.

## First boot does the setup for you

Start empty, and the container:

1. Runs `gbrain init` with `ollama:embeddinggemma` @ 768d
2. Git-inits the brain if it is not a repo
3. Registers and federates your source
4. Writes sync paths and enables the `gbrain-everything` schema
5. Sets model routing for Ollama
6. Enqueues a sync once `/health` is up

No `docker exec` required.

## Install (Unraid, ~3 min)

1. Install the template
2. Keep an existing `POSTGRES_PASSWORD` (alphanumeric) and set `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` (32+ chars)
3. Leave default appdata paths, set your LAN HTTPS origin, Apply
4. Wait for init
5. Open `https://<lan>:3132/admin/`, paste the token, trust the generated CA once

## Requirements

- Unraid (with Community Applications) or any Docker host
- A LAN IP you control
- **Ollama** at `http://<lan>:11434` for embeddings (GPU recommended)

## Not included

- No host PostgreSQL — everything runs inside the container

## Persistence

Back up the brain repo, Postgres data, and Caddy certs under `/mnt/user/appdata/gbrain-aio/` if you care about the instance.

## License

MIT. GBrain under its own upstream license.

## Local diagnostics

Run these commands in an Unraid terminal. Substitute your container name if you changed it.

```bash
docker exec gbrain-aio aio version
docker exec gbrain-aio aio config validate
docker exec gbrain-aio aio doctor
docker exec gbrain-aio aio diagnostics export > gbrain-aio-diagnostics.json
```

The configuration check inspects settings and mount presence. Doctor also checks local listeners. A notice is advisory. An error returns a nonzero status. Use `aio doctor --json` for scripts. A listening port does not prove an end-to-end application request, and Docker volumes can be anonymous. Verify host mappings before recreating a container.

The export includes only fixed check names, outcomes and advice. It omits log contents, credentials, host paths and user files. Review the local JSON before sharing it. The command uploads nothing.

## Internal credentials

The new CA template enables `AIO_GENERATE_SECRETS=true`. On an empty database the container saves a generated password in `.aio-postgres` under the application home. Back up hidden files along with the database and retain your saved settings. Older templates and Compose installations can keep supplying their existing password. An explicit value takes precedence on first boot. If credentials are missing for a populated database or differ from a generated file, restore the original settings and matching backup before restarting. Never share these files.

## Backup and recovery

Save the Unraid template and any external secrets separately. In Advanced View, map a private writable host folder to `/backups`, outside every data directory. The PostgreSQL service needs traversal permission on the mount. Each recovery point is a full, unencrypted copy including sensitive state. Restrict access, monitor free space and keep independent off-host copies. Use trusted recovery points only. Checksums detect corruption but cannot authenticate the author.

Pause application writes and background jobs during the snapshot. PostgreSQL uses a verified physical backup. Other components are copied separately and can differ in time. The backup skips live Unix sockets in the service home and Caddy directories. The services recreate those sockets at startup. Symlinks, other special files, sockets in Brain Path or changing user files can prevent a backup. Check logs, resolve the cause and retry.

```bash
docker exec gbrain-aio aio backup create
docker exec gbrain-aio aio backup list
# Replace POINT with the identifier printed by create
docker exec gbrain-aio aio backup verify POINT
```

To rehearse a restore, add a separate empty writable host folder mapped to `/restore` on an isolated recovery container. Run `docker exec RECOVERY_CONTAINER aio backup restore POINT`. This stages files under `/restore/POINT`. It never switches the live instance. Use the same image version and a fresh isolated instance with separate ports and no external clients. Map `brain` to `/source/brain`. For a consolidated root, place recovered `postgres` under `data/postgres`, `state` under `gbrain-home` and `caddy` under `caddy` in a new directory mapped to `/data/aio`. For split storage keep Appdata Mode unset and map them to `/data/postgres`, `/var/lib/gbrain` and `/config/caddy`. Verify known records, write a test record, restart and read it again. Preserve originals until the recovery has been validated. A prior image alone cannot undo a data migration.

Daily Backups defaults to off. Set `AIO_BACKUP_ENABLED=true` after a successful rehearsal. The service checks hourly after 02:00 UTC and keeps seven backup days and four ISO weeks by default. The newest point in each period counts, and periods can overlap. Manual snapshots are never rotated. Inspect `aio backup list` and the container log regularly.
