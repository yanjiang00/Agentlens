# Observe local MCP tool calls

Configure a controlled client to start the AgentLens proxy in place of its existing stdio command. The proxy starts one local server and relays messages in both directions. The original client and server still negotiate their protocol version and capabilities. AgentLens does not need a model, provider account or model API key.

## Try two calls offline

Start the [local dashboard](../README.md#try-the-dashboard) and leave the service running. In another terminal at the repository root, run

```sh
project=$(mktemp -d)
python3 -m agentlens --workspace "$project" run -- \
  "$PWD/.venv/bin/python" -I "$PWD/scripts/demo_proxy.py"
```

Open the new session and choose **Tool calls**. The [example client](../scripts/demo_proxy.py) uses the official Python SDK to discover the tools on the [read-only server](mcp.md), then calls `list_agents` and `get_session_history`. Expect two successful calls. Discovery and initialization do not count as calls. Use `python3 -m agentlens events SESSION_ID` to see the same events in the terminal.

If using a custom history store, supply the same `--data-dir /absolute/history` before `run` and after `demo_proxy.py`. The client and proxy both need access to the store. A custom service port is needed only for the launcher and dashboard commands.

![Two successful calls from the local example](proxy.png)

## Wrap an existing server

For a client using an MCP servers JSON configuration, replace its server entry with the following shape. Keep the existing server executable and each of its arguments after the `--` separator. Replace the example paths and use a public label.

```json
{
  "mcpServers": {
    "project-tools": {
      "command": "/absolute/AgentLens/.venv/bin/python",
      "args": [
        "-I", "/absolute/AgentLens/scripts/agentlens_cli.py",
        "proxy", "--label", "project-tools", "--",
        "/absolute/path/to/your-mcp-server", "--project", "/absolute/project"
      ]
    }
  }
}
```

The [checkout entry point](../scripts/agentlens_cli.py) preserves the working directory. Supply `"--data-dir", "/absolute/history"` before `"proxy"` for a custom store. From the repository root the equivalent direct command is

```sh
.venv/bin/python -m agentlens proxy --label project-tools -- /absolute/path/to/your-mcp-server --project /absolute/project
```

Let the client launch this command. It expects protocol messages on stdin. Start the client through **New session** or `agentlens run` with its existing MCP configuration enabled. The proxy inherits the environment the client supplies to it and launches the original command without a shell. Only wrap trusted executables. The target server keeps its own permissions, network access, authentication and costs. Proxying a write-capable server keeps those capabilities intact.

In Docker, use `agentlens proxy --label local-history -- agentlens mcp` as a child of a client running in the controlled container session. The included command wrapper starts from the application directory. Use absolute target paths. A separate `docker compose exec` process has no controlled ancestor.

## What appears in history

- At startup the proxy matches the nearest active controlled ancestor, including itself, by Linux PID, boot ID and process start ticks in the selected store. It does not accept a session ID from the client. If the store is unavailable or no session matches, it warns on stderr and relays without logging.
- Each observed outcome produces one `mcp_call` event. Its event ID identifies the record. The metadata includes the server label, tool name, outcome and elapsed milliseconds measured on a monotonic clock. The displayed time is the event recording time. The dashboard count is absent until a proxy starts. Zero means no outcomes have been recorded yet.
- Labels and tool names are public metadata. Use 1–128 ASCII letters, digits, dots, underscores or hyphens. Other tool names are recorded as `[unrecognized]`. Request IDs are matched in memory. Arguments, response bodies, error messages and cancellation reasons are omitted from proxy history.
- The server's stderr is inherited separately. A client can log sensitive data to stderr, output or files. If enabled, [live output](../README.md#watch-live-output) can expose this text. Checkpoints may contain files written by either process.
- The event history covers only this connection. Events near a file change cannot identify its author. A stopped proxy, logging failure or abrupt process exit can leave gaps. If a database write fails or the bounded queue fills, the proxy warns on stderr and continues forwarding.

## Protocol coverage

The reference behavior comes from the MCP [stdio transport](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports), [cancellation](https://modelcontextprotocol.io/specification/2025-11-25/basic/utilities/cancellation) and [tool results](https://modelcontextprotocol.io/specification/2025-11-25/server/tools). See the [validation record](validation.md) for tested versions.

| Traffic or condition | Behavior |
| --- | --- |
| Local stdio | Forward original UTF-8 bytes for newline-delimited JSON-RPC 2.0 objects, including CRLF. One server per proxy |
| Initialization, discovery, notifications and reverse requests | Forward without counting them. Client and server choose the version |
| Concurrent ordinary `tools/call` requests | Correlate integer and string IDs separately. Responses may arrive out of order |
| Tool response | `success` for a content result, `tool_error` for `isError: true`, `rpc_error` for a JSON-RPC error, `invalid_result` for an unrecognized result |
| Client cancellation | `cancel_requested` at the notification. The server may continue processing |
| Observation deadline | `timeout` after 300 seconds by default. Set `--timeout` to 1–86,400 seconds. Late replies still reach the client. Neither timeout nor cancellation creates a second record |
| Deferred task | `task_accepted` for a task handle. The proxy does not follow the eventual task result |
| Disconnect or server exit | Pending calls become `interrupted`. Activity shows the proxy lifecycle and transport errors separately |
| Limits | 8 MiB per frame including newline, 1,024 pending calls, 256 characters per observed request ID, 2,048 queued history events. Oversized frames, conflicting in-flight IDs and malformed envelopes stop the relay |
| Outside scope | HTTP transports, batch arrays, protocol translation, payload archives, result inspection and policy enforcement |

On client EOF the proxy closes the server's stdin and allows up to two seconds to drain replies. On shutdown it waits briefly for the direct child and kills it if necessary. Detached descendants can outlive that child.
