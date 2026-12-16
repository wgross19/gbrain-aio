# gbrain-aio

Run [GBrain](https://github.com/garrytan/gbrain) as a hosted knowledge base and MCP server. One container includes PostgreSQL, Caddy and the background services.

**Existing installation?** Follow [Updating GBrain safely](docs/upgrading.md) first. Preserve the original storage layout, database password, bootstrap token, TLS identity and document share. Keep using your working image until the release covers your starting version. If your saved template includes `SOURCE_NAME` or `/my-brain`, [check the registered source](docs/upgrading.md#early-source-names) before changing any mappings.

**New installation?** Use the [published Community Applications listing](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml). The [source template](gbrain-aio.xml) contains changes that can precede distribution. The published listing currently requires a password.

## What this is for

GBrain is a self-hosted second brain. Point an AI agent harness at it and it becomes your persistent memory and knowledge store. **`gbrain-aio` packages GBrain so you can run it as a hosted GBrain MCP server** for agent frameworks like **Hermes Agent, OpenClaw, Codex**, and any harness that speaks MCP. Agents connect to it over HTTPS and get queryable memory — not a raw database.

## What runs in the container

Caddy serves the admin page and MCP over HTTPS on port 3132. GBrain listens on loopback at 3131. PostgreSQL 17 and pgvector stay inside the container. Use scoped MCP credentials for agents. Never share the database URL with them.

## Local embeddings in the next release

**These changes are in the source build. Check the [released image](https://github.com/wgross19/gbrain-aio/releases) and [catalog](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml) before using them.** Earlier builds may select cloud chat models when you supply only an Ollama URL. On an existing brain, check your saved routing before connecting a provider.

1. On the Ollama server, run `ollama pull embeddinggemma`. Verify it serves the model locally.
2. In **Ollama Base URL**, enter an address reachable from the container, such as `http://ollama:11434/v1` on a shared Docker network. Leave both model fields for chat blank. The embedding preset is `ollama:embeddinggemma` at 768 dimensions.
3. To connect later, leave the URL blank at first. Supply the URL and restart when ready to send the selected library there. The first index checks for missing vectors. For intentional keyword-only use, choose `none` under **Embedding Model** at first install. Switching a keyword-only database to a different vector width requires a migration.
4. Check `gbrain-home/.gbrain/aio-status.json` under Appdata Root and retrieve a known document through the intended client. HTTP health alone says nothing about embedding coverage.

See the [settings guide](docs/customization-guide.md) for alternate models, independent chat and background tasks, and [first-index states](docs/self-sufficient-spec.md#checking-first-index-progress).

## Which source receives my documents?

| Starting point in this build                 | First setup                                                                                                                                                                                                           |
| -------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| New empty Brain Path                         | GBrain creates the native `default` source there, initializes Git and selects it for writes.                                                                                                                          |
| Tracked Git repository on a new installation | Back it up first. GBrain registers `brain` outside federated search, selects it for writes and starts indexing. Grant access explicitly.                                                                              |
| Populated plain folder on a new installation | The same named source is registered, but automatic indexing waits. [Review and accept the first import](docs/self-sufficient-spec.md#review-a-plain-folder-before-import) before allowing GBrain to rewrite Markdown. |
| Existing GBrain database and home            | The wrapper resolves the registered mount. It preserves the actual ID, user-selected default, access and embedding configuration. [Check the writer before replacing a container](docs/upgrading.md).                 |

The host folder name can differ from the source ID. A second source does not change the destination selected by initial setup. The wrapper leaves later choices to you.

## Install on Unraid

1. In **Apps**, select **gbrain-aio**. Choose a dedicated Appdata Root for `/data/aio` and a separate, backed-up Brain Path at `/source/brain`. Use a new empty folder for a fresh brain.
2. Set an alphanumeric `POSTGRES_PASSWORD` and a private `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` of at least 32 characters. Save both securely. Keep existing values during an upgrade.
3. Set `GBRAIN_LAN_BIND` to the Unraid host's LAN IP, check the HTTPS port (default `3132`) and check the provider choices on your installed version. Check that the public URL and certificate match the address you will use.
4. Apply and wait for initialization. Verify the installation's CA certificate before trusting it. Open `https://<server>:<host-port>/admin/` and sign in with the bootstrap token.
5. Add a disposable document, find it again and test your agent's authenticated MCP connection before importing a real collection.

## Requirements

- Unraid (with Community Applications) or any Docker host
- A LAN IP you control
- For semantic search, an embedding provider reachable from the container. Local Ollama runs separately.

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

To rehearse a restore, add a separate empty writable host folder mapped to `/restore` on an isolated recovery container. Run `docker exec RECOVERY_CONTAINER aio backup restore POINT`. This stages files under `/restore/POINT`. It never switches the live instance. Use the same image version and a fresh isolated instance with separate ports and no external clients. The staging process can change file ownership. Before starting the copy, [check the original owners, permissions and writer records](docs/upgrading.md#make-a-recoverable-copy). Preserve the original document target, typically `/source/brain`. For a consolidated root, place recovered `postgres` under `data/postgres`, `state` under `gbrain-home` and `caddy` under `caddy` in a new directory mapped to `/data/aio`. For split storage keep Appdata Mode unset and map them to `/data/postgres`, `/var/lib/gbrain` and `/config/caddy`. Verify known records, write a test record, restart and read it again. Preserve originals until the recovery has been validated. A prior image alone cannot undo a data migration.

Daily Backups defaults to off. Set `AIO_BACKUP_ENABLED=true` after a successful rehearsal. The service checks hourly after 02:00 UTC and keeps seven backup days and four ISO weeks by default. The newest point in each period counts, and periods can overlap. Manual snapshots are never rotated. Inspect `aio backup list` and the container log regularly.
