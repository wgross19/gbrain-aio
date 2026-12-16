# GBrain repository settings

Check [Fleet's baseline and proposed controls](https://github.com/wgross19/aio-fleet/blob/main/docs/required-checks.md) against live GitHub settings. Keep `main` protected with pull requests, verified commits, linear history and no force pushes or deletion. Do not use an administrator bypass to land a release.

- Require `aio-fleet / required` from GitHub App `4643060` on the PR head. Verify the issuer. Confirm any proposed additional checks actually run before requiring them.
- Keep workflow permissions minimal. Review generated updates, including signature status, before merging. For signing diagnostics run `python -m aio_fleet signing doctor --repo gbrain-aio --format json` in a trusted Fleet environment.
- Keep upstream monitoring, catalog writes, registry credentials and protected release jobs in Fleet. Do not put a shared publisher token or user runtime credentials in the app repo. Check scoped package access and the applicable protected reviewers before a release.
- Maintain vulnerability reporting, dependency alerts, secret scanning and push protection where available. Use the [support guide](support-thread-template.md) for public reports.
- Confirm public pulls of `dub19/gbrain-aio` and `ghcr.io/wgross19/gbrain-aio` after release. Follow the [release checklist](release-checklist.md) for catalog verification.
