# GBrain first boot and recovery

This guide describes the source tree. Check the [release notes](https://github.com/wgross19/gbrain-aio/releases) for the image you have. **Already have a GBrain database, home or managed source?** Stop before updating and follow the [upgrade guide](upgrading.md). Keep the original storage intact. Save a tested recovery copy and the exact previous image separately.

## Setup order

1. [Bootstrap](../rootfs/etc/cont-init.d/01-bootstrap.sh) checks the consolidated or split layout, service account access, credentials and TLS identity. Give a new installation its own Brain Path at `/source/brain`. Keep the parent `/source` inside the container for GBrain's private reservation. Keep the share separate from appdata, backups, restore space and read-only session logs. Preserve existing ownership. The service runs as UID 99 and GID 100.
2. The [database check](../rootfs/usr/local/lib/gbrain_schema.py) verifies the local PostgreSQL 17 database and pgvector. Fresh setup needs an empty database and a matching new home. If an existing database or configuration lacks its counterpart, restore the matching storage before proceeding.
3. The [setup helper](../rootfs/usr/local/lib/gbrain_setup.py) runs native GBrain initialization as the service account. It records the original choices, mount identity and setup phase in `.gbrain/aio-setup.json` in GBrain home. Keep this journal private and intact. Follow the [configuration guide](customization-guide.md) to select embedding, chat and expansion settings before initialization.
4. A **genuinely empty mount** gets the native `default` source with `--content-root /source/brain --no-git`. GBrain can create its own files. There is no existing library to sync. A **populated plain folder or Git checkout** waits for [review and acceptance](#review-a-plain-folder-before-import) before source registration. A fresh installation without a document mount uses internal storage.
5. The wrapper records the write destination on fresh setup. Later starts use the existing source binding, grants, visibility, routing and model identity. A mounted path can belong to `my-brain`, `brain`, `default` or a custom ID. The wrapper checks native writer evidence and can restore the matching saved parent reservation. It cannot authorize a copied directory, transfer another writer or decide which of two conflicting sources to use.
6. [First indexing](../rootfs/usr/local/lib/gbrain_index.py) runs after the internal HTTP service responds. For an approved folder the first sync is source-scoped with `--no-pull --no-extract --no-embed`. Embedding, graph extraction and the initial diagnostic have separate checks. An upgrade alone does not authorize another import or a reindex.

## Review a plain folder before import

Use this procedure for a **deliberate new import** of a populated plain folder or standalone Git checkout. If an upgrade unexpectedly asks for review, stop and check the original mounts, database, home and source ownership. A previously registered folder with an unfinished import needs its original setup records.

1. Stop every writer, including editors, Git clients and share synchronization. Before mounting anything, save and verify a separate backup including hidden files, permissions and Git history. Prefer an independent working copy of an unmanaged folder. Check every file you intend to expose to GBrain. Use a standalone repository with committed, tracked content. Linked worktrees, nested writer records, symbolic links, hard-linked files and special files can prevent import. Preserve the originals if a check fails.
2. Start the container and wait for `awaiting_import` in [the status file](#checking-first-index-progress). The new folder remains unregistered. HTTPS `GET /health` can succeed while the admin, OAuth and MCP routes return `503`. Keep clients disconnected. From a private terminal on the Docker host, substitute your container name and request the inventory.

   ```bash
   docker exec gbrain-aio /usr/local/bin/gbrain-first-boot --review-import
   ```

3. Compare `kind`, `files` and `bytes` with the actual folder. The `sha256` value binds the review to the mount, file contents and metadata, including hidden files and Git data. The counts cover all files, including Git metadata when present. It cannot predict the edits native sync will make. **Acceptance permits source registration, writer metadata and changes to documents, including front matter.** Leaving the Ollama URL blank still allows those changes. Keep the import paused if you need the folder untouched.
4. Only after accepting that exact inventory, replace `REVIEWED_SHA256` below with the 64 lowercase hexadecimal characters from your review. Restart only if acceptance succeeds.

   ```bash
   docker exec gbrain-aio /usr/local/bin/gbrain-first-boot --accept-import REVIEWED_SHA256 &&
     docker restart gbrain-aio
   ```

5. The restart rechecks the inventory before registering `brain` with `--no-federated` and selecting it for writes. It checks the original documents and committed tree before first sync. If the inventory changed and setup returns to `awaiting_import`, inspect the changes and repeat the review. If registration or sync was interrupted, follow [the recovery checks](#interrupted-setup-or-migration). Keep writers stopped until you have compared sample documents, Git history, visibility and retrieval with your expectations.

The wrapper does not stage or push your changes. A file removed from a plain folder can still have a page in the database. Check both the share and the indexed page before relying on a deletion.

## Checking first-index progress

Read `gbrain-home/.gbrain/aio-status.json` under Appdata Root, or `.gbrain/aio-status.json` in the split GBrain home volume. This receipt describes a setup or index attempt. Check the earliest startup diagnostic too, since a failed boot can leave an older receipt in place.

| State                                              | What it means and what to check                                                                                                                                                                                                                                |
| -------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `awaiting_import`                                  | [Review the folder](#review-a-plain-folder-before-import) before approving a new import.                                                                                                                                                                       |
| `syncing`, `checking_provider`, `embedding`        | Leave the mount and provider unchanged during the first pass.                                                                                                                                                                                                  |
| `waiting_for_ollama`                               | The selected Ollama model has no effective endpoint. Install the matching model, verify the private endpoint, set `OLLAMA_BASE_URL` and restart. A confirmed sync need not run again.                                                                          |
| `manual_embeddings`                                | Automatic vector work was skipped. Verify the provider, credentials, cost and intended scope before any manual embedding. User requests and enabled jobs can still use providers.                                                                              |
| `keyword_only`                                     | Intentional keyword mode. Check keyword retrieval.                                                                                                                                                                                                             |
| `empty`                                            | The provider probe succeeded with no eligible text yet. Check a disposable note once it has been indexed.                                                                                                                                                      |
| `indexed`                                          | The first pass checked eligible text vector coverage and width on the selected source. Verify semantic retrieval independently.                                                                                                                                |
| `internal_configuration`, `existing_configuration` | Setup used internal storage or retained a saved configuration. Check the actual path, source, model and retrieval.                                                                                                                                             |
| `index_incomplete`                                 | Inspect the source, sync receipt and provider. A failed connection or wrong vector width requires investigation. An earlier initialization failure can also stop startup before indexing.                                                                      |
| `unregistered_mount`                               | Existing internal sources can remain accessible within their grants. The external folder stays unclaimed. A verified legacy internal server can show `graph_pending` set to `true`. Indexing, automatic maintenance and scheduled backup rotation stay paused. |
| `legacy_import_pending`                            | Old sync or graph work needs review. Keep clients stopped. Client routes and automatic work are held.                                                                                                                                                          |
| `recovery_required`                                | Writer verification failed. Stop client writes and preserve the original reservation and storage for recovery.                                                                                                                                                 |

Check the flags alongside the state. In a source build with [completed multi-source import recovery](upgrading.md#completed-sync-with-multiple-sources), `existing_configuration` with `graph_pending` and `scoped_access` both true restores native client access only. A separate [historical exception](upgrading.md#historical-import-hold) can set `scoped_access` on `legacy_import_pending`. Both retain the graph hold. Only the completed multi-source path recognizes waiting or delayed fact work for a sibling, with proof of the corresponding committed MCP write on the current local binding. This grants no permission to run the queued job. Verify authenticated access and source-specific writer readiness separately.

For local semantic search, the fresh preset uses `ollama:embeddinggemma` at 768 dimensions with its native query prefix. Verify the server runs the model locally before sending text. Use `EMBEDDING_MODEL=none` at first setup for keyword-only operation. A different embedding model requires a separate migration even at the same width. Leave both chat fields blank to skip the initial chat and expansion choice.

`AIO_BACKGROUND_TASKS` defaults to `false`. This switch controls the worker and schedules. Initial setup, accepted import work, the first diagnostic, user requests and native post-commit effects have their own triggers. After the first diagnostic, read `.gbrain/last-doctor.json` for any failed checks. Review all provider routes before enabling background work. Scheduled backups have a separate switch and readiness checks. Keep an independent recovery copy during any hold.

After successful startup, inspect the source and writer from a private terminal. Substitute your container name and the actual source ID in the second command.

```bash
docker exec gbrain-aio gosu gbrain gbrain sources list --json
docker exec gbrain-aio gosu gbrain gbrain sources writer status default --json
```

Use a scoped MCP client over trusted HTTPS to create, retrieve and edit a disposable note. Check where the file landed. Retrieve the edit by slug and, with verified embeddings, by meaning. Confirm an unauthorized source remains inaccessible. Repeat after restart and container recreation with the same mounts.

## Interrupted setup or migration

- Stop clients and automatic updates. Preserve the diagnostics, setup journal, original mounts, credentials and hidden writer files. Only resume a known safe phase with the same choices and storage. Uncertain native initialization, registration or a sync marked `running` needs investigation before retry. Never clear markers, force a writer transfer or run a global sync to bypass a hold.
- The wrapper checks for unresolved native work before a forward schema change or when the runtime and schema lack a matching `.gbrain/aio-runtime.json` receipt. It limits forward schema migration to recognized starting schemas and records `.gbrain/aio-migration.json` before native `init --migrate-only --json`. It checks the resulting schema, saved settings and data signatures before removing the marker. A schema number alone cannot establish a supported upgrade.
- If the marker remains or the upgrade failed, preserve that copy. Follow the [recovery procedure](upgrading.md) on **separate empty storage** with the verified pre-upgrade snapshot and matching previous image. Include the database, GBrain home, real document share, TLS material, settings and credentials. Starting an older image on a migrated database cannot undo the migration.

## Release verification

Run the [tests](../tests/README.md) and the [release checklist](release-checklist.md) on the exact candidate for every publishing platform. Rehearse fresh setup, existing-source upgrades, access checks and independent cold restoration. Record unsupported paths and the user action required before an update.
