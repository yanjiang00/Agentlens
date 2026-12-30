# Release AgentLens

[Installation](installation.md) · [CI workflow](../.github/workflows/ci.yml) · [Container publishing](docker.md)

Only a push of a matching stable version tag starts publication. Pull requests, branch pushes and manual runs can test distributions without publishing anything.

## First PyPI release

1. Configure a GitHub [environment](https://github.com/yanjiang00/Agentlens/settings/environments) named `pypi`. Restrict deployment to release tags and choose a reviewer if available. Limit who can create or change version tags.
2. Sign in to the intended maintainer account and add a pending GitHub publisher on the [PyPI publishing page](https://pypi.org/manage/account/publishing/). Use the exact values below.
3. Check that the release workflow can write GitHub releases and GHCR packages. Only the PyPI job requests an OIDC token. It downloads the tested distributions without checking out or building project code. No long-lived PyPI API key goes into GitHub.

| PyPI field | Value |
| --- | --- |
| Project name | `agentlens-rewind` |
| Owner | `yanjiang00` |
| Repository | `Agentlens` |
| Workflow filename | `ci.yml` |
| Environment | `pypi` |

A [pending publisher](https://docs.pypi.org/trusted-publishers/creating-a-project-through-oidc/) does not reserve the project name. If PyPI rejects the name, resolve that before advertising an installation command. After project creation, manage [trusted publishing](https://docs.pypi.org/trusted-publishers/using-a-publisher/) in the project settings.

## Prepare and verify a release

1. Choose a stable version, for example `0.1.0`, and update `__version__` in [agentlens/__init__.py](../agentlens/__init__.py). Review the [PyPI description](pypi.md), bundled dashboard, dependencies and license notices.
2. [Build in a clean checkout](installation.md#build-a-wheel-from-source). Run `python -m scripts.check_release dist --tag v0.1.0` with the intended tag. This checks both filenames and embedded package names and versions. Any extra distribution, development version or mismatch blocks publication.
3. Review the exact commit on `main`. Wait for the Python, native Mac, Chromium and container checks to pass. Use the installed wheel to inspect and undo a demo change.
4. Only when ready to publish, create and push the matching annotated version tag for that commit. The tag run builds once and tests the same wheel on Linux and both Mac architectures. The workflow attaches the tested wheel and source archive to a [GitHub release](https://github.com/yanjiang00/Agentlens/releases), then publishes the same files to PyPI. GHCR publishes independently after the tests pass.
5. Check the [project page](https://pypi.org/project/agentlens-rewind/) and verify the version, links, rendered description and file hashes against the GitHub assets. Verify the following in a fresh pipx home outside the checkout.

```sh
pipx install agentlens-rewind
agentlens-rewind --version
agentlens-rewind start
```

Select **Run demo**, inspect the diff for `draft.txt` and confirm recovery. After verifying the public installation, switch the [README](../README.md) and [installation guide](installation.md) to the PyPI command.

If authentication fails before an upload, correct the publisher and rerun only failed jobs while the original artifacts are available. If an upload partially succeeded, inspect the published files and hashes first. Never move a published tag or try to replace an uploaded file. Use a new version for changed artifacts.
