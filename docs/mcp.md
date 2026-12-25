# Read-only MCP server

To monitor tools exposed by another local server, see the [stdio proxy guide](mcp-proxy.md).

Use AgentLens from a local MCP client to inspect a controlled session and decide whether to review a file in the dashboard. The server uses the [official Python SDK](https://github.com/modelcontextprotocol/python-sdk) over standard input and output. It opens no listening port and makes no model calls. The service can be stopped while inspecting committed history.

## Connect a client

Install the [service dependencies](../README.md#run-a-controlled-session) and record a session with `agentlens run`. Use the same project and data directory for the MCP process. A manual snapshot alone has no session. A web demo uses its own temporary directory, shown below its session name.

From the AgentLens checkout, the launch command is

```sh
.venv/bin/python -m agentlens --workspace /absolute/project mcp
```

This process waits for protocol messages. Configure the client to start it. The following Linux example uses `env` to change to the trusted checkout so it works even when the client starts in a different directory. Replace both absolute paths. For a custom store, insert `"--data-dir", "/absolute/private/history"` before `"mcp"`.

```json
{
  "mcpServers": {
    "agentlens": {
      "command": "/usr/bin/env",
      "args": [
        "--chdir=/absolute/AgentLens",
        ".venv/bin/python", "-m", "agentlens",
        "--workspace", "/absolute/project", "mcp"
      ]
    }
  }
}
```

For a running [Compose service](docker.md), start the following command from the checkout. The default container workspace is `/workspace`. Keep the pseudo-terminal disabled for stdio.

```sh
docker compose exec -T agentlens agentlens mcp
```

## Inspect a session

1. Call `list_agents` with `{}`. Each item represents one controlled session. Choose its `id`. Set `active_only` to `true` for sessions with no recorded end. An interrupted or unverified session can appear here. This tool does not sample the OS.
2. Call `get_session_history` with `{"session_id":1}` to read activity from the baseline onward. Use `get_file_changes` with the same argument to see creation, modification and deletion events. Use the actual session ID returned by step 1.
3. For a file event with ID 5, call `preview_rollback` with `{"session_id":1,"event_id":5}`. The event ID differs from its checkpoint IDs. The response describes a proposed `delete`, `restore` or `overwrite`, the relative path, checkpoint direction and byte counts. A missing file version has a null size.
4. Review the current state again in the dashboard or CLI before confirming locally. Preview results are advisory and cannot be submitted for execution.

All three list tools accept `after` (exclusive ID, default 0) and `limit` (1–100, default 50). Results are in increasing ID order. Pass a non-null `next_after` as `after` to continue. An empty page has `items: []`. Session and event IDs are independent.

## Access and privacy

- Only the launcher selects the workspace and history directory. Tool inputs cannot supply paths, checkpoint pairs or confirmation flags. Another workspace's session is reported as missing. Restart the MCP server if the project directory is replaced.
- The server reads an existing store. It does not initialize a database, read `service.token`, reconcile processes or write recovery records. If history is unavailable, check the project path, the data directory and its private permissions.
- Previews check overlapping active or unverified sessions, exclusions, live file state and saved contents. A conflict or missing data returns a tool error. There is no tool to launch, stop, export, confirm or undo.
- File names, process names and session metadata reach the client. Paths and file data may contain untrusted text. A client may send results to a remote model. Use a client you trust and grant access only to the project you intend to share.
- To share reverse diff content, the local operator can append `--include-diffs` after `mcp` and restart the client connection. The default omits the `reverse_diff` field. Binary and non-printable content and files over 128 KiB per side get metadata only. Excluded files have no recoverable event.
- These limits apply to the MCP interface. Other shell or file permissions granted to a client remain independent. Checkpoint comparisons show observed changes and cannot identify the writer.

## Verify without a model

From the repository root, use the installed Python dependencies for the SDK client tests.

```sh
.venv/bin/python -m unittest discover -s tests -p test_mcp.py -v
```

The [Inspector smoke test](../scripts/validate_mcp.py) starts a temporary mock project and uses the [official Inspector CLI](https://github.com/modelcontextprotocol/inspector) to check discovery, all four tools and two error cases. It uses an in-memory Inspector secret store. The following commands reproduce the tested setup on Linux x86_64 without changing the project's frontend dependencies.

```sh
tools=$(mktemp -d)
npm install --prefix "$tools" --ignore-scripts --no-audit --no-fund \
  @modelcontextprotocol/inspector@2.20.0 node-linux-x64@22.23.4
PATH="$tools/node_modules/.bin:$PATH" .venv/bin/python -m scripts.validate_mcp
```

The temporary npm directory can be removed afterward. On other architectures, use the matching Node distribution and place the Inspector binary on PATH. Only the test runner needs Inspector. The server requires Python dependencies only.
