# gbrain-aio

Run [GBrain](https://github.com/garrytan/gbrain) as a hosted knowledge base and MCP server. One container includes PostgreSQL 17, pgvector, an HTTPS endpoint and optional background services.

**Existing installation?** Follow [Updating GBrain safely](docs/upgrading.md) first. Preserve the original storage layout, database password, bootstrap token, TLS identity and document share. Keep using your working image until the release covers your starting version. If your saved template includes `SOURCE_NAME` or `/my-brain`, [check the registered source](docs/upgrading.md#early-source-names) before changing any mappings.

For .881 and .890 installations, check the [schema upgrade paths](docs/upgrading.md#which-path-applies) and keep a complete recovery copy. The [AMD64 .893 release](https://github.com/wgross19/gbrain-aio/releases/tag/v0.60.893.0-aio.1) uses schema 364.

**Multi-source upgrades from older wrappers.** If the original `brain` checkout finished its first sync but graph work remains, [the startup checks](docs/upgrading.md#completed-sync-with-multiple-sources) can restore authenticated client access. Look for `existing_configuration` with `graph_pending` and `scoped_access` both true. Keep independent backups while automation is paused. [Verify each writer, embedding and Git outcome after recreation](docs/upgrading.md#verify-writes-after-the-first-restart).

In the source build, an older private `my-brain` checkout may regain authenticated access while `legacy_import_pending` remains visible. Check [what stays paused](docs/upgrading.md#historical-import-hold) before relying on scheduled backups. Before restarting after an edit, stop new writes and [check that native work has finished](docs/upgrading.md#check-for-unfinished-writes). After an interrupted edit, the wrapper can briefly pause client requests while GBrain finishes local embeddings and queues private facts. Fact extraction and scheduled backups stay paused during the historical import hold. [Check the recovery limits](docs/upgrading.md#historical-import-hold) if requests still return HTTP 503.

**New installation?** Use the [published Community Applications listing](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml). The [source template](gbrain-aio.xml) contains changes that can precede distribution. The published listing currently requires a password.

**ARM64 users** should [pin a working version and save its data](docs/upgrading.md#arm64-before-updating) before the next change to `latest`. The planned production image targets Linux AMD64.

## What this is for

GBrain stores documents, relationships and search indexes for your agents. Connect a compatible MCP client over HTTPS and grant access to the intended source. Begin with a separate test library.

## What runs in the container

Caddy serves the admin page and MCP over HTTPS on port 3132. GBrain listens on loopback at 3131. PostgreSQL 17 and pgvector stay inside the container. Use scoped MCP credentials for agents. Never share the database URL with them.

## Local embeddings in the next release

**These changes are in the source build. Check the [released image](https://github.com/wgross19/gbrain-aio/releases) and [catalog](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml) before using them.** Earlier builds may select cloud chat models when you supply only an Ollama URL. On an existing brain, check your saved routing before connecting a provider.

1. On your Ollama server run `ollama pull embeddinggemma`. Verify that the server runs the model locally. Record its model ID. Changing the weights behind a tag can invalidate comparisons with stored vectors.
2. In **Ollama Base URL**, enter an address the container can reach, such as `http://ollama:11434/v1` on a shared private network. Use `ollama:embeddinggemma` at 768 dimensions. Leave both chat fields, provider keys and optional background settings empty for local embedding only.
3. To connect later, leave the endpoint blank. Supply it and restart when ready to send the selected library there. For intentional keyword-only use choose `none` under **Embedding Model** at first install. Treat any future model change as a separate migration, even at the same width.
4. Check `gbrain-home/.gbrain/aio-status.json` under Appdata Root and search for a known document through a scoped client. Verify the stored vectors and meaning-based retrieval independently of HTTP health.

See the [settings guide](docs/customization-guide.md) for alternate models, independent chat and background tasks, and [first-index states](docs/self-sufficient-spec.md#checking-first-index-progress).

## Which source receives my documents?

| Starting point                                  | First setup in this source build                                                                                                                                                                                                                                      |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| New empty Brain Path                            | Native `default` writes there. No Git repository is created automatically.                                                                                                                                                                                            |
| Tracked Git checkout or plain folder with files | [Review and approve the inventory](docs/self-sufficient-spec.md#review-a-plain-folder-before-import) first. Client routes stay closed until approval and restart. GBrain can then register `brain` outside federated search and normalize Markdown.                   |
| Existing GBrain database and home               | Keep the actual registered ID, user-selected default, grants and embedding identity. [Check writer reservations before container replacement](docs/upgrading.md#check-the-writer-before-removing-the-old-container). An unregistered external folder stays unclaimed. |

The host folder name can differ from the source ID. A second source does not change the destination selected by initial setup. The wrapper leaves later choices to you.

## Install on Unraid

1. In **Apps**, select **gbrain-aio**. Choose a dedicated Appdata Root for `/data/aio` and a separate, backed-up Brain Path at `/source/brain`. Use a new empty folder for a fresh brain.
2. Set an alphanumeric `POSTGRES_PASSWORD` and a private `GBRAIN_ADMIN_BOOTSTRAP_TOKEN` of at least 32 characters. Save both securely. Keep existing values during an upgrade.
3. Set `GBRAIN_LAN_BIND` to the Unraid host's LAN IP, check the HTTPS port (default `3132`) and check the provider choices on your installed version. Check the HTTPS origin and certificate names. Remove the optional session log mapping unless you intend to grant read access.
4. Apply and wait for initialization. If a new installation reports `awaiting_import`, follow the [import procedure](docs/self-sufficient-spec.md#review-a-plain-folder-before-import) first. Verify the installation's CA certificate before trusting it. Open `https://<server>:<host-port>/admin/` and sign in with the bootstrap token.
5. Add a disposable document, find it again and test your agent's authenticated MCP connection before importing a real collection.

## Requirements

- Unraid (with Community Applications) or any Docker host
- A LAN IP you control
- For semantic search, an embedding provider reachable from the container. Local Ollama runs separately.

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
(umask 077 && set -C && docker exec gbrain-aio aio diagnostics export > gbrain-aio-diagnostics.json)
```

The configuration check inspects settings and mount presence. Doctor also checks local listeners. A notice is advisory. Required errors make `aio config validate`, `aio status` and `aio doctor` exit unsuccessfully. A successful `aio diagnostics export` only confirms the report was written. Read its findings. Use `aio doctor --json` for scripts. A listening port does not prove an end-to-end application request, and Docker volumes can be anonymous. Verify host mappings before recreating a container.

On an intentional internal-only installation without a document mount, the Brain Path check reports an error and packaged snapshots are unavailable. Preserve that layout and use the [stopped-copy procedure](docs/upgrading.md). Adding an empty mount cannot recover a missing library.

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

To rehearse a restore, add a separate empty writable host folder mapped to `/restore` on an isolated recovery container. Run `docker exec RECOVERY_CONTAINER aio backup restore POINT`. This stages files under `/restore/POINT`. It never switches the live instance. Use the same image version and a fresh isolated instance with separate ports and no external clients. The new schema 2 helper checks numeric owners, permissions and file hashes on restore. Older backups can lack ownership information. Before starting the copy, [check the original owners, permissions and writer records](docs/upgrading.md#make-a-recoverable-copy). Map the restored `brain` folder to the original document target, typically `/source/brain` or `/my-brain`. Recover any additional document roots separately. For a consolidated root, place recovered `postgres` under `data/postgres`, `state` under `gbrain-home` and `caddy` under `caddy` in a new directory mapped to `/data/aio`. For split storage keep Appdata Mode unset and map them to `/data/postgres`, `/var/lib/gbrain` and `/config/caddy`. Verify known records, write a test record, restart and read it again. Preserve originals until the recovery has been validated. A prior image alone cannot undo a data migration.

Daily Backups defaults to off. Set `AIO_BACKUP_ENABLED=true` after a successful rehearsal. The service checks hourly after 02:00 UTC and keeps seven backup days and four ISO weeks by default. The newest point in each period counts, and periods can overlap. Manual snapshots are excluded from rotation. Scheduling requires a verified source, both copies of its writer reservation and successful first-index checks. Before taking or expiring scheduled points it compares the mounted directory, owner stamp and active database writer with this boot’s verified identity. It leaves missing records alone. Unresolved imports, missing storage and damaged prior points can suspend rotation. Inspect `aio backup list` and the container log regularly.

<!-- fleet:upgrade -->

## Updating to v0.60.896.0-aio.1

- **Before clicking Update**, pause automatic updates. Check your image, architecture and storage against the [GBrain upgrade guide](https://github.com/wgross19/gbrain-aio/blob/main/docs/upgrading.md). Stay on your working image if your path is missing or requires assistance.
- **ARM64** users should pin their working image before replacing the container. This release and its `latest` tag are AMD64 only.
- While the original container is available, verify the source IDs, grants and writer reservation. Preserve its parent record before removing the container. Stop if ownership is missing or conflicts.
- Verify a separate restore using the matching old image, PostgreSQL data, entire GBrain home, Caddy identity, credentials and actual document share including hidden files and Git history.
- Keep the original embedding model and dimensions. Treat a model change as a separate migration even when dimensions match.

Read the [cumulative upgrade notes](CHANGELOG.md) before updating. Save your Unraid template and back up persistent data. For rollback, restore the matching image and data together.

<!-- /fleet:upgrade -->
