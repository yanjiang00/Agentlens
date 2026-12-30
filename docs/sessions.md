# Record and inspect a session

[Documentation](README.md) · [Install AgentLens](installation.md) · [Restore files](recovery.md)

Use the installed command `agentlens-rewind` in place of `python3 -m agentlens` or `.venv/bin/python -m agentlens` in the examples below. Commands using `scripts/` require a source checkout.

## Try the dashboard

Run `agentlens-rewind start` to open the dashboard. Keep the first terminal open and press Ctrl+C after your sessions finish. Running the command again opens another tab on the same service. Use `agentlens-rewind start --no-browser` to print a private link. See the [installation guide](installation.md) for troubleshooting, uninstallation and building a wheel.

For a source checkout, build the interface with Node.js 22.12+ and npm. Start the Python service from the repository root. For a container, follow the [Docker dashboard instructions](docker.md#open-the-dashboard).

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm --prefix web ci
npm --prefix web run build
.venv/bin/python -m agentlens start
```

Open the link once within 60 seconds. Keep it private. Refreshing the tab preserves access. After restarting the service, request a new link to view the same history.

1. Select **Run demo**. A mock agent changes four files in a new temporary project over about five seconds.
2. Check **Output** for the mock agent's progress, **Activity** for the timeline and **Exclusions** for paths outside the latest checkpoint.
3. After the process exits, open **File changes** and select **View diff** on `draft.txt`. Choose **Preview undo**, check the full path and reverse diff, then select **Restore file**. The activity feed records the verified result.
4. To try [batch undo](batch-undo.md), check `config.json` and `tests/test_pricing.py`. Select **Review undo**. Expand each entry to see the proposed overwrite and deletion. Choose **Back to selection** to cancel or **Undo 2 files** to apply both changes.

The web demo leaves its temporary directory in place for recovery until you or the OS remove it. Historical diffs remain readable from the store. Undo needs the original workspace. By default the browser can start only the demo. You can also launch trusted commands with the [CLI](#run-a-controlled-session).

![Four changes and six checkpoints in a mock session](dashboard.png)

## Launch a local agent

Select **New session** to see which CLIs the service found. Detection checks executable paths at startup without running the tools or checking login. For a CLI installed on your host, use the native Linux service. The Docker image only sees programs installed inside the container.

To enable launches, start the service with a trusted project directory. Wait for active sessions to finish if you need to restart it. Use a disposable project for the first run.

```sh
agentlens-rewind start --allow-workspace /absolute/path/to/project
```

Repeat `--allow-workspace` to offer more projects. To use a trusted installation outside the service's PATH, append e.g. `--agent-path gemini=/absolute/path/to/gemini`. Restart after installing or updating a CLI. For a source checkout, replace `agentlens-rewind` with `.venv/bin/python -m agentlens`.

1. Select an agent and workspace, then enter a task. Keep secrets out of the task. It is visible in process arguments and the agent may send it to a provider.
2. Select **Review launch**. Check the directory and every argument. Select **Start session** within 60 seconds to confirm.
3. Inspect **File changes**, the exit code and any [live output](#watch-live-output) you enabled. A zero exit code alone cannot establish that the agent completed the task.

| Profile | Fixed arguments before the single task argument |
| --- | --- |
| Codex | `exec --ephemeral --sandbox workspace-write` |
| Claude Code | `--no-session-persistence -p` |
| Gemini CLI | `-p` |

**Only grant access to trusted users and projects.** Every connected dashboard can submit tasks to available agents in approved directories until the service stops. Restart without grants to disable launches. These directories determine where commands start and what AgentLens observes. Agents inherit the service environment, permissions and existing account access. They may use paid quota or act outside the project. File recovery cannot reverse external actions.

These are experimental non-interactive profiles. CLI versions, sign-in and tool permission settings affect results. See the [validation record](validation.md) for what has been tested.

## Find local processes and pause a session

Open **Processes** in the top bar to see possible Codex, Claude Code and Gemini CLI processes outside controlled sessions. The panel refreshes while open. It shows the PID, Linux process status, CPU and memory. CPU needs two samples. You can also request one snapshot with `python3 -m agentlens processes`.

The list is read-only. By default, AgentLens checks executable identities and exact process names for the service user without reading command arguments. Name matches can be ambiguous. No discovery history is saved. In Docker the list covers processes inside the container.

Some npm-installed CLIs appear as `node`. To [include registered Node scripts](processes.md), start the native service with the following option. Keep any existing workspace grants and executable overrides you still need.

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

![A paused mock session with file monitoring active and an entry in Activity](paused.png)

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

![AgentLens Output tab showing the mock agent's progress](output.png)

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

The container supervises commands launched inside it. It cannot manage an agent already running on your host. See the [Docker guide](docker.md) to mount a project, work with file permissions, or inspect a session and undo a change.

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

The service binds to loopback on port 8765. Use `--port` before the subcommand in both terminals to change it. See the [API and event feed](architecture.md#5-local-api) for access and pagination.

## Inspect MCP tool calls

The [local stdio proxy](mcp-proxy.md) records the tool name, server label, elapsed time and observed outcome for calls routed through it. Arguments and response bodies stay out of the proxy history. Other agent activity is outside its view.

With the service running, try two calls from the repository root without a model or API key.

```sh
project=$(mktemp -d)
python3 -m agentlens --workspace "$project" run -- \
  "$PWD/.venv/bin/python" -I "$PWD/scripts/demo_proxy.py"
```

In the new session, open **Tool calls** to see `list_agents` and `get_session_history`. To observe an existing server, [wrap its command in the client's configuration](mcp-proxy.md#wrap-an-existing-server) and launch the client through AgentLens. A tool call near a file change cannot prove who changed the file.

## Review session alerts

Open **Alerts** in a controlled session to see bursts of file changes, sustained CPU or memory use, repeated tool failures and possible tool loops. Tool alerts require the [MCP proxy](mcp-proxy.md). Follow a file or tool alert to the event that triggered it. These [local rules](alerts.md) never pause a command, stop it or undo changes.

Open **Alert rules** in the sidebar to adjust thresholds, durations and cooldown or turn individual rules off. **Save rules** applies changes to future sessions in this local store. Choose **Alerts → Session rules** to inspect the settings a session started with. You can also [configure alerts in the CLI](alerts.md#configure-alerts-in-the-cli).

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

The client communicates over stdio. It can call `list_agents`, `get_session_history`, `get_file_changes` and `preview_rollback`. File contents are hidden by default. Launch, stop and recovery execution stay outside MCP. See the [MCP guide](mcp.md) for client configuration, Docker and Inspector checks.
