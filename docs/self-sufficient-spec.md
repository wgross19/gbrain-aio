# GBrain first boot and recovery

This describes the source build. Check the [release notes](https://github.com/wgross19/gbrain-aio/releases) and installed template before relying on new behavior. Follow the [upgrade guide](upgrading.md) for an existing brain.

## Setup order

1. Bootstrap selects consolidated or split storage, keeps required secrets and TLS material, and writes quoted runtime settings. The parent of `/source/brain` must permit GBrain to store a private reservation. Existing document ownership is preserved. The service uses UID 99 and GID 100.
2. After PostgreSQL and pgvector respond, [the setup helper](../rootfs/usr/local/lib/gbrain_setup.py) checks for existing state. A database with missing configuration or a home without its original database stops setup. Native CLI calls run under the service account.
3. A new install records its choices and mount identity in `.gbrain/aio-setup.json`. GBrain initializes using the protected database URL from the environment, the schema pack and [explicit model options](customization-guide.md). The wrapper can resume its own interrupted setup. Restore original choices and mounts if they changed. Do not delete the journal to retry.
4. On a new empty mount, `--content-root /source/brain --git` creates the native `default`. A populated folder is registered separately as `brain` with `--no-federated`. The wrapper never stages every file or creates an artificial empty commit. Native sync can normalize front matter. For Git use a repository with tracked content. A new plain folder containing files [waits for review](#review-a-plain-folder-before-import) before automatic sync. In a plain folder, deletion of a file can leave a page in the index. Without a document mount a fresh CLI-only instance uses its internal source.
5. On first setup the wrapper selects the write destination explicitly. It applies the EmbeddingGemma query prefix with its trailing space, the MCP gates and any requested advanced settings. No chat tiers are selected by the wrapper for an embedding URL. Use both chat fields to opt in. On later starts, the saved choices and grants win.
6. The wrapper checks native writer status. The saved reservation must match the root stamp, database, host and worktree. Only exact matching bytes may be restored. A copied directory still needs native recovery. No automatic claim, transfer, ID change, federation change or model migration occurs.
7. Setup signals the worker and enabled schedules only after successful verification. HTTP starts independently of the first-index work. The supervised [index service](../rootfs/etc/services.d/gbrain-index/run) waits for HTTP and runs [source-scoped sync](../rootfs/usr/local/lib/gbrain_index.py). A failed sync retains the marker. Graph extraction follows verified sync. The weekly doctor continues independently.

## Review a plain folder before import

On a **new installation**, back up the entire folder, including hidden files, before mounting it. Prefer a separate working copy of your documents. GBrain registers `brain` and writes ownership metadata during setup. If the folder already contained files and has no Git repository, automatic indexing, the worker and scheduled tasks wait. HTTP is available. Keep other clients disconnected and avoid manual writes during review.

If this was supposed to be an upgrade, stop and [check the original storage](upgrading.md). Only continue for a deliberate new import with `awaiting_import` in `aio-status.json`. Substitute your container name in these commands.

1. Confirm the path, writer and proposed import counts. A dry run does not show the exact file edits.

   ```bash
   docker exec gbrain-aio gosu gbrain gbrain sources list --json
   docker exec gbrain-aio gosu gbrain gbrain sources writer status brain --json
   docker exec gbrain-aio gosu gbrain gbrain sync --source brain --no-pull --dry-run --no-embed --no-extract --json
   ```

2. Verify your backup. Native sync can add or rewrite Markdown front matter, including the title and type. An empty Ollama URL does not prevent file changes. Leave the import paused if you need the originals unchanged. To allow the first import and subsequent indexing, run these commands once.

   ```bash
   docker exec gbrain-aio /usr/local/bin/gbrain-first-boot --accept-plain-import
   docker restart gbrain-aio
   ```

3. Check the status below, inspect a sample file against your backup and retrieve a known page using a client with the intended grant.

## Checking first-index progress

Read `.gbrain/aio-status.json` in GBrain home. For consolidated storage this is `gbrain-home/.gbrain/aio-status.json` inside Appdata Root. In the legacy split layout use the GBrain home volume. This is a first-index receipt, not a continuous monitor.

| State                                            | What to do                                                                                                                                             |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `awaiting_import`                                | Automatic import of a populated plain folder is paused. [Review it first](#review-a-plain-folder-before-import).                                       |
| `syncing`, `checking_provider`, `embedding`      | Wait for the first pass. Avoid changing the folder or provider during import.                                                                          |
| `waiting_for_ollama`                             | The model identity is reserved. Install the selected model, set the endpoint and restart. This can send the selected library to that endpoint.         |
| `keyword_only`                                   | Intentional keyword mode. Verify keyword search. Plan any future model change separately.                                                              |
| `empty`                                          | Provider probe passed, with no eligible text chunks yet. Add a test note, sync and check it.                                                           |
| `indexed`                                        | The first pass verified text vector coverage and width on that source. Run a known-document search with the intended credential.                       |
| `existing_configuration`, `legacy_sync_complete` | Existing configuration was preserved or an older pending sync was processed. Check the saved model and retrieval independently.                        |
| `index_incomplete`                               | Check source status and the embedding provider. Resolve holds or failed jobs before restarting. A failed attempt cannot clear the pending marker.      |
| `unregistered_mount`                             | A previous wrapper left only the internal brain registered. Pause clients and inspect the actual page locations. The external mount remains untouched. |
| `recovery_required`                              | Automatic work is paused. Inspect native writer status and the original reservation before admitting writes.                                           |

If setup itself stops, read the earliest startup diagnostic and compare the mounted home, document path and database against your backup. An earlier receipt may still be present. HTTPS health alone cannot verify the selected writer or retrieval. Use these checks from a private terminal. Substitute the actual container and ID.

```bash
docker exec gbrain-aio gosu gbrain gbrain sources list --json
docker exec gbrain-aio gosu gbrain gbrain sources writer status default --json
docker exec gbrain-aio gosu gbrain gbrain providers test --touchpoint embedding
```

The provider check sends synthetic text to the configured model and can incur charges. Skip it for keyword-only installations. Put a disposable note with a unique fact through a client scoped to that source. Confirm the file landed on the intended share. Retrieve it after restart by meaning and by its exact slug. Check that a different, unauthorized source remains inaccessible.

## Release verification

Run the [test suite](../tests/README.md) and repeat the following on native Linux AMD64 and ARM64 against the exact image.

- Use a truly empty XML mount. Test immediate and delayed Ollama, unreachable and wrong-width providers, deliberate keyword-only operation and a non-preset width. Verify the actual vector, prefix and retrieval. Repeat with a second source before the first write.
- Adopt a populated tracked repository and a plain folder. Confirm Git history, document bodies and visibility. Check interrupted initialization, registration, settings and sync. Do not infer completion from a config file or job ID.
- Recreate with the same mounts and test historical source IDs, a private source, non-default client grants, missing or conflicting reservations, and copied storage. Verify authenticated MCP reads and writes over HTTPS, access denial outside the grant and a durable second write.
- Repeat real previous-image upgrades and isolated rollback using the matching snapshots. Keep the old container and recovery materials until all checks pass. Follow the [release checklist](release-checklist.md) before publication.
