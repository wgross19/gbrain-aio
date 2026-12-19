# GBrain AIO releases

For an installed container, follow [Updating GBrain](upgrading.md) before pulling an image or changing a saved template.

## What identifies a release

[The package manifest](../.aio-fleet.yml) selects `changelog-version`. A formal [GitHub release](https://github.com/wgross19/gbrain-aio/releases) uses the package version in the [changelog](../CHANGELOG.md), for example `v0.60.764.0-aio.1`. The upstream version alone cannot distinguish wrapper revisions.

The Unraid [catalog](https://github.com/wgross19/awesome-unraid/blob/main/gbrain-aio.xml) resolves `dub19/gbrain-aio:latest`. Fleet also targets `ghcr.io/wgross19/gbrain-aio`. Record the actual registry digest, selected platforms and corresponding commit. Fleet defaults to native Linux AMD64. The two architectures in the schema-v1 manifest describe capability. Preserve [historical ARM64 pins](upgrading.md#arm64-before-updating). New ARM64 publication needs separate approval and native qualification. A moving tag can differ from the most recent GitHub release. Neither a tag name nor a commit on `main` proves which bytes a user is running.

## How to release

1. Read [Fleet's release model](https://github.com/wgross19/aio-fleet/blob/main/docs/release-model.md) and check the [application route](https://github.com/wgross19/aio-fleet/blob/main/production.json) before selecting a workflow. A hold stops publication. A sealed channel requires the [protected process](https://github.com/wgross19/aio-fleet/blob/main/docs/production.md). Never fall back to another writer to avoid a gate.
2. Review the [upstream change](upstream-tracking.md), generated release PR, changelog and date-first XML `<Changes>`. Run the [release checklist](release-checklist.md). Check the exact candidate and the prior installations separately from a clean install.
3. Complete the applicable protected approvals and verify both registries against the approved digests. Confirm the release record identifies the intended code. Only then promote the corresponding XML and icon to [awesome-unraid](https://github.com/wgross19/awesome-unraid). Verify the Community Applications listing independently.

An app PR, a green build and an XML with `version="2"` are separate from publication. Do not direct users to an unreleased field or use a source checkout as a recovery image.
