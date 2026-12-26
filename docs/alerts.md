# Session alerts

Select a controlled session and choose **Alerts**. Each entry explains which threshold was reached and when AgentLens recorded it. Choose **View tool calls** or **View file changes** to start at the triggering event and look back at earlier activity. Choose **Latest** to return to the newest records. CPU and memory alerts summarize a series of samples.

![The offline example shows a possible tool loop and repeated tool failures](alerts.png)

The count includes all alerts recorded for that session, even after the condition clears. An alert never pauses or stops a process, changes protection status or starts recovery. External processes shown under **Processes** have no session alerts.

## Rules in the preview

| Rule | Trigger |
| --- | --- |
| `file_burst` | Checkpoints show at least 50 distinct paths created, modified or deleted within 10 seconds. The initial baseline and coverage changes are excluded. |
| `repeated_failure` | Three consecutive calls to the same server label and tool end in `tool_error` or `rpc_error` within 60 seconds. |
| `possible_loop` | Ten consecutive calls within 30 seconds repeat one tool or alternate between two tools without an observed file change. Each tool is identified by its server label and name. |
| `high_cpu` | Sampled session CPU use stays at or above 90% of one core for 30 seconds. |
| `high_memory` | Sampled resident memory across session processes stays at or above 2,048 MiB for 30 seconds. Shared pages may count more than once. |

The [thresholds](../agentlens/alerts.py) are fixed in this preview. A continuous condition generates one alert. After it clears, the same rule must wait at least 60 seconds from its last alert before it can fire again in that session.

- File and tool windows use the time events reach local history, at one-second resolution. Checkpoints can combine edits or miss short-lived files. Other processes can change the same workspace.
- Tool rules require the [stdio proxy](mcp-proxy.md) and follow recorded outcome order, including across proxies in the same session. Use distinct labels for different servers. Only success, tool errors and RPC errors count toward a possible loop. Other outcomes and unrecognized tool names break both tool streaks.
- Pausing breaks tool and resource streaks. File observation continues. A sampling error or a gap longer than two seconds resets both resource timers.

A batch of intentional reads can look like a loop. A build can create many files and keep a CPU core busy. Check the surrounding activity before intervening. The rules cannot determine intent or identify who wrote a file.

## Try it locally

Run the [offline demo](../README.md#review-session-alerts). It deliberately asks for a missing session three times, then calls `list_agents` ten times. Expect **Repeated tool failures** and **Possible tool loop**. The second alert is an example of a harmless repeated operation.

With the service running, substitute the session ID in `python3 -m agentlens events SESSION_ID --alerts`. The [HTTP API](architecture.md) accepts `GET /api/events?session_id=1&alerts=true`. The normal activity stream also includes alerts.

Alerts persist in the local history store. The detector uses paths, proxy metadata and resource samples. It never reads file contents, terminal output, tool arguments or response bodies. It sends no notifications to external services and requires no model. Historical sessions are not rescanned on upgrade.
