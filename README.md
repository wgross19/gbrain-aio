# gbrain-aio

Run [GBrain](https://github.com/garrytan/gbrain) as a hosted knowledge base and MCP server. One container includes PostgreSQL, Caddy and the background services.

**Existing installation?** Follow [Updating GBrain safely](docs/upgrading.md) first. Preserve the original storage layout, database password, bootstrap token, TLS identity and document share. Keep using your working image until the release covers your starting version. If your saved template includes `SOURCE_NAME` or `/my-brain`, [check the registered source](docs/upgrading.md#early-source-names) before changing any mappings.

**New installation?** Use the [published Community Applications listing](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml). The [source template](gbrain-aio.xml) contains changes that can precede distribution. The published listing currently requires a password.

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

The default embedding setup uses `ollama:embeddinggemma` at 768 dimensions. Provide a reachable Ollama endpoint with that model available. Set `OLLAMA_BASE_URL` for your installation and test it from the container network. A working HTTPS page alone does not demonstrate embeddings or chat.

The advanced fields allow model and provider overrides. Confirm model availability and embedding width before importing data. Changing a populated brain's model or vector width is a separate migration. See the [configuration guide](docs/customization-guide.md).

## First boot does the setup for you

Start empty, and the container:

1. Runs `gbrain init` with `ollama:embeddinggemma` @ 768d
2. Git-inits the brain if it is not a repo
3. Registers and federates your source
4. Writes sync paths and enables the `gbrain-everything` schema
5. Sets model routing for Ollama
6. Enqueues a sync once `/health` is up

No `docker exec` required.

## Install on Unraid

1. In **Apps**, select **gbrain-aio**. Choose a dedicated Appdata Root for `/data/aio` and a separate, backed-up Brain Path at `/source/brain`. Use a new empty folder for a fresh brain.
2. Set an alphanumeric `POSTGRES_PASSWORD` and a private `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` of at least 32 characters. Save both securely. Keep existing values during an upgrade.
3. Set `GBRAIN_LAN_BIND` to the Unraid host's LAN IP, check the HTTPS port (default `3132`) and set the model endpoint. Check that the public URL and certificate match the address you will use.
4. Apply and wait for initialization. Verify the installation's CA certificate before trusting it. Open `https://<server>:<host-port>/admin/` and sign in with the bootstrap token.
5. Add a disposable document, find it again and test your agent's authenticated MCP connection before importing a real collection.

## Requirements

- Unraid (with Community Applications) or any Docker host
- A LAN IP you control
- An embedding provider reachable from the container. The default setup uses Ollama.

## Not included

- No host PostgreSQL — everything runs inside the container

## Persistence

Back up the actual Brain Path separately from the Appdata Root. The default root holds `data/postgres`, `gbrain-home` and `caddy`. Older installations may have separate mounts and a different document target. Keep those mappings and hidden files intact. See [storage and recovery](docs/upgrading.md).

## License

MIT. GBrain under its own upstream license.

## Local diagnostics

The commands below require a build with `aio`. If absent, use container logs and an authenticated read on your existing installation. Check the [upgrade guide](docs/upgrading.md) for the backup procedure on older builds.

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

**The published CA form requires `POSTGRES_PASSWORD`.** Only use generation on a fresh install where the released image and installed template both support `AIO_GENERATE_SECRETS=true`. The [source XML](gbrain-aio.xml) offers this option. When enabled with an empty database and no supplied password, the container saves a generated password in `.aio-postgres` under the application home. Back up hidden files along with the database and retain your saved settings. Older templates and Compose installations can keep supplying their existing password. An explicit value takes precedence on first boot. If credentials are missing for a populated database or differ from a generated file, restore the original settings and matching backup before restarting. Never share these files.

## Backup and recovery

First check whether your image includes `aio backup`. The settings below appear in the newer source template and can be absent from the published listing and existing installations. Use a verified [stopped-container backup](docs/upgrading.md) if your image lacks these commands.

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
