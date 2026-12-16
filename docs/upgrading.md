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

## Identify the active data

| Existing layout             | Preserve together                                                                                                                                          |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Appdata Root at `/data/aio` | `data/postgres`, `gbrain-home` and `caddy` inside that mount, including hidden files. Preserve the existing `AIO_APPDATA` value or its absence.            |
| Split storage               | The separate mounts at `/data/postgres`, `/var/lib/gbrain` and `/config/caddy`. Do not add an empty consolidated root during an update.                    |
| Document source             | The actual **Brain Path** at `/source/brain` or the historical `/my-brain`. Keep its files, Git history, owner and permissions. It may be outside appdata. |

Preserve the original `POSTGRES_PASSWORD`, `GBRAIN_ADMIN_BOOTSTRAP_TOKEN`, HTTPS origin, port, certificate material, source ownership records, provider settings and embedding width. Retain a read-only session log mapping if present. Never invent a missing writer reservation, reset the bootstrap token or initialize an empty second database to fix an upgrade.

If two database clusters appear, a previously populated path is empty or a cluster is incomplete, stop and identify the correct backup. Keep the original folders untouched. Treat a storage conversion or model change as a separate migration.

## Early source names

Some early templates included `SOURCE_NAME`. In [v0.50.0.0-aio.3](https://github.com/wgross19/gbrain-aio/blob/17c4020f4110f2e756f1805bf76e60b18428d6eb/rootfs/usr/local/lib/gbrain-aio-lib.sh) the default was `my-brain`. [v0.50.0.0-aio.4](https://github.com/wgross19/gbrain-aio/blob/616d83eb109298c4d9e745cbc878d94e0c59088e/rootfs/usr/local/lib/gbrain-aio-lib.sh) switched to the fixed source ID `brain` and path `/source/brain`. The [current startup script](../rootfs/etc/cont-init.d/01-bootstrap.sh) can make an old `/my-brain` mount visible at the new path. That alone cannot confirm that the original database source and its writer are usable.

1. Record the source ID and path from your working installation's source list. Keep the saved template, actual document share and ownership records together. Preserve any existing `OLLAMA_API_KEY` or `TOGETHER_API_KEY` privately even if a newer form omits it.
2. Preserve the registered path and ID, including `my-brain`, `brain`, `default` or a custom name. The upcoming source build looks up the mount instead of forcing `brain`. A historical storage replay alone cannot verify the writer. Moving a mount behind a symlink can require explicit writer recovery.
3. On an isolated restore, confirm that the expected source owns the existing pages. Check an authenticated read, a new write to that source and another read after restart. If a duplicate source appears or the write fails, stop. Do not delete an existing source, rename the host directory or create a new writer reservation to force the upgrade.

## Check the writer before removing the old container

The parent of the document directory can be **outside** both persistent mounts. Earlier wrappers could leave its only ownership reservation in the old container. Keep that container intact until you have verified a matching backup. Run these read-only checks while the old instance is available. Replace the example ID with the actual one. Keep command output private.

```bash
docker exec "$name" gosu gbrain gbrain sources list --json
docker exec "$name" gosu gbrain gbrain sources writer status brain --json
```

Check the registered path, owner host and onboarding state for your source. On versions with writer reservations, preserve the original hidden `.gbrain-owner.json` in the document folder and the matching `.gbrain-owner-<hash>.json` in its parent. The upcoming wrapper saves the verified parent bytes as `.gbrain/persistence/source-parent-reservation.json` inside the actual GBrain home. For older containers, privately copy the original parent record from the running container before removal. Verify the root, token, brain and worktree match the stamp. Keep the original record private (mode `0600`, owned by the service account). Restore only the verified matching bytes to the saved location in an isolated test copy.

**Stop if the original reservation is missing, conflicting or cannot be verified.** Never invent a replacement, edit the stamp, force initialization, change federation or register an extra source to bypass a refusal. Inspect native writer recovery with the original operator. A copied folder has a different physical identity and can require deliberate transfer even with both records. Avoid transferring ownership while the original writer is active.

## What stays unchanged

A complete existing setup keeps its model, width, chat and expansion choices, user defaults, grants, visibility and schedule. This includes previously configured hosted tiers and Together redirects. Review them before using private data. Clearing a template's chat field cannot undo a saved cloud route. Supply the original provider and credentials on recreation. Do not switch the embedding model or width during this upgrade.

If `awaiting_import` appears during an upgrade of an established brain, **stop**. The new build sees a fresh database and a populated plain folder. Check the database, original home and mounts before proceeding. The [import command](self-sufficient-spec.md#review-a-plain-folder-before-import) is for a deliberate first import on a new installation. It cannot restore a missing database, grants or client registrations.

On the new build, `unregistered_mount` means an older wrapper kept internal content but the external folder has no registered owner. Other database sources can still exist without a local path. These rows keep their original settings and access rules. Pause writes and confirm where existing pages live before any manual registration. `recovery_required` means the automatic jobs are paused. Use the [status guide](self-sufficient-spec.md#checking-first-index-progress) and verify access separately. A legacy install can still answer HTTPS while its intended writer is unavailable.

## Make a recoverable copy

Pause imports, agent writes, scheduled jobs and external synchronization. Stop the container cleanly. With the database fully stopped, copy **all** active directories above as one private recovery set outside the source directories. Include dotfiles, permissions and ownership. Check that the backup can start in isolation using the original image. Keep any external secrets separately. Where supported, the [packaged backup and restore tools](../README.md#backup-and-recovery) provide another tested procedure. Do not depend on a command missing from an older build.

The packaged `aio backup restore` command writes a separate staging tree. Its checksum verification covers file contents. The staging process can leave files owned by the recovery process. Before first boot, compare the numeric owners and modes on the new document copy with the original, including hidden Git files and `.gbrain-owner.json`. Reapply the original ownership to the isolated copy only. The standard service runs as `99:100` and its private writer stamp must be readable only by the owner (normally `0600`). Preserve intentional differences in a shared library. Never run a blanket ownership change against the original share. Stop if you cannot establish the correct mapping.

If backup reports that files changed, wait for startup work and writes to settle, then create and verify a new point. HTTPS availability alone does not mean that first sync has finished.

## Apply an eligible update

1. Test first with an isolated copy of your data and the original settings. Use separate host paths and ports. Do not let the test instance serve real clients or write to the original shares. Avoid concurrent writers.
2. On the **Docker** tab, choose the update for **gbrain-aio** only after verifying the intended image. For a specific supported tag or registry digest, edit **Repository** on the existing container and review the mappings before applying. Keep custom host ports. Do not reinstall from Apps to acquire a new field.
3. Verify the resulting image and mounts with the same commands. Check logs and the application checks below before letting clients resume. Stop if the expected data is missing, the app looks newly initialized or a credential has changed unexpectedly.

## Prove it works

Confirm the expected HTTPS certificate and origin. Sign in to the admin UI, read a known document and search for it. Use a scoped MCP client to read and write a disposable page, then restart and read it again. Check that the document reached the intended share and that the background worker and embedding provider respond. **A successful read is insufficient** when the recorded writer identity is missing.

## If the upgrade fails

Stop the upgraded instance and preserve its directories for diagnosis. Run the previous image by its recorded digest with the matching pre-upgrade data **restored into separate empty directories** and the original credentials and mappings. Repeat the read, write and restart checks before restoring client access. Changing an image tag cannot reverse a database migration. Never point an older database engine at the only copy of newer data.

For [support](https://github.com/wgross19/gbrain-aio/issues), include the two image versions, architecture, failure stage and a short redacted error. Do not post full logs, private server addresses, template contents, keys or database files.

## What has been tested

The [storage exercise](https://github.com/wgross19/aio-fleet/actions/runs/49682159966) replayed twelve template revisions in six field groups on AMD64 and ARM64. [Schema tests](https://github.com/wgross19/aio-fleet/actions/runs/49693781280) started from a populated schema 343 backup and interrupted upgrades to 350 and 351 during version writes. These were isolated fixtures. The [earlier public image tests](https://github.com/wgross19/awesome-unraid/blob/main/docs/image-observations.md) include an ARM64 startup failure on `v0.60.607.0-aio.1`. Verify your own starting digest and recovery path before upgrading.
