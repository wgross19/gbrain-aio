# Updating GBrain on Unraid

**Keep the storage layout that already contains your data.** A new template can describe a different layout. An ordinary image update should leave your database, document share, TLS identity and client registrations intact.

## Before changing the container

1. Review [the published releases](https://github.com/wgross19/gbrain-aio/releases) and the [catalog template](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml). Check your starting version, platform, intended destination and any required intermediate step. A change on `main`, a new XML file or a successful build alone cannot establish that this upgrade is supported. If your path is unclear, keep the working image.
2. Save your Unraid template privately, including the selected repository, port mappings, paths and credentials. Record the running image and its repository digests. A rolling `latest` can move independently of the last formal release. Use your container name if you renamed it.

```bash
name=gbrain-aio
docker inspect --format '{{.Config.Image}} {{.Image}}' "$name"
docker image inspect --format '{{json .RepoDigests}}' "$(docker inspect --format '{{.Image}}' "$name")"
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

## Make a recoverable copy

Pause imports, agent writes, scheduled jobs and external synchronization. Stop the container cleanly. With the database fully stopped, copy **all** active directories above as one private recovery set outside the source directories. Include dotfiles, permissions and ownership. Check that the backup can start in isolation using the original image. Keep any external secrets separately. Where supported, the [packaged backup and restore tools](../README.md#backup-and-recovery) provide another tested procedure. Do not depend on a command missing from an older build.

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
