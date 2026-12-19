# Tracking GBrain

[The package manifest](../.aio-fleet.yml) declares a stable GitHub tag monitor for [garrytan/gbrain](https://github.com/garrytan/gbrain/tags). Fleet opens a pull request to change `UPSTREAM_VERSION` and `GBRAIN_GIT_SHA` in the [Dockerfile](../Dockerfile). Check that the resolved upstream tag matches the pinned commit. Review Bun and Caddy changes independently. Exercise each effective Fleet publishing platform and inspect new schema migrations before approving the selected source. Check the [historical ARM64 pins](upgrading.md#arm64-before-updating) independently. New ARM64 publication requires separate approval and full native qualification.

Change the monitor in [Fleet](https://github.com/wgross19/aio-fleet/blob/main/fleet.yml) first and export the app manifest. Review the signed diff, release notes, architecture support and changes affecting the [saved configuration](upgrading.md). A proposed update is not a published version.

With sibling checkouts, run this from the Fleet root.

```sh
uv run aio-fleet validate-repo --repo gbrain-aio --repo-path ../gbrain-aio
```

Run the unit and integration suites listed in the manifest in the app checkout. Follow the [release checklist](release-checklist.md) before promotion.
