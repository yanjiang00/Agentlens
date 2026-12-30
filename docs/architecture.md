# Architecture draft

The [M7.2 preview](installation.md) implements controlled sessions, live observation, [configurable local alerts](alerts.md), diffs, recovery and [storage management](storage.md). Both the CLI and dashboard support [ordered multi-file recovery](batch-undo.md). The dashboard can [discover local processes](processes.md), pause controlled sessions, display optional process output and inspect proxied tools. The MCP server reads the same history through a read-only SQLite connection. See [repository research](repository-research.md) for supporting references.

## 1. Deployment and components

The first release is a single-user local application. One Python service holds workspace locks and serves the web interface. SQLite serializes transactions from the service, CLI and optional proxy. The CLI submits launch requests through the local API, and the service supervisor creates and manages non-interactive child processes. Interactive terminal integration is outside the first release scope.

```mermaid
flowchart TD
    CLI[CLI] --> API[Local FastAPI service]
    WEB[React interface] --> API
    API --> SUP[Supervisor: process lifecycle]
    SUP --> AGENT[Mock agent or validated CLI batch command]
    WATCH[Watchdog and reconciliation scans] --> CORE[Session, version, and recovery services]
    SUP --> CORE
    API --> CORE
    CORE --> DB[(SQLite: metadata and events)]
    CORE --> STORE[Content store outside workspaces]
    DB --> PUSH[Publish events after commit]
    PUSH -->|WebSocket| WEB
    CLIENT[Local MCP client] -->|stdio| MCP[Read-only MCP server]
    AGENT <-->|stdio| PROXY[MCP proxy]
    PROXY <-->|stdio| TARGET[Configured tool server]
    PROXY -->|Tool metadata| DB
    MCP -->|Read sessions and checkpoints| DB
    MCP -->|Verify saved file versions| STORE
```

| Component | Responsibility |
| --- | --- |
| Supervisor | Argument arrays, working directory, process identity, exit status, and resource sampling; no shell command concatenation |
| File observer | Treat events as hints to inspect paths, merge duplicates, and trigger reads |
| Snapshot service | Read stable file versions, persist content and checkpoint manifests, and report coverage |
| Recovery service | Build plans, detect conflicts, save pre-recovery versions, execute, and verify |
| Storage | SQLite transactions, immutable content files, recovery journals, and startup reconciliation |
| API / events | Paginated queries, controlled writes, post-commit notifications, and reconnection catch-up |
| MCP server | Scoped read-only queries and advisory rollback previews over stdio |
| MCP proxy | Forward stdio messages and record selected tool metadata for a matched controlled process |
| Agent launch profiles | Discover trusted executables and construct fixed non-interactive argument arrays |

The service uses Python, FastAPI, SQLite, psutil, and Watchdog. [Service dependencies](../requirements.txt) include the official Python MCP SDK. Vite builds the React and TypeScript dashboard into `agentlens/static`. The service and CLI also work without that build.

### Session supervision

One service holds a lock on `service.lock` per data directory. Each session has a monitor thread and a recursive Watchdog observer. Checkpoint writers acquire the same store lock used by manual CLI commands. A session reserves its resolved workspace in SQLite before capture and releases it after completion. The launcher waits on a pipe until the baseline, process identity, and monitor are ready. If the service dies before releasing the launcher, EOF cancels execution.

The launcher inherits the open workspace directory, changes into it with `fchdir` and closes the descriptor before executing the command. The monitor samples members of the OS session about every 200 ms. CPU is the aggregate over successive samples and may exceed 100% across cores. RSS sums resident bytes and can count shared pages more than once. Very short runs may end before a second CPU sample. Each session row retains the most recent sample.

The observer coalesces changes into a scan request. The service scans the entire workspace on a request, after five seconds without a scan, and after the last known session member exits. It retries failed captures twice. Unchanged intermediate scans produce no checkpoint. A changed manifest and its events commit together. Renames appear as deletion and creation. A failed final scan leaves `final` unset. Full scans and the shared store lock favor small workspaces.

On restart the service checks unresolved sessions without taking control of surviving processes. An unverified session stays locked as `unknown` until a check finds no survivors. Listing sessions or requesting a new launch triggers another check. Sessions that lost their monitor finish as `interrupted` and retain their committed checkpoints.

New Linux sessions persist the boot ID and leader start ticks from `/proc` alongside the epoch timestamp. The Mac preview stores a namespaced `kern.bootsessionuuid` and the process creation time in microseconds. An unavailable or malformed boot UUID prevents the launcher from opening its gate. Both backends check the boot ID during restart reconciliation. Older rows without that information retain the epoch-based check.

`GET /api/agents` reports `capabilities.pause` and `capabilities.discovery`. The Mac dashboard explains why these controls are unavailable. The service also rejects unsupported requests from direct API clients.

## 2. Sessions and processes

1. Validate the workspace, exclusion rules, and budget, then acquire its exclusive lock. Check normalized paths, resolved paths, and nesting to reject overlapping workspaces.
2. Start file observation before capturing the baseline, and reconcile changes accumulated during capture. Refuse automatic launch without a complete baseline.
3. Create the child process and record its PID and creation time. Use a separate process group and track descendants on a best-effort basis. Recheck identity before sending signals.
4. Sample resource use and exit status. Process groups and descendant enumeration do not provide a sandbox; descendants that detach may escape control.
5. After exit, drain pending file work and perform a final scan. Mark protection incomplete if writers remain or files are unstable.

Session states include `preparing / running / paused / stopping / exited / failed / interrupted / unknown`. Protection is tracked independently. After a restart, the supervisor reconciles process identities without rerunning commands or acquiring control of pre-existing processes.

### External discovery and controlled pause

[Discovery](../agentlens/discovery.py) runs on demand. It skips processes with another effective UID and members of active controlled Linux sessions. An executable match uses the device and inode of a registered CLI. The fallback compares the Linux process name to a known CLI name. CPU deltas use the PID and kernel start ticks to isolate samples across PID reuse. No discovery rows are stored in SQLite. An external match grants no process control.

With `serve --match-node-scripts`, discovery also checks processes whose executable matches the Node runtime found at startup. The launcher retains both the registered entry path and its resolved target. An unbuffered comparison checks up to two NUL-terminated fields in `/proc/PID/cmdline`, stopping on the first mismatch or after 4,096 bytes per field. Only a known, unambiguous entry path can produce a `script` match. The scanner checks the registered target and alias again and never opens a path supplied by a process. The default scan leaves command lines alone. The `node_scripts` field of `GET /api/agents` is null when disabled and lists eligible profile names when enabled.

Pause requires a live controlled leader and the original boot ID and start ticks. The supervisor checks Linux session membership and process identity, rejects already stopped members and opens a pidfd for each target. A [helper](../agentlens/_pause.py) receives the descriptors and sends SIGSTOP. The supervisor verifies the member set and stopped states before publishing `paused`. A failed check releases the pause. The service refuses pause if the necessary Linux interfaces are unavailable.

The helper sends SIGCONT when its control pipe closes, including on supervisor exit. The supervisor holds duplicate handles while paused so it can also release a group after helper loss. A changed membership or unexpected resume ends the pause and records `pause_interrupted`. Stop queues termination before releasing a pause. A simultaneous loss of both processes or a permissions change may require manual intervention. This mechanism cannot freeze detached OS sessions, remote operations or elapsed time. The file observer and workspace reservation stay active.

AgentLens does not persist environment variables, full command arguments or terminal output as session metadata. Checkpoints may still include these values if an agent writes them into protected files.

### Optional output

Only the mock demo captures output automatically. The CLI flag `run --show-output` and the dashboard's **Show live output** checkbox opt in per launch. The dashboard binds this choice to the launch preview. All authenticated dashboards share access to the resulting text, which can include secrets. Output is absent from SQLite, the activity feed and MCP.

Before the launch gate opens, one [reader thread](../agentlens/output.py) polls separate stdout and stderr pipes. It drains both even without a browser. Each pipe has its own incremental UTF-8 decoder. Invalid bytes become replacement characters. The reader strips common color codes and control characters. React renders the result as text. Ordering between channels reflects read order. No terminal emulation or stdin forwarding is provided.

Each active capture keeps the newest 65,536 characters across at most 512 chunks. The supervisor retains the eight most recently completed captures until eviction or service shutdown. On session shutdown the reader allows a short drain period, then marks an incomplete stream interrupted if another process still holds a pipe open. A writer may encounter a broken pipe if the service exits.

## 3. File observation and snapshots

File events trigger inspection rather than serving as authoritative version records. Compare file identity and state before and after reads, retry changing files a bounded number of times, and mark persistent instability as a failure. Scan at startup, shutdown, after observation failures, and periodically to reconcile missed events. Scans cannot recover intermediate versions that have already disappeared.

Watchdog documents creation, modification, move, and deletion events, as well as lost-event notifications on some platforms. This motivates combining event hints with content reconciliation; event counts cannot establish backup completeness. [Watchdog event documentation](https://python-watchdog.readthedocs.io/en/stable/api/events.html)

Keep data in the user's application data directory, outside every monitored workspace. Reject configurations where a workspace and the data directory contain one another.

| Entity | Key information |
| --- | --- |
| workspace | ID, canonical root path, exclusion-rule version, protection status |
| session | Internal session ID, workspace, display name, PID/creation time, start/end time, exit state |
| activity_event | Increasing cursor, workspace, optional session, source, observation time, type, paths, before/after version references, attribution evidence |
| blob | Content digest, size, storage location, verification status; immutable after publication |
| file_version | Relative path, present/absent state, blob reference, file type, and basic mode bits needed for restoration |
| checkpoint | Workspace, optional session, coverage and omissions, manifest, capture interval, complete/partial state |
| recovery_plan | Target versions, expected current versions, selected files, expiration, confirmation state |
| recovery_run / item | Plan ID, pre-recovery versions, per-file execution stage, results, errors |

Use standard-library SHA-256 to identify content and deduplicate whole files. The first release does not implement chunking, compression, cloud storage, or custom encryption.

Persist data in this order: write temporary content files → flush and atomically publish content → commit versions, manifests, and events in a SQLite transaction → notify the interface. A completed checkpoint may reference only durably stored content. Crashes may leave orphaned content files, but must not produce a supposedly complete snapshot referencing missing content. This principle follows restic's reference and persistence ordering; the implementation still needs failure-injection validation. [restic storage design](https://github.com/restic/restic/blob/master/doc/design.rst)

Store capture start and end times. A multi-file scan of an active workspace is not an atomic point-in-time snapshot. Mark a capture complete only when individual checks succeed with no coverage omissions, without claiming application-level consistency.

### Releasing content

[Cleanup](../agentlens/cleanup.py) takes the same directory lock as capture and recovery. It builds a store-wide set of references from checkpoint manifests. Session cleanup considers only the selected session's published checkpoints. All recovery references and references from other sessions take precedence. Preview releases the lock before asking for confirmation. Execution starts a fresh write transaction under the lock, rechecks eligibility and candidate identity, and verifies each candidate against its content digest.

Release preserves the checkpoint ID, workspace, timestamps and exclusions. SQLite records the ID in `released_checkpoints`, replaces the manifest with JSON `null` and appends a `released` event in one transaction. Reading a released checkpoint fails explicitly. Only after commit can content files be unlinked. The lock stays held through the directory sync. An interrupted unlink leaves unused content that a new preview can find.

## 4. Recovery protocol

Expose two distinct operations:

- **Undo a historical change:** require the current file to match the result of that change. Subsequent manual edits or other changes create a conflict.
- **Restore a selected checkpoint:** show the difference between the current state and the target. Users select files and explicitly confirm replacement. Do not conceal subsequent changes behind a generic undo label.

Both operations share this workflow:

1. Stop controlled processes and check known descendants. If shutdown cannot be verified, block in-place recovery and allow exporting historical copies.
2. Generate a read-only preview listing files to create, overwrite, or delete, expected current versions, and conflicts. Limit the plan to explicitly selected files.
3. Require explicit local-user confirmation bound to a short-lived, single-use plan ID. Expired, consumed, or invalidated plans cannot execute.
4. Before execution, revalidate every path and current version. Save pre-recovery content and absent-file states for every affected file. If this backup fails, do not begin modifying the workspace.
5. Persist execution intent and update a per-file journal. Recheck state before each modification, use same-directory temporary files and atomic replacement for content writes, and preserve basic mode bits where applicable.
6. Verify target contents. Report completion only when every item succeeds. Failures or crashes leave `partial / interrupted` status and per-file results; do not automatically continue overwriting files.

Validate path components and actual targets within the workspace. Reject `..`, absolute paths, symbolic links, and files with multiple hard links. Atomic replacement and deletion require platform-specific handling; a string-prefix check is insufficient.

Local locks coordinate only AgentLens itself. Repeated checks and atomic replacement cannot eliminate races with unrelated writers, and multi-file recovery is not transactional. In-place recovery requires users to keep the workspace quiescent; otherwise export historical copies for manual handling. Pre-recovery versions allow another explicit restoration to the prior state, but the first release does not provide an automatic redo stack.

After a restart, inspect unfinished recovery journals and actual file contents. Classify each item as applied, not applied, or conflicting, then let the user choose how to proceed. Never clean up references needed by an unfinished recovery.

## 5. Local API

The [start command](installation.md#open-the-dashboard) starts the service in the foreground. After the listener binds, the service writes its CLI credential and the bound port to `service.token` and `service.port` inside the private store. It issues the first dashboard ticket directly and starts the browser on a separate thread. A headless launch prints the link instead. Normal shutdown removes both files. A new service clears stale files only after acquiring the store's service lock.

If another supervisor holds the lock, `start` requires a matching port before requesting a fresh ticket. The second invocation exits without changing the existing service. Launch options such as workspace grants require a restart. The separate `serve` command skips browser launch and ticket generation.

The service listens on `127.0.0.1:8765` by default. Each startup creates a fresh bearer token in `service.token` in the private data directory. The CLI reads it automatically and sends `Authorization: Bearer <token>`. Anyone with this token can start commands with the service user's privileges. All requests must provide the matching loopback Host including the port. If supplied, Origin must match the service's HTTP origin.

The public page and assets contain no workspace data. The `dashboard` command requests a single-use ticket valid for 60 seconds. The browser removes the ticket from the URL fragment and exchanges it for a separate service-scoped bearer token stored in `sessionStorage`. This credential allows reads, the fixed demo, alert rule changes, controlled pause, resume and stop requests, confirmed recovery and storage cleanup, and explicitly enabled profile launches. Only the CLI credential permits arbitrary launches or link issuance. Browser WebSockets offer `agentlens` and the browser token in the subprotocol header, require the exact Origin, and negotiate only `agentlens`. Restarting the service invalidates all credentials and outstanding previews.

The [launcher registry](../agentlens/launchers.py) checks absolute PATH entries and optional executable overrides at startup. The service owner grants workspaces with `serve --allow-workspace`. Each grant pins a directory descriptor until shutdown. Confirmation checks the canonical path and directory identity against the open workspace. The service checks executable identity at preview, at confirmation and after baseline capture. It trusts the service host, executable installation, interpreter, configuration and environment. These checks do not isolate agents from the host.

Launch previews expire after 60 seconds. The service keeps a bounded set of single-use IDs mapped to the profile, approved directory, output preference and task digest. The client resubmits the same task on confirmation. The service reconstructs the command without a shell and passes the task as one argument. AgentLens does not write a separate prompt log. Agent-generated files may contain the task and enter history like other observed files.

Session and event lists accept `after` (exclusive numeric cursor, default 0) and `limit` (1–500, default 100). Supplying `before` returns rows below that ID in descending order. Use `files=true` to limit events to observed file changes. Event IDs increase across sessions. A WebSocket connection first replays committed events after the cursor, then polls SQLite for new events every 250 ms. The dashboard resumes from the last received ID and refreshes the visible page.

| Endpoint | Purpose |
| --- | --- |
| `POST /api/sessions` | Submit JSON such as `{"workspace":"/absolute/project","argv":["python3","task.py"]}` and receive the session |
| `GET /api/sessions` | List session history and sampled resources |
| `GET /api/storage` | Report content budget, usage, database bytes, checkpoint counts and active sessions |
| `POST /api/cleanup-plans` | Preview unused content with `{}` or eligible session checkpoints with `{"session_id":1}` |
| `POST /api/cleanup-plans/{key}/execute` | Consume a two-minute, single-use plan with an explicit boolean `confirm` |
| `GET /api/processes` | Sample external CLI matches for the current service user |
| `GET /api/alert-rules` | Retrieve the revision, settings, defaults and limits. Add `?session_id=1` for that session's recorded rules |
| `POST /api/alert-rules` | Supply the last read `revision` and complete `settings` object to update future sessions |
| `POST /api/sessions/{id}/pause` | Pause a controlled session after verifying its leader and members |
| `POST /api/sessions/{id}/resume` | Release a pause owned by the current supervisor |
| `GET /api/sessions/{id}` | Retrieve a session with its checkpoint IDs and protection status |
| `WS /api/sessions/{id}/output` | Read the in-memory output buffer. Uses the same credential and Origin checks as the event feed |
| `POST /api/sessions/{id}/stop` | Request graceful termination. Supply `?force=true` only after a three-second grace period |
| `GET /api/events?session_id=1&after=0` | Fetch events, optionally filtered by session. Choose at most one of `tools=true`, `files=true` and `alerts=true` |
| `WS /api/events?session_id=1&after=0` | Stream the same events with an optional session filter and cursor |
| `POST /api/dashboard/link` | Request a single-use link ticket with the CLI credential |
| `POST /api/dashboard/connect` | Exchange a JSON `ticket` for the dashboard credential |
| `POST /api/demo` | Start the fixed mock in a new temporary directory |
| `GET /api/agents` | List profiles with resolved executable paths or null, plus approved workspaces |
| `POST /api/launch-plans` | Submit `agent`, `workspace`, `prompt` (1–4,000 characters) and optional `capture_output` to review the launch |
| `POST /api/launch-plans/{id}/execute` | Supply `{"confirm":true,"prompt":"same task"}` once to start a monitored session |
| `GET /api/sessions/{id}/summary` | Count distinct changed paths and checkpoints, and list excluded paths with `offset` and `limit` |
| `GET /api/events/{id}/diff` | Compare stored versions of a file without reading its current contents |
| `GET /api/events/{id}/original` | Download the verified pre-change file as an attachment, with HTTP 404 for a creation |
| `POST /api/recovery-plans` | Supply `{"event_id":1}` for a single diff or `{"event_ids":[12,8]}` for an ordered selection from one ended session |
| `POST /api/recovery-plans/{id}/execute` | Supply `{"confirm":true}` to revalidate and execute, or `{"confirm":false}` to discard |

Both launch endpoints accept the strict boolean `capture_output` (default false) when submitting a command or creating a preview. The output socket sends `{"available":false}` and closes for disabled, evicted or unknown sessions. Otherwise it sends a full bounded snapshot on connection and when the revision changes. Each snapshot contains `available`, `revision`, `chunks` (pairs of stream name and text), `truncated`, `interrupted` and `closed`. Clients replace their view on each message and reconnect only if the stream ended without a final message.

Session rows include `alert_count`. Each controlled job runs one [detector](../agentlens/alerts.py) with a session event cursor, bounded path and tool histories, and monotonic resource timers. It reads new events in ID order when updating resource samples and once more after the final checkpoint. It appends `alert` events to the same SQLite feed. Both HTTP and WebSocket responses expose an `alert` object with `rule`, `title`, `message` and a nullable `source_id`. Only the file and tool rules link to a source event. The detector never invokes process controls or recovery.

The [rule settings](../agentlens/alert_rules.py) start at revision zero with the built-in defaults. The service validates every rule, then compares the supplied revision with the current one inside a SQLite write transaction. A stale revision returns HTTP 409. Invalid fields and values return HTTP 422. Each actual change advances the revision. The supervisor copies the settings and revision into `session_alert_settings` in the same transaction that creates the session. A running detector uses this immutable copy. The read-only MCP interface cannot change settings.

File events reference `before_id` and `after_id` checkpoints. Their paths are workspace-relative. The server derives all recovery inputs from the recorded change. Plans expire after two minutes. Execution reacquires the store lock, checks the original directory identity, verifies that the workspace remains idle and compares the current file with its preview state. Content diffs are omitted for binary data and versions above 128 KiB. A verified dashboard undo appends a `restored` event. Use CLI `history` to inspect the recovery journal after an interruption.

The batch endpoint accepts 1–50 integer event IDs with distinct paths. It rejects mixed sessions, extra fields, duplicate paths and non-file events. The response includes a single-use `id`, a workspace `root` and ordered `items`. Each item carries its `event_id`, relative `path`, `action`, reverse `diff`, `from_id` and `to_id`. The combined reverse previews are capped at 2 MiB. Execution takes only a strict boolean confirmation. The server keeps the checkpoint pairs and order from the preview.

The [recovery engine](../agentlens/recovery.py) reloads the required versions at execution and checks the entire selection before reserving journal entries together. It then rechecks each file immediately before writing. Each verified dashboard item commits its journal result and activity event together. A failure during the write phase stops the batch and reports the verified count and the file to inspect. The failed item may already have changed. Later journal entries remain unattempted.

Bind only to loopback in the first release. Validate Host and browser Origin, reject cross-site writes, and protect HTTP and WebSocket access with locally generated credentials. Generate credentials automatically; users do not need to purchase or supply a model API key. Serve static pages, queries, and control endpoints from the same origin. Do not enable CORS by default or support public deployment.

Credentials protect against unauthorized access without claiming resistance to malicious processes running as the same OS user. Render file history and MCP responses as data; never execute embedded instructions or HTML.

## 6. MCP integration

The [stdio server](mcp.md) exposes four read-only tools. At launch it pins a workspace directory descriptor. Each call checks that the original directory still occupies that path, opens the existing private database with SQLite `mode=ro` and reads one transaction. Session queries match the canonical path, device and inode. Event queries validate session membership. Previews reuse the CLI's live-file check but never issue a recovery plan, journal a write or open a service connection.

Begin with local stdio and consider Streamable HTTP later. These are MCP transports; Dashboard WebSocket notifications use a separate channel. [Official MCP architecture](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture)

The [stdio proxy](mcp-proxy.md) launches one trusted server and uses a bounded framer in each direction. It observes client-side `tools/call` requests and correlates server responses by request ID in memory. Server requests can use the same IDs in the reverse direction. Cancellation, timeout and transport closure end observation without synthesizing replies. See the [support matrix](mcp-proxy.md#protocol-coverage) for limits and error semantics.

The proxy matches its process ancestry against active launch identities at startup. A separate bounded writer appends metadata to the existing events table for the matched session. Each completed observation uses its SQLite event ID as the internal call identifier. The activity API decodes the stored metadata as `tool_call` on `mcp_call` events. The dashboard summary reports `tool_calls: null` until the first proxy connection. The read-only MCP history tool still excludes event details and raw tool data.
