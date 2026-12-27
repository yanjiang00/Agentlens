# Docker and CI/CD

## Choose a runtime

| Environment | What AgentLens can observe |
| --- | --- |
| Native Linux | Local batch commands started through the service and files inside the selected project |
| Docker Engine on Linux | Batch commands launched in the container and files in its workspace volume or mounted project |
| Docker Desktop on macOS or Windows | The same Linux container workflow using Docker Desktop's Linux engine |

The image targets Linux AMD64 and ARM64. Windows and macOS binaries installed on the host are unavailable in the container. The image includes Python and AgentLens. Bring your own Linux CLI in a derived image if you need additional tools. The [native workflow](../README.md#run-a-controlled-session) is useful for an agent already installed on Linux.

## Start with an isolated workspace

Run these commands from the repository root with a recent Docker Compose installation. The default configuration creates separate named volumes for `/workspace` and the private history directory. The API listens on loopback inside the container. Compose publishes no ports and mounts no Docker socket or host home directory.

```sh
docker compose up --build --detach --wait
docker compose exec agentlens agentlens run -- python -I -c "open('note.txt','w').write('first edit')"
docker compose exec agentlens agentlens sessions
```

Wait for the session to end. Check its protection status and substitute the actual session ID, baseline checkpoint ID and final checkpoint ID in the following commands.

```sh
docker compose exec agentlens agentlens events 1
docker compose exec agentlens agentlens diff 1 2 note.txt
docker compose exec agentlens agentlens undo 1 2 note.txt
```

Review the reverse diff. Type `yes` to apply the change. Undoing file creation deletes that file. The file's saved contents remain in the history volume. For a self-contained demonstration that leaves no session history, run `docker compose exec agentlens agentlens demo`.

Stop active tasks first with `docker compose exec agentlens agentlens stop 1` or wait for them to exit. Then use `docker compose down`. Adding `--volumes` deletes the named workspace and checkpoint history for that Compose project.

## Open the dashboard

The standard runtime image contains the prebuilt dashboard. Node runs only in the build stage. Use the native Linux service for [opt-in Node script matching](processes.md) on your host.

The image includes the built React dashboard. The [dashboard override](../compose.dashboard.yaml) publishes port 8765 on host loopback only. Finish any active sessions before switching configurations because Compose can recreate the service.

The **Processes** panel and `docker compose exec agentlens agentlens processes` see only the container's process namespace. For a controlled session inside the container, use `docker compose exec agentlens agentlens pause 7` or `docker compose exec agentlens agentlens resume 7` with its session ID. The default configuration does not require host PID access or privileged mode.

```sh
docker compose -f compose.yaml -f compose.dashboard.yaml up --build --detach --wait
docker compose exec agentlens agentlens dashboard
```

Open the private single-use link on the Docker host within 60 seconds. Choose **Run demo** or launch a trusted batch command with the CLI inside the container. Use the same Compose files for subsequent `up` commands. To include a mounted project, append `-f compose.workspace.yaml` before `up` after configuring the workspace below.

Inside Docker this override makes the listener reachable on the container network. Keep the network private, keep the host binding on `127.0.0.1`, and do not forward the service. Temporary demo directories disappear on container recreation. Committed history stays in the history volume.

## Mount an existing project

The optional [workspace override](../compose.workspace.yaml) replaces the workspace volume with a writable bind mount. Commands and recovery will change real files. Pick an existing project directory and use a unique Compose project name per workspace to keep histories separate. Avoid switching mounts under a running service.

On Linux or WSL, set the path and match the account that owns the project before the first build. Use a regular user with a nonzero UID and GID.

```sh
export AGENTLENS_WORKSPACE=/absolute/path/to/project
export AGENTLENS_UID=$(id -u)
export AGENTLENS_GID=$(id -g)
export AGENTLENS_IMAGE=agentlens:my-project
docker compose -p my-project -f compose.yaml -f compose.workspace.yaml up --build --detach --wait
```

On macOS with Docker Desktop, set the absolute workspace path in your shell and use the default container UID and GID. On Windows with Docker Desktop, use PowerShell in Linux container mode.

```powershell
$env:AGENTLENS_WORKSPACE = 'C:\Users\you\projects\example'
docker compose -p my-project -f compose.yaml -f compose.workspace.yaml up --build --detach --wait
```

For subsequent commands, keep the same project name, file arguments, and environment.

```sh
docker compose -p my-project -f compose.yaml -f compose.workspace.yaml exec agentlens agentlens snapshot
docker compose -p my-project -f compose.yaml -f compose.workspace.yaml exec agentlens agentlens history
docker compose -p my-project -f compose.yaml -f compose.workspace.yaml down
```

The service runs as an unprivileged user. The default UID and GID are both 1000. Changing build arguments does not change ownership of existing volumes. If access fails, check the project permissions and volume owner. On Docker Desktop check file sharing for the selected directory. Host edits may reach the container with a delay. File identity and permission behavior can differ across shared filesystems. Test recovery on a disposable copy before relying on a particular mount. The service records observed changes and cannot identify every writer.

## Test and publish

The [GitHub Actions workflow](../.github/workflows/ci.yml) runs for pull requests, pushes to `main`, manual checks, and version tags. It runs the Linux suite on Python 3.11 through 3.14. Separate [GitHub-hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) build the image on AMD64 and ARM64. Each runs the [Compose smoke test](../tests/docker_smoke.py), which creates a unique disposable project, checks the service account, runs a command, recreates the container, verifies history and performs a confirmed undo.

To reproduce the container check locally, use the same image name for the build and smoke test.

```sh
docker compose build
python3 tests/docker_smoke.py --dashboard
```

The test checks the dashboard HTML, bundled assets, project license, frontend notices and installed wheel licenses. It also checks [MCP queries](mcp.md) after recreating the container. Omit `--dashboard` to skip publishing the port when it is already in use. The Python 3.13 CI job also runs the official Inspector CLI and the dashboard smoke test in Chromium. All CI sessions use disposable fixtures. See the [validation record](validation.md) for the separate opt-in real CLI check.

Only pushing a tag matching `vMAJOR.MINOR.PATCH`, for example `v0.1.0`, enables publication. After all checks pass, the publish job loads the two tested image archives and uses the workflow's [GitHub token](https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images) to push them to GHCR. It combines them into a [multi-platform image](https://docs.docker.com/reference/cli/docker/buildx/imagetools/create/) under the version tag. The registry name follows the lowercase repository path. The workflow leaves `latest` untouched. Repository settings must allow package writes, and package visibility determines who can pull.

Once a version has been published, set `AGENTLENS_IMAGE` to the corresponding tag, for example `ghcr.io/yanjiang00/agentlens:v0.1.0`. Run `docker compose up --no-build --pull always --detach --wait` to use that image. Custom UID and GID settings require a local build.
