# AgentLens

Inspect file changes during a coding session and undo a change after reviewing the diff.

**M7.1 technical preview · Linux · Python 3.11–3.14 · Docker for AMD64 and ARM64**

Run a non-interactive command through the local service to capture a baseline, observe changes, and save a final checkpoint. Review the timeline, compare file versions, and confirm undo in the local dashboard or terminal. A [read-only MCP server](docs/mcp.md) lets a local client inspect one workspace. No model key or AI account is required.

## Install the Linux preview

Download and unzip the `agentlens-rewind-linux` artifact from a [successful main branch build](https://github.com/yanjiang00/Agentlens/actions/workflows/ci.yml?query=branch%3Amain) for M7.1 or later. In the directory containing the wheel, with [pipx](https://pipx.pypa.io/) on PATH, run

```sh
pipx install ./agentlens_rewind-*.whl && agentlens-rewind demo
```

Type `yes` to restore one file in a temporary project. The wheel includes the dashboard. No Node.js, Docker or model account is needed. This preview has no PyPI release. The package named `agentlens` on PyPI belongs to another project.

![AgentLens showing four observed file changes and six checkpoints in a mock session](docs/dashboard.png)

## Try the dashboard

With the wheel installed, run `agentlens-rewind serve` in one terminal and `agentlens-rewind dashboard` in another. Open the private link and select **Run demo**. See the [installation guide](docs/installation.md) for troubleshooting, uninstallation and building a wheel.

For a source checkout, build the interface with Node.js 22.12+ and npm. Start the Python service from the repository root. For a container, follow the [Docker dashboard instructions](docs/docker.md#open-the-dashboard).

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run build
.venv/bin/python -m agentlens serve
```

In another terminal at the repository root, print a private link.

```sh
python3 -m agentlens dashboard
```

Open the link once within 60 seconds. Keep it private. Refreshing the tab preserves access. After restarting the service, request a new link to view the same history.

1. Select **Run demo**. A mock agent changes four files in a new temporary project over about five seconds.
2. Check **Output** for the mock agent's progress, **Activity** for the timeline and **Exclusions** for paths outside the latest checkpoint.
3. After the process exits, open **File changes** and select **View diff** on `draft.txt`. Choose **Preview undo**, check the full path and reverse diff, then select **Restore file**. The activity feed records the verified result.
4. To try [batch undo](docs/batch-undo.md), check `config.json` and `tests/test_pricing.py`. Select **Review undo**. Expand each entry to see the proposed overwrite and deletion. Choose **Back to selection** to cancel or **Undo 2 files** to apply both changes.

The web demo leaves its temporary directory in place for recovery until you or the OS remove it. Historical diffs remain readable from the store. Undo needs the original workspace. By default the browser can start only the demo. You can also launch trusted commands with the [CLI](#run-a-controlled-session).

## Launch a local agent

Select **New session** to see which CLIs the service found. Detection checks executable paths at startup without running the tools or checking login. For a CLI installed on your host, use the native Linux service. The Docker image only sees programs installed inside the container.

To enable launches, start the service with a trusted project directory. Wait for active sessions to finish if you need to restart it. Use a disposable project for the first run.

```sh
.venv/bin/python -m agentlens serve --allow-workspace /absolute/path/to/project
```

Repeat `--allow-workspace` to offer more projects. To use a trusted installation outside the service's PATH, append e.g. `--agent-path gemini=/absolute/path/to/gemini`. Restart after installing or updating a CLI. Run `python3 -m agentlens dashboard` in another terminal for a new link.

1. Select an agent and workspace, then enter a task. Keep secrets out of the task. It is visible in process arguments and the agent may send it to a provider.
2. Select **Review launch**. Check the directory and every argument. Select **Start session** within 60 seconds to confirm.
3. Inspect **File changes**, the exit code and any [live output](#watch-live-output) you enabled. A zero exit code alone cannot establish that the agent completed the task.

| Profile | Fixed arguments before the single task argument |
| --- | --- |
| Codex | `exec --ephemeral --sandbox workspace-write` |
| Claude Code | `--no-session-persistence -p` |
| Gemini CLI | `-p` |

**Only grant access to trusted users and projects.** Every connected dashboard can submit tasks to available agents in approved directories until the service stops. Restart without grants to disable launches. These directories determine where commands start and what AgentLens observes. Agents inherit the service environment, permissions and existing account access. They may use paid quota or act outside the project. File recovery cannot reverse external actions.

These are experimental non-interactive profiles. CLI versions, sign-in and tool permission settings affect results. See the [validation record](docs/validation.md) for what has been tested.

## Find local processes and pause a session

Open **Processes** in the top bar to see possible Codex, Claude Code and Gemini CLI processes outside controlled sessions. The panel refreshes while open. It shows the PID, Linux process status, CPU and memory. CPU needs two samples. You can also request one snapshot with `python3 -m agentlens processes`.

The list is read-only. By default, AgentLens checks executable identities and exact process names for the service user without reading command arguments. Name matches can be ambiguous. No discovery history is saved. In Docker the list covers processes inside the container.

Some npm-installed CLIs appear as `node`. To [include registered Node scripts](docs/processes.md), start the native service with the following option. Keep any existing workspace grants and executable overrides you still need.

```sh
.venv/bin/python -m agentlens serve --match-node-scripts
```

This opts into comparing the Node launch name and first script argument against known paths. The scanner stops before later task arguments. Open **Processes** and expand the matching status to see which CLI profiles are eligible. A script match grants no controls or file access.

To try the controls without a model, click **Run demo**, then **Pause** while the mock agent runs. Check **Activity** for the pause event. Select **Resume** to continue or **Stop** to request termination. The CLI accepts the AgentLens **session ID** shown in the dashboard. For example, for session 7 you can run

```sh
python3 -m agentlens pause 7
python3 -m agentlens resume 7
```

Pausing holds verified members of the original Linux session. Detached processes, network requests and remote work may continue. File monitoring stays active and recovery stays locked. Resume the session before shutting down the service. A helper attempts to release paused processes if the service exits. Pause requires Linux pidfd support and permission to signal the session members.

![A paused mock session with file monitoring active and an entry in Activity](docs/paused.png)

## Watch live output

The demo shares its progress automatically. For a real session, check **Show live output** before reviewing the launch or pass `--show-output` after `run` in the CLI. This example needs a running service and uses a temporary project.

```sh
project=$(mktemp -d)
python3 -m agentlens --workspace "$project" run --show-output -- python3 -u -c '
import sys, time
print("Starting a local check")
time.sleep(2)
print("Sample warning", file=sys.stderr)'
```

Open the session's **Output** tab. Standard error appears in amber. Scroll up to pause automatic scrolling or select **Follow latest** to resume. Programs can buffer their own output. The view is read-only and cannot answer interactive prompts.

**Output can contain credentials and prompts.** Sharing is off by default for real sessions. When enabled, every authorized dashboard can read the text without secret redaction. AgentLens keeps up to 65,536 characters or 512 chunks per session, whichever limit comes first. The service retains active streams and the last eight completed captures in memory. Restarting clears the service buffers. Files written by an agent may separately enter checkpoint history.

![AgentLens Output tab showing the mock agent's progress](docs/output.png)

## Try it in a temporary workspace

From the repository root, run

```sh
python3 -m agentlens demo
```

The demo captures a baseline, runs a mock agent in a separate process, and shows three changes. It then previews the reverse diff for `main.py`. Type `yes` to restore just that file or press Enter to cancel. The temporary workspace and its history are removed on exit. The demo needs no network access, model key, or AI account.

## Run with Docker Compose

Use Docker Engine on Linux or Docker Desktop in Linux container mode on macOS and Windows. From the repository root, build and start a local service with a private workspace and persistent history.

```sh
docker compose up --build --detach --wait
docker compose exec agentlens agentlens run -- python -I -c "open('hello.txt', 'w').write('Hello from AgentLens')"
docker compose exec agentlens agentlens sessions
```

The first `agentlens` in each exec command selects the service. The second runs the CLI inside it. Use the returned session ID with `docker compose exec agentlens agentlens events 1`. Run `docker compose down` when your sessions have finished. The named volumes retain the workspace and history.

The container supervises commands launched inside it. It cannot manage an agent already running on your host. See the [Docker guide](docs/docker.md) to mount a project, work with file permissions, or inspect a session and undo a change.

## Run a controlled session

The demo above and manual checkpoint commands use only the standard library. For controlled sessions, install the service dependencies and start the listener from the repository root in one terminal.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m agentlens serve
```

In another terminal at the repository root, try a short command in a fresh directory. The example creates a persistent checkpoint history in the default data directory.

```sh
project=$(mktemp -d)
echo original > "$project/note.txt"
python3 -m agentlens --workspace "$project" run -- python3 -I -c 'from pathlib import Path
import time
Path("note.txt").write_text("first edit\n")
time.sleep(3)
Path("note.txt").write_text("second edit\n")'
python3 -m agentlens sessions
```

`run` returns the session as JSON as soon as the command starts. Check `sessions` again after the command exits. Use the actual `id` for `events`, and the `baseline` and `final` checkpoint IDs for `diff` and `undo`. The following example assumes session 1 and checkpoints 1 and 3.

```sh
python3 -m agentlens events 1
python3 -m agentlens --workspace "$project" diff 1 3 note.txt
python3 -m agentlens --workspace "$project" undo 1 3 note.txt
```

- To stop a running session, use `python3 -m agentlens stop 1`. If it still runs after three seconds, you can explicitly request `stop 1 --force`. The service never escalates automatically.
- Commands inherit the service's environment and run without interactive input. Output is discarded unless enabled for the session. Launch only trusted commands. A process that creates a new OS session may escape tracking.
- Use the same data directory for every command. Each store rejects overlapping active workspaces and blocks in-place undo while a session is active or unverified. Separate stores cannot coordinate these checks.
- Stop managed commands before closing the service with Ctrl+C. The service sends no termination signal on shutdown, but closing a captured output pipe can interrupt a writer. On restart, `sessions` checks for survivors and marks interrupted runs. Commands are never replayed.
- A `degraded` session has a gap in protection. Inspect `detail` and the event history. If `final` is null, the service has no verified end checkpoint.

The service binds to loopback on port 8765. Use `--port` before the subcommand in both terminals to change it. See the [API and event feed](docs/architecture.md#5-local-api) for access and pagination.

## Inspect MCP tool calls

The [local stdio proxy](docs/mcp-proxy.md) records the tool name, server label, elapsed time and observed outcome for calls routed through it. Arguments and response bodies stay out of the proxy history. Other agent activity is outside its view.

With the service running, try two calls from the repository root without a model or API key.

```sh
project=$(mktemp -d)
python3 -m agentlens --workspace "$project" run -- \
  "$PWD/.venv/bin/python" -I "$PWD/scripts/demo_proxy.py"
```

In the new session, open **Tool calls** to see `list_agents` and `get_session_history`. To observe an existing server, [wrap its command in the client's configuration](docs/mcp-proxy.md#wrap-an-existing-server) and launch the client through AgentLens. A tool call near a file change cannot prove who changed the file.

## Review session alerts

Open **Alerts** in a controlled session to see bursts of file changes, sustained CPU or memory use, repeated tool failures and possible tool loops. Tool alerts require the [MCP proxy](docs/mcp-proxy.md). Follow a file or tool alert to the event that triggered it. These [local rules](docs/alerts.md) never pause a command, stop it or undo changes.

Open **Alert rules** in the sidebar to adjust thresholds, durations and cooldown or turn individual rules off. **Save rules** applies changes to future sessions in this local store. Choose **Alerts → Session rules** to inspect the settings a session started with. You can also [configure alerts in the CLI](docs/alerts.md#configure-alerts-in-the-cli).

To try two alerts offline with the default settings, run this from the repository root with the service running.

```sh
project=$(mktemp -d)
.venv/bin/python -m agentlens --workspace "$project" run -- \
  "$PWD/.venv/bin/python" -I "$PWD/scripts/demo_proxy.py" --alerts
```

The demo intentionally retries a missing session and repeats a read-only query. After it exits, open **Alerts** or run `.venv/bin/python -m agentlens events SESSION_ID --alerts` with the returned ID.

## Connect an MCP client

After recording a controlled session, configure your client to run the following command from the AgentLens repository. Replace the project path with the workspace used for that session.

```sh
.venv/bin/python -m agentlens --workspace /absolute/path/to/project mcp
```

The client communicates over stdio. It can call `list_agents`, `get_session_history`, `get_file_changes` and `preview_rollback`. File contents are hidden by default. Launch, stop and recovery execution stay outside MCP. See the [MCP guide](docs/mcp.md) for client configuration, Docker and Inspector checks.

## Capture checkpoints manually

Choose a small local project and pause other writers before each snapshot and throughout recovery. Run the first command before starting your agent. Run the remaining commands after it exits. Replace the sample path, checkpoint IDs, and filename with your own.

```sh
python3 -m agentlens --workspace /path/to/project snapshot

python3 -m agentlens --workspace /path/to/project snapshot
python3 -m agentlens --workspace /path/to/project history
python3 -m agentlens --workspace /path/to/project diff 1 2
python3 -m agentlens --workspace /path/to/project undo 1 2 main.py
```

`undo 1 2 main.py` restores the file from checkpoint 1 only if the current content and basic permissions match checkpoint 2. A file created between checkpoints will be deleted on confirmation. A deleted file can be restored if its parent directory still exists. Review the preview and type `yes` within two minutes. If a recovery is interrupted, run `history` to check the observed result.

### Recover several files or export a copy

In the dashboard, open **File changes** for a finished session. Check up to 50 distinct files across pages and choose **Review undo**. Each selection reverses one recorded change, so the files can use different checkpoint pairs. Review the paths, actions and order before confirming. The [batch undo guide](docs/batch-undo.md) explains conflicts and interrupted writes.

![Review three selected changes before confirming batch undo](docs/batch-undo.png)

The CLI accepts multiple paths from the same checkpoint pair. Review each reverse diff and confirm once. The service verifies all selected files and their backups before changing the first one. It applies paths in the order shown. A later failure leaves earlier changes in place and stops the batch. Check `history` for verified, interrupted and unattempted entries. The combined preview limit is 2 MiB.

```sh
python3 -m agentlens --workspace "$project" undo 1 3 note.txt src/main.py
python3 -m agentlens --workspace "$project" history
```

If a manual edit conflicts with an undo, use **Download checkpoint** in the file diff to save the previous version. For a specific checkpoint, export to a new file in an existing directory outside the project and history store. This command writes a private copy (mode 0600) and refuses an existing destination.

```sh
python3 -m agentlens --workspace "$project" export 1 note.txt "$HOME/note.original.txt"
```

### Coverage and storage

- Checkpoints record states at scan time. They can miss intermediate writes and cannot identify the writer or reverse external actions such as database updates.
- The scanner includes untracked files. It skips symbolic links, files with multiple hard links, special files, and [excluded names](agentlens/workspace.py) such as `.git`, `.env`, and `node_modules`. Review the exclusions before using sensitive projects. Backups are unencrypted.
- The default store is `~/.local/share/agentlens`. To change it, pass `--data-dir /private/path` before the command each time. Use a dedicated directory outside the workspace with mode `0700`.
- Add optional exclusions in `exclude.txt` inside the store, one UTF-8 filename pattern per line. For example, put `*.sqlite` and `private` on separate lines. Each pattern matches a file or directory name at any depth. Slashes are rejected. The built-in rules stay active. Check **Exclusions** after a snapshot. New rules leave previously stored content intact.
- Limits are 10 MiB per file, 10,000 files per checkpoint, and 1 GiB of stored content. A failed scan can leave unreferenced content. AgentLens never deletes history automatically.
- Keep other editors, builds, and agents idle during recovery. AgentLens checks for intervening edits but cannot lock out external writers. It restores file contents and basic permission bits. Ownership, timestamps, ACLs, and extended attributes are outside this preview's scope.

### Manage local storage

Open **Local storage** at the bottom of the sessions sidebar. Review the content budget, database size and available checkpoints across all workspaces. Finish all controlled sessions before cleanup.

| Option | Effect after confirmation |
| --- | --- |
| **Review unused content** | Remove verified files that no checkpoint references. All checkpoints remain available. |
| **Review session** | Permanently release eligible checkpoints from the selected session. File events remain visible. Diffs, exports and undo that need a released checkpoint become unavailable. |

These commands show usage and previews without applying changes. Substitute the ID of an ended session for `SESSION_ID`.

```sh
python3 -m agentlens storage
python3 -m agentlens cleanup
python3 -m agentlens cleanup --session SESSION_ID
```

Add `--apply` to a cleanup command to review the plan again and confirm with `yes`. [Check the cleanup rules](docs/storage.md) and export anything you might need before releasing checkpoints. Workspace files stay unchanged.

### Back up data, clean up or uninstall

1. Stop controlled tasks, close the service and finish any CLI operations. Export individual files as needed. For a full offline backup, copy the private data directory as a unit, including `history.sqlite3`, `blobs/` and any rules. Keep permissions private. History uses the original workspace path, device and inode. Moving a project can prevent in-place recovery.
2. To uninstall the source checkout, preserve your own changes first. Remove the checkout and its generated `.venv`, `web/node_modules` and `agentlens/static` directories. This installation creates no background startup service. The history store is separate.
3. Keep the store for future use or delete only the dedicated AgentLens directory after verifying your backup. Removing the store destroys the local recovery history. Do not delete individual blobs, which may be shared across checkpoints. Remove temporary web demo projects only after checking the exact paths shown in their sessions. For containers, see [volume cleanup](docs/docker.md#start-with-an-isolated-workspace).

## Run the tests

With the service dependencies installed, run the full suite. Integration tests bind temporary loopback ports and use disposable workspaces.

```sh
.venv/bin/python -m unittest discover -s tests -v
```

For just the standard-library checkpoint tests, run `python3 -m unittest discover -s tests -p test_checkpoints.py`.

For the optional browser smoke test, build the dashboard first and keep `node` on PATH. The test starts its own service with disposable storage and a local Node fixture.

```sh
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/dashboard_smoke.py
```

## Principles

- **Local first:** run on your own machine, with no account required.
- **No model API key required:** core features do not call language models. Your existing agents retain their own authentication, subscriptions, and usage costs.
- **No telemetry by default:** keep data on your machine and make backup coverage, omissions, and monitoring interruptions visible.
- **Controlled sessions first:** establish reliable session records and file recovery before expanding process discovery, MCP support, and platform coverage.

## First release workflow

Select a workspace → capture a baseline → launch a controlled process → save observed file versions → inspect diffs → stop the process → preview and confirm recovery.

The [M4 validation record](docs/validation.md) covers an authenticated non-interactive CLI invocation, a controlled stop, a failed output write and verified recovery. A separate [offline Gemini CLI replay](docs/validation.md#gemini-cli-offline-replay) exercises the real file tool using synthetic model responses. This preview does not claim general compatibility with interactive agents.

## Documentation

| Document | Contents |
| --- | --- |
| [Installation](docs/installation.md) | Linux wheel, pipx, troubleshooting, local builds and installation checks |
| [Product scope](docs/product-scope.md) | Target users, first release features, limitations, and acceptance scenarios |
| [Architecture](docs/architecture.md) | Components, data flow, snapshots, and recovery constraints |
| [Batch undo](docs/batch-undo.md) | Select changes across pages, verify results and handle conflicts |
| [Process discovery](docs/processes.md) | Read-only matches, npm entry points and privacy limits |
| [Alert rules](docs/alerts.md) | Default thresholds, session settings and CLI configuration |
| [Storage management](docs/storage.md) | Usage, cleanup previews, shared content and interrupted cleanup |
| [Read-only MCP](docs/mcp.md) | Workspace selection, tool arguments, preview privacy and Inspector tests |
| [Validation](docs/validation.md) | Live CLI fixture, mock acceptance checks, timing and dependency notices |
| [Docker and CI/CD](docs/docker.md) | Container workflows, platform limits, tests, and versioned image publishing |
| [Roadmap](docs/roadmap.md) | Milestones with acceptance criteria |
| [Repository research](docs/repository-research.md) | Sources, useful design ideas, and their application to this project |

## License

Licensed under the [MIT License](LICENSE).
