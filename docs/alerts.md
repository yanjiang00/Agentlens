# Session alerts

Select a controlled session and choose **Alerts**. Each entry explains which threshold was reached and when AgentLens recorded it. Choose **View tool calls** or **View file changes** to start at the triggering event and look back at earlier activity. Choose **Latest** to return to the newest records. CPU and memory alerts summarize a series of samples.

![The offline example shows a possible tool loop and repeated tool failures](alerts.png)

The count includes all alerts recorded for that session, even after the condition clears. An alert never pauses or stops a process, changes protection status or starts recovery. External processes shown under **Processes** have no session alerts.

## Adjust rules for new sessions

Open **Alert rules** in the sessions sidebar. On a narrow screen, open the sessions menu first. The **New sessions** view covers every workspace in this local store. Each checkbox controls a single rule. For example, if your build routinely generates 60 files in ten seconds, raise **Distinct paths** to 100 and keep the other rules unchanged.

![Alert rules for new sessions, showing thresholds, time windows and cooldown](alert-rules.png)

Choose **Save rules** to apply your edits. **Defaults** fills in the original values for review. Choose **Discard** to leave saved settings unchanged. If another client saved changes first, reload and review the current values before editing again.

Open **Alerts → Session rules** to see a read-only copy of the settings used at launch. A running session keeps those values until it finishes. Older sessions recorded before M6.9 have no saved rule settings. Changing or disabling an alert leaves file protection, tool logging and past alerts intact.

## Default thresholds

| Rule | Trigger |
| --- | --- |
| `file_burst` | Checkpoints show at least 50 distinct paths created, modified or deleted within 10 seconds. The initial baseline and coverage changes are excluded. |
| `repeated_failure` | Three consecutive calls to the same server label and tool end in `tool_error` or `rpc_error` within 60 seconds. |
| `possible_loop` | Ten consecutive calls within 30 seconds repeat one tool or alternate between two tools without an observed file change. Each tool is identified by its server label and name. |
| `high_cpu` | Sampled session CPU use stays at or above 90% of one core for 30 seconds. |
| `high_memory` | Sampled resident memory across session processes stays at or above 2,048 MiB for 30 seconds. Shared pages may count more than once. |

A continuous condition generates one alert. After it clears, the same rule must wait until the cooldown has elapsed since its last alert in that session. The default is 60 seconds. Setting it to zero still suppresses duplicates during one continuous condition.

- File and tool windows use the time events reach local history, at one-second resolution. Checkpoints can combine edits or miss short-lived files. Other processes can change the same workspace.
- Tool rules require the [stdio proxy](mcp-proxy.md) and follow recorded outcome order, including across proxies in the same session. Use distinct labels for different servers. Only success, tool errors and RPC errors count toward a possible loop. Other outcomes and unrecognized tool names break both tool streaks.
- Pausing breaks tool and resource streaks. File observation continues. A sampling error or a gap longer than two seconds resets both resource timers.

A batch of intentional reads can look like a loop. A build can create many files and keep a CPU core busy. Check the surrounding activity before intervening. The rules cannot determine intent or identify who wrote a file.

## Configure alerts in the CLI

With the service running, inspect the current settings, defaults and accepted ranges. Replace `SESSION_ID` with a numeric ID to include the recorded session settings.

```sh
python3 -m agentlens alert-rules
python3 -m agentlens alert-rules --session SESSION_ID
```

The following examples each save a change for future sessions. The last command restores all default values.

```sh
python3 -m agentlens alert-rules --rule file_burst --threshold 100 --seconds 10
python3 -m agentlens alert-rules --rule possible_loop --disable
python3 -m agentlens alert-rules --rule possible_loop --enable --threshold 16
python3 -m agentlens alert-rules --rule high_memory --threshold 4096 --seconds 45
python3 -m agentlens alert-rules --cooldown 120
python3 -m agentlens alert-rules --reset
```

Use whole numbers. The **Within** window for file and tool rules and the **For** duration for CPU and memory each accept 1–3,600 seconds. The shared cooldown accepts 0–3,600 seconds and applies independently to each rule. These [limits](../agentlens/alert_rules.py) bound the editor inputs.

| Rule | Threshold range |
| --- | --- |
| `file_burst` | 2–10,000 distinct paths |
| `repeated_failure` | 2–100 consecutive failures |
| `possible_loop` | 4–100 calls |
| `high_cpu` | 1–100,000 percent of one CPU core, summed across session processes |
| `high_memory` | 1–1,048,576 MiB of summed RSS |

## Try it locally

Run the [offline demo](../README.md#review-session-alerts). It deliberately asks for a missing session three times, then calls `list_agents` ten times. With the defaults, expect **Repeated tool failures** and **Possible tool loop**. The second alert is an example of a harmless repeated operation.

With the service running, substitute the session ID in `python3 -m agentlens events SESSION_ID --alerts`. The [HTTP API](architecture.md) accepts `GET /api/events?session_id=1&alerts=true`. The normal activity stream also includes alerts.

Alerts persist in the local history store. The detector uses paths, proxy metadata and resource samples. It never reads file contents, terminal output, tool arguments or response bodies. It sends no notifications to external services and requires no model. Historical sessions are not rescanned on upgrade.
