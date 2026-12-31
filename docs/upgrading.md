# Updating GBrain on Unraid

**Keep the storage layout that already contains your data.** A new template can describe a different layout. An ordinary image update should leave your database, document share, TLS identity and client registrations intact.

## Before changing the container

1. Review [the published releases](https://github.com/wgross19/gbrain-aio/releases) and the [catalog template](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml). Check your starting version, platform, intended destination and any required intermediate step. A change on `main`, a new XML file or a successful build alone cannot establish that this upgrade is supported. If your path is unclear, keep the working image.
2. Save your Unraid template privately, including the selected repository, port mappings, paths and credentials. Record the running image and its repository digests. A rolling `latest` can move independently of the last formal release. Use your container name if you renamed it.

```bash
name=gbrain-aio
docker inspect --format '{{.Config.Image}} {{.Image}}' "$name"
docker image inspect --format '{{.Os}}/{{.Architecture}} {{json .RepoDigests}}' "$(docker inspect --format '{{.Image}}' "$name")"
docker inspect --format '{{range .Mounts}}{{println .Destination .Type .Source .RW}}{{end}}' "$name"
docker port "$name"
```

Keep these results private. If there is no repository digest, preserve a usable local image copy before updating. Keep your existing backup and old image until you have tested the upgraded installation. See [Unraid's container settings](https://docs.unraid.net/unraid-os/using-unraid-to/run-docker-containers/managing-and-customizing-containers/) and [saved template recovery](https://docs.unraid.net/unraid-os/troubleshooting/common-issues/docker-troubleshooting/).

### Allow a clean database stop

Pause writes and let clients, imports and backups finish. Allow **at least 90 seconds** for the outer container stop, including when replacing a container. Check your actual Docker Manager timeout before updating. Compose specifies 90 seconds. For a manual stop use `docker stop --time 90 "$name"` and check the logs for a completed database shutdown. Do not force-kill the server. If the stop times out or shutdown cannot be verified, keep the old image and recover the old cluster on a separate copy before treating it as a cold backup.

The new image allows 60 seconds for services to stop. It asks PostgreSQL for [fast shutdown](https://www.postgresql.org/docs/17/server-shutdown.html), which rolls back in-progress transactions and writes a shutdown checkpoint. Give large or busy clusters enough time to flush. A responsive server after restart alone cannot prove a clean stop.

## ARM64 before updating

**Pin your working image before the next change to `latest`.** The next planned production build targets Linux AMD64. A new pull of that tag on ARM64 could fail to find a matching image. Do not remove a working container or prune the old image. Disable automatic updates for this container. Back up the template and verify the writer records and stopped data as described below before applying any template change.

For an ARM64 installation already running the November build of GBrain 0.60.784.0, the [last verified working ARM64 baseline](https://github.com/wgross19/aio-fleet/actions/runs/49746559480/job/153250983481) has these references.

| Registry   | Repository to pin                                                          |
| ---------- | -------------------------------------------------------------------------- |
| Docker Hub | `dub19/gbrain-aio:sha-17b447a07dae69a60b79d58376404eccccb03086`            |
| GHCR       | `ghcr.io/wgross19/gbrain-aio:sha-17b447a07dae69a60b79d58376404eccccb03086` |

The multi-platform index on both registries was `sha256:288757c9063cac947b5e2b8c953ad85c80b7055ba9d557734aeafe7a1bae8250`. Its ARM64 manifest was `sha256:b2ee4b25ad067985eb0fde15d4e1eb06f2b38a59302c3d16832bbad565e9c17a`. For immutable recovery use the recorded repository and `@sha256:…` digest with the matching data. Verify the platform and digest before replacing anything. Edit the existing Unraid **Repository** field only after checking that the pin identifies your current bytes.

If you run another working release, pin **your own** image and matching backup. The [ARM64 recovery trial](https://github.com/wgross19/aio-fleet/actions/runs/49746806294/job/153252805472) also used `v0.60.764.0-aio.1`. ARM64 `v0.60.607.0-aio.1` shipped an incompatible Caddy executable. Its database may start while HTTPS is broken. Treat that image as a storage recovery source only. Avoid testing it on a public network. Earlier memory-constrained ARM64 trials also ran out of memory at 1,536 MiB. A larger memory limit alone cannot fix the proxy. Leave capacity for the host, PostgreSQL, migration, the document set and any separate model server.

## Which path applies

These are the historical AMD64 recovery baselines. Check the **published release notes** for your exact destination before clicking Update. If your image, schema, mounts or ownership differ from an approved path, keep the current version and test recovery first.

| Starting AMD64 image                                    | Expected native schema | Action                                                                                                                                                                                                                                                                        |
| ------------------------------------------------------- | ---------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `v0.60.607.0-aio.1`                                     | 294                    | **Stop before Update.** Rehearse recovery and [prepare a separate PostgreSQL copy](#older-postgresql-ownership) first. Keep this older build isolated because of the [upstream privacy advisory](https://github.com/garrytan/gbrain/security/advisories/GHSA-w75f-h78f-rh4c). |
| `v0.60.764.0-aio.1`                                     | 331                    | Rehearse the same-layout upgrade on a stopped copy. Keep the original service identities.                                                                                                                                                                                     |
| November `sha-17b447a07dae69a60b79d58376404eccccb03086` | 343                    | Check active storage and original writer reservations, then rehearse the same-layout upgrade.                                                                                                                                                                                 |
| `v0.60.881.0-aio.1`                                     | 358                    | For schema 362 or 364, finish pending writes and rehearse the upgrade on a stopped copy. Keep the complete .881 recovery set.                                                                                                                                                 |
| `v0.60.890.0-aio.1`                                     | 362                    | For schema 364 only, finish pending writes and rehearse the upgrade on a stopped copy. Keep the complete .890 recovery set.                                                                                                                                                   |
| `v0.60.893.0-aio.1`                                     | 364                    | Keep the matching image and the complete .893 recovery set. Review changes to writer ownership and provider settings even when the destination uses schema 364.                                                                                                               |
| Other, partial or newer schema                          | Varies                 | Preserve the previous image and complete recovery set. Request review of an explicit path. Never force the version number or run an older image on a migrated cluster.                                                                                                        |

The [AMD64 .893 release](https://github.com/wgross19/gbrain-aio/releases/tag/v0.60.893.0-aio.1) uses schema 364. It adds lookup indexes for people and fact withdrawals. Allow time and disk space for the index builds. Keep the database and all document roots together. If the migration stops, preserve the failed copy and restore the complete pre-upgrade backup on the matching image. Do not clear the migration marker or advance the version manually.

In the proposed wrapper, a forward migration also compares page, chunk and populated vector counts before and after the native migration. A count change leaves the migration marker in place for recovery. Matching totals alone cannot establish that the content survived. Test the independent restore and compare the actual records and retrieval results.

The startup check compares the stored schema with the migrations in the bundled native code. It accepts a matching schema after validation and allows a forward migration only from a reviewed schema. Having the right number alone does not prove that an old release, custom fork, extension or server can upgrade safely.

## Identify the active data

| Existing layout             | Preserve together                                                                                                                                          |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Appdata Root at `/data/aio` | `data/postgres`, `gbrain-home` and `caddy` inside that mount, including hidden files. Preserve the existing `AIO_APPDATA` value or its absence.            |
| Split storage               | The separate mounts at `/data/postgres`, `/var/lib/gbrain` and `/config/caddy`. Do not add an empty consolidated root during an update.                    |
| Document source             | The actual **Brain Path** at `/source/brain` or the historical `/my-brain`. Keep its files, Git history, owner and permissions. It may be outside appdata. |

Preserve the original `POSTGRES_PASSWORD`, `GBRAIN_ADMIN_BOOTSTRAP_TOKEN`, HTTPS origin, port, certificate material, source ownership records, provider settings and embedding width. Retain a read-only session log mapping if present. Never invent a missing writer reservation, reset the bootstrap token or initialize an empty second database to fix an upgrade.

If two database clusters appear, a previously populated path is empty or a cluster is incomplete, stop and identify the correct backup. Keep the original folders untouched. Treat a storage conversion or model change as a separate migration.

## Early source names

Some early templates included `SOURCE_NAME`. In [v0.50.0.0-aio.3](https://github.com/wgross19/gbrain-aio/blob/17c4020f4110f2e756f1805bf76e60b18428d6eb/rootfs/usr/local/lib/gbrain-aio-lib.sh) the default was `my-brain`. [v0.50.0.0-aio.4](https://github.com/wgross19/gbrain-aio/blob/616d83eb109298c4d9e745cbc878d94e0c59088e/rootfs/usr/local/lib/gbrain-aio-lib.sh) switched to the fixed source ID `brain` and path `/source/brain`. The [startup script](../rootfs/etc/cont-init.d/01-bootstrap.sh) can make an old `/my-brain` mount visible at the new path. That alone cannot confirm that the original database source and its writer are usable.

1. Record the source ID and path from your working installation's source list. Keep the saved template, actual document share and ownership records together. Preserve any existing `OLLAMA_API_KEY` or `TOGETHER_API_KEY` privately even if a newer form omits it.
2. Preserve the registered path and ID, including `my-brain`, `brain`, `default` or a custom name. The wrapper looks up the existing mount by its registered path. A historical storage replay alone cannot verify the writer. Moving a mount behind a symlink can require explicit writer recovery.
3. On an isolated restore, confirm that the expected source owns the existing pages. Check an authenticated read, a new write to that source and another read after restart. If a duplicate source appears or the write fails, stop. Do not delete an existing source, rename the host directory or create a new writer reservation to force the upgrade.

## Check the writer before removing the old container

The parent of the document directory can be **outside** both persistent mounts. Earlier wrappers could leave its only ownership reservation in the old container. Keep that container intact until you have verified a matching backup. Run these read-only checks while the old instance is available. Replace the example ID with the actual one. Keep command output private.

```bash
docker exec "$name" gosu gbrain gbrain sources list --json
docker exec "$name" gosu gbrain gbrain sources writer status brain --json
```

Check the registered path, owner host and onboarding state for your source. On versions with writer reservations, preserve the original hidden `.gbrain-owner.json` in the document folder and the matching `.gbrain-owner-<hash>.json` in its parent. The new wrapper saves the verified parent bytes as `.gbrain/persistence/source-parent-reservation.json` inside the actual GBrain home. For older containers, privately copy the original parent record from the running container before removal. Verify the root, token, brain and worktree match the stamp. Keep the original record private (mode `0600`, owned by the service account). Restore only the verified matching bytes to the saved location in an isolated test copy.

A later GBrain version may record a checkout takeover in both hidden records and the database. Preserve all three together. If another copy has taken over, matching paths, tokens and host names alone cannot establish that this copy may write. Stop client access and scheduled tasks, retain both copies, and review native writer recovery privately. Never edit or transplant the takeover identifier.

**Stop if the original reservation is missing, conflicting or cannot be verified.** Never invent a replacement, edit the stamp, force initialization, change federation or register an extra source to bypass a refusal. Inspect native writer recovery with the original operator. A copied folder has a different physical identity and can require deliberate transfer even with both records. Avoid transferring ownership while the original writer is active.

## What stays unchanged

The existing model, vector width, chat and expansion choices, defaults, private visibility and grants remain in the saved native configuration. This includes hosted tiers and Together redirects. Review them before using private data. Clearing a form field cannot undo a saved cloud route. Supply the original provider endpoints and credentials. Treat a different model (including one with the same width), a changed model behind an alias, a move to keyword-only or a new endpoint as a **separate** reviewed change. The wrapper cannot detect a server that silently substitutes weights behind the same name. Record the model server's digest separately.

The wrapper retains saved schedule values. **Automatic background work now requires explicit opt-in**, including on an upgrade. Check `AIO_BACKGROUND_TASKS` in every saved setting. Leave it off during recovery. Review the [native maintenance and retention settings](customization-guide.md) before enabling it. This affects workers, autopilot, dream and scheduled doctor. The first diagnostic and an accepted first import are separate. The HTTP service still handles native post-write work. The wrapper ignores old automatic Git push variables. Review local changes and publish intentionally. Backup scheduling has a separate opt-in and storage requirement.

### If setup pauses

| Message or status                                      | Safe response                                                                                                                                                                                                                                                                            |
| ------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `awaiting_import` on an established library            | Stop. Verify the existing database, home and document mount. The [review and acceptance procedure](self-sufficient-spec.md#review-a-plain-folder-before-import) applies only to deliberate first imports of populated plain or Git folders.                                              |
| `unregistered_mount`                                   | The current mount has no registered owner. Check where the existing internal pages live. Keep that share unclaimed. An older failed first sync can leave `graph_pending` true. Previously scoped clients may still reach the internal source. Schedules and backup rotation stay paused. |
| `legacy_import_pending`                                | Check [historical import hold](#historical-import-hold). Review sync on a separate copy. Do not delete markers, accept a new import or run a blanket sync.                                                                                                                               |
| `recovery_required`                                    | Check the writer before edits. A copied, missing or conflicting reservation can leave read access available. A successful read cannot prove that writes are safe.                                                                                                                        |
| `index_incomplete`, provider wait or model mismatch    | Verify the original provider, reachability, exact model and vector width with the [status guide](self-sufficient-spec.md#checking-first-index-progress). Preserve the current index. Do not run re-embedding to clear an upgrade failure.                                                |
| Unfinished native work or interrupted schema migration | Preserve the failed attempt. Inspect pending work on the previous image with its own data. Never clear the queue, change the recorded schema or delete the migration receipt.                                                                                                            |

## Check for unfinished writes

Quiesce clients, external sync, imports and scheduled work on the working installation. Let previously authorized writes finish with their original providers. A page can already be visible while its embedding, Git mirror or projection is still queued. The new preflight stops a runtime change if unfinished native effects, worktree refreshes or recovery remain.

On the three listed PostgreSQL baselines, this read-only check gives counts without printing documents, tokens or job payloads. Replace `gbrain` after `-d` with the original database name if customized. If a table or permission is missing, verify that you have the matching version and database. Do not create substitute tables.

```bash
docker exec -i "$name" gosu postgres psql -X -q -v ON_ERROR_STOP=1 -d gbrain <<'SQL'
BEGIN READ ONLY;
SELECT value AS native_schema FROM public.config WHERE key = 'version';
SELECT
 (SELECT count(*) FROM public.persistence_requests
   WHERE state IN ('queued','deferred','running','recovering') OR recovery IS NOT NULL) AS writes,
 (SELECT count(*) FROM public.persistence_effects
   WHERE state IN ('queued','running') OR recovery IS NOT NULL
     OR (state='failed' AND kind IN ('git','embedding') AND NOT (data ? 'settled')
         AND data @> '{"parked":[{"error_code":"withdrawal_mirror_failed"}]}'::jsonb)) AS effects,
 (SELECT count(*) FROM public.persistence_topology_changes
   WHERE state='recovering' OR recovery IS NOT NULL) AS topology,
 (SELECT count(*) FROM public.persistence_worktree_refreshes
   WHERE state NOT IN ('completed','aborted')) AS refreshes,
 (SELECT count(*) FROM public.persistence_worktrees WHERE state <> 'active') AS inactive,
 (SELECT count(*) FROM public.page_projection_jobs) AS projections;
ROLLBACK;
SQL
```

Check again after writes have stopped. Require zero in all six columns. Resolve exceptions through supported native recovery on a separate restored copy before updating. Zero counts cannot prove complete vector coverage, correct source selection or an intact backup. Compare those separately.

## Make a recoverable copy

1. Verify the writer records while the old container still exists. Retain the original image and template, provider credentials, hidden settings and bootstrap token privately. Stop client traffic, wait for settled writes and **stop the container cleanly**. Verify PostgreSQL has stopped. Never copy individual files out of a running cluster.
2. Make a complete private copy of all active storage at the same point in time. Include the actual document share outside appdata, every additional source, Git history, dotfiles, ownership stamps, parent reservations, entire PostgreSQL 17 cluster, GBrain home, Caddy state, CA, certificate and key. Record hashes and numeric ownership and modes. Preserve ACLs if used. Verify each source tree remains unchanged. Keep an independent copy off the server.
3. Use separate, empty, disk-backed storage for rehearsal. Check space for the original, backup, restoration, migration and WAL growth. Keep copies out of RAM-backed temporary folders. Isolate the restore from real clients, model services and Git remotes. Use the matching previous digest, original in-container paths and settings, and nonconflicting test ports. Confirm the restored service, original clients, ownership, documents, relationships and vector search before relying on it. Keep the original writer stopped during any deliberate native recovery.

Where the running version supports [packaged backups](../README.md#backup-and-recovery), use a private, separate writable `/backups` mount. Never nest it in live data or a restore destination. Quiesce all writers and create and verify a point. A concurrent-change warning invalidates that attempt. Verify again and rehearse independently. The helper includes only the configured primary document tree. Protect any other roots and external credentials separately. Manual and scheduled retention are different. Never enable automatic expiration before verifying recovery.

`aio backup restore POINT` writes to a separate empty `/restore` mount. Keep that stage isolated. Map the recovered `brain` directory to the saved document target. For split storage restore `postgres`, `state` and `caddy` to their original mounts. For a consolidated root copy those trees to `data/postgres`, `gbrain-home` and `caddy` respectively under a **new** root. Preserve the original directory modes. Both service accounts must be able to traverse the appdata root and PostgreSQL must be able to traverse the intermediate `data` directory. A root-only intermediate folder can block startup even with correct private child permissions.

New format 2 recovery points check numeric ownership, modes and hashes. Older points can lack ownership metadata. Verify permissions against your original inventory before boot. The application service runs as `99:100`. Keep the private writer stamp owner-readable only, normally `0600`. Preserve intentional differences across a shared library. Never apply a recursive ownership change to the document share, appdata or the only database. Stop if identity cannot be established.

### Older PostgreSQL ownership

On the tested AMD64 `v0.60.607.0-aio.1` image PostgreSQL runs as `100:102`. The reviewed Debian build uses `997:997`. Confirm the actual accounts for both images. Use these commands with the two exact, locally available image references. They attach no user storage.

```bash
docker run --rm --pull=never --network none --entrypoint id "$OLD_IMAGE" postgres
docker run --rm --pull=never --network none --entrypoint id "$NEW_IMAGE" postgres
```

If they differ, **do not click Update**. The assisted procedure requires an administrator and an independently verified stopped backup.

1. Prepare a separate empty copy of the full installation with the same layout. Verify the source and copy match by path, hash, mode, UID and GID. Ensure the source cluster is PostgreSQL 17, shut down cleanly, has no live PID file and uses ordinary files and directories. Reject links, nested mounts, redirected WAL, tablespaces, mixed database owners or any account pair outside the reviewed mapping.
2. On the **offline working copy only**, remap ownership of the exact database directory and its contents from the old PostgreSQL account to the confirmed new one. This directory is `data/postgres` inside a consolidated root or the host directory mounted at `/data/postgres` in split mode. Leave the original backup untouched. Preserve file modes. Do not change ownership of GBrain home, certificates, documents, Git metadata or writer records.
3. Verify every path, byte hash and mode again, allowing only that database owner change. Verify that the untouched recovery copy still has the original numeric owners. Rehearse the new image against the prepared copy and check the native writer on every source before accepting traffic. A cloned document root may still require deliberate native recovery. If verification fails, use the original digest with a fresh copy of the original owners and data.

## Apply an eligible update

1. Test first with an isolated copy of your data and the original settings. Use separate host paths and ports. Do not let the test instance serve real clients or write to the original shares. Avoid concurrent writers.
2. On the **Docker** tab, choose the update for **gbrain-aio** only after verifying the intended image. For a specific supported tag or registry digest, edit **Repository** on the existing container and review the mappings before applying. Keep custom host ports. Do not reinstall from Apps to acquire a new field.
3. Verify the resulting image and mounts with the same commands. Check logs and the application checks below before letting clients resume. Stop if the expected data is missing, the app looks newly initialized or a credential has changed unexpectedly.

## Prove it works

Confirm the expected HTTPS certificate and origin. Sign in to the admin UI, read a known document and search for it. Use a scoped MCP client to read and write a disposable page, then restart and read it again. Verify the chosen source and any explicit default independently. Confirm that another source remains inaccessible to this client and the write reaches the recorded location. Compare a known relationship and, for an embedding-enabled library, verify a known semantic match, the model identity and stored dimensions. Check backup and worker state against your explicit choices. Repeat after container replacement. **A successful read is insufficient** when the recorded writer identity is missing.

## If the upgrade fails

Stop the upgraded instance and preserve its directories for diagnosis. Run the previous image by its recorded digest with the matching pre-upgrade data **restored into separate empty directories** and the original credentials and mappings. Repeat the read, write and restart checks before restoring client access. Preserve any `.gbrain/aio-migration.json` failure receipt and the recorded `.gbrain/aio-runtime.json` if present. An interrupted native migration can have committed individual schema steps. Changing an image tag cannot reverse a database migration. Never point an older database engine at the only copy of newer data.

For [support](https://github.com/wgross19/gbrain-aio/issues), include the two image versions, architecture, failure stage and a short redacted error. Do not post full logs, private server addresses, template contents, keys or database files.

## What has been tested

The [storage exercise](https://github.com/wgross19/aio-fleet/actions/runs/49682159966) replayed twelve template revisions in six field groups on AMD64 and ARM64. [Schema tests](https://github.com/wgross19/aio-fleet/actions/runs/49693781280) started from a populated schema 343 backup and interrupted upgrades to 350 and 351 during version writes. These were isolated fixtures. The [earlier public image tests](https://github.com/wgross19/awesome-unraid/blob/main/docs/image-observations.md) include an ARM64 startup failure on `v0.60.607.0-aio.1`. Verify your own starting digest and recovery path before upgrading.

### Completed sync with multiple sources

This recovery path is in the source build after .890. The published .890 wrapper can still return HTTP 503 for this case even when HTTPS health succeeds. Use a private, isolated restore to test a build containing the change.

1. Keep the original `brain` Git checkout mounted directly at `/source/brain`, its registered sibling sources and their private ownership records. Keep the saved home, database, permissions and client grants together. Finish pending writes before stopping the old instance. Do not loosen permissions, rename sources or create receipts to qualify.
2. Start the isolated copy. The wrapper needs a single completed first-boot sync for this source, an indexed file-backed page, a recorded Git commit, an existing scoped reader and a ready primary writer. It checks the historical graph marker and first-sync records inside the private GBrain home. A first import, missing evidence, conflicting ownership, an additional external checkout or unfinished work keeps the hold in place.
3. Read `.gbrain/aio-status.json`. A successful check reports `existing_configuration`, `graph_pending: true` and `scoped_access: true`. The native service enforces the existing grants and writer restrictions. This opens the normal authenticated routes. It does not limit all clients to the primary source or repair any secondary writer. Verify each intended writer separately, especially after copying directories.
4. Authenticate over HTTPS, read a known page and confirm that a client restricted to one source cannot read another. On a disposable copy, verify a new page, wait for pending work to finish, then recreate and read it again. Compare grants, documents, relationships and vectors with the baseline. A failed check calls for preserving both copies and inspecting the mismatch.

The graph marker stays in place. The wrapper never schedules a graph rebuild, first index, worker or backup rotation through this path. Requests can still cause native post-commit work. Keep an independent cold backup. Do not run first-import approval or clear markers. For rollback, restore the matching previous image and its separate pre-upgrade storage together. Reconcile any newer writes before switching back.

#### Verify writes after the first restart

Test each local source with its own grant. The completed-sync check tolerates a waiting or delayed native `facts-absorb` job in the default queue only when it matches a committed MCP `put_page` request, the job key, slug, current source incarnation and local worktree binding. An active job, stale binding or unrelated queue entry still holds access. Leave the queue intact and keep schedules disabled during recovery.

- **Writers.** Run `gbrain sources writer status <source> --json` privately for every registered local root. A copy can change its inode and creation time independently of other roots. Review the [native relocation procedure](https://github.com/garrytan/gbrain/blob/dc67a8c6836fd441179ebedc775574fc519bbb01/docs/architecture/topologies.md#recreated-root) on a separate restore. Require both original ownership records, an idle owner and a matching transfer manifest. After an approved native transfer, recheck identity, epoch and readiness. If the native parent changed, preserve both versions and verify the new parent against the live stamp and binding before saving its exact bytes. A stale primary parent in appdata will fail the next boot. Never copy a sibling's record or edit a token.
- **Embeddings.** Check the saved model, query prefix, vector width and provider identity. Test a synthetic write and a paraphrased query with the provider isolated. On .890, preview `gbrain repair embedding-effects --source <source>` privately. [Native reconciliation](https://github.com/garrytan/gbrain/blob/dc67a8c6836fd441179ebedc775574fc519bbb01/docs/reference/repair-runbook.md#stale-queued-embedding-effects) can verify existing vectors. A retry can send document content to the configured provider. Review the outcome and destination before applying any repair.
- **Git.** Inspect the Git outcome on the native write receipt. A completed effect can say `skipped` with `durability_not_enabled`. Git durability is a separate opt-in for each checkout. Even `gbrain sources writer git-durability <source> --enable --dry-run` can contact the tracking remote. Use a disposable remote on the isolated copy, review the catch-up count and check the [native procedure](https://github.com/garrytan/gbrain/blob/dc67a8c6836fd441179ebedc775574fc519bbb01/docs/architecture/topologies.md#git-durability) before enabling. Earlier skipped paths may be committed and pushed. Compare the new file with the commit and intended remote after recreation. Keep plain folders and existing Git preferences unchanged unless the owner explicitly opts in.

### Historical import hold

Some older wrappers queued a first sync against `brain` when the actual private checkout was `my-brain` at `/my-brain`. Keep your original mappings and make a cold copy of all storage, including the document share, before testing an upgrade.

The source build can report `legacy_import_pending` with `scoped_access` set to `true`. This requires a populated private source, matching original writer and reservation, an existing scoped client, evidence of the failed wrong-source sync and no conflicting pending work. Native authentication and grants still apply. Use an existing client to read a known page. This check does not approve a first import, replay a sync or rebuild embeddings.

Before a planned restart or recreation, stop new writes and [check all six counts](#check-for-unfinished-writes) twice. Wait for all six to stay at zero. A successful edit can leave Git, links, embeddings and facts work pending. Stopping then can leave MCP returning HTTP 503 even while `/health` succeeds.

On the same runtime, the source build can make **one automatic check** after starting the native server. This applies only to the original private `/my-brain` checkout when the only outstanding work is up to 64 Git, link, embedding or private facts operations from committed writes on that checkout. Embedding and facts recovery applies only to the current revision of an individual page. The wrapper waits up to 165 seconds, including time for a native two-minute lease to expire, for the listener and the checks. It requires two clear readings, verifies that the original effects committed and rechecks the source, owner, reservations, client registrations and grants. It leaves the historical import paused. A changed runtime or schema still requires a clean preflight.

The wrapper checks local Ollama settings before allowing pending embeddings to resume. An uncertain or cloud embedding route can stop startup before HTTP is available. Restore the original verified local route on a rehearsal copy. Do not change models, grant new permissions or delete database rows to clear the hold.

Recovery checks the saved vectors and confirms that GBrain queued the matching private facts job. A queued job means extraction is still pending. The import, worker and scheduled backups stay paused. Keep independent recovery copies.

If the check succeeds, the log reports that historical client checks passed. Verify the original client can read the edit. On an isolated rehearsal, verify a new edit survives another recreation and a reader cannot write. The native server may need longer than the check allows, especially if an old worker still holds a lease. The wrapper leaves those leases alone.

If access stays blocked, keep writers paused. Preserve the failed state and use an isolated recovery copy. Verify the original image, mounts, owner and grants. Check all six counts twice. If work has finished and all checks pass, try one restart with the same image and mounts on the rehearsal. If the hold persists, stop and investigate.

Automatic indexing, scheduled tasks and backup rotation remain paused. Maintain independent cold backups. If access remains blocked, preserve the markers and review ownership, source registration and unfinished work on a disposable copy. Do not transfer ownership, delete receipts or force an import to unlock access. To recover, use the matching previous image with a separate pre-upgrade restore. Never start it against migrated storage.
