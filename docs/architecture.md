# Architecture draft

This document describes the target architecture. The [M1 preview](../README.md) runs in the CLI process and locks its local store for each command. It uses SQLite for checkpoint manifests and recovery records, and a separate directory for file contents. The service, API, and live observation are planned. See [repository research](repository-research.md) for supporting references.

## 1. Deployment and components

The first release is a single-user local application. One Python service holds workspace locks and serializes writes to SQLite. The service also serves the web interface. The CLI submits launch requests through the local API, and the service supervisor creates and manages non-interactive child processes. Interactive terminal integration is outside the first release scope.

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
    MCP[Future read-only MCP server] -.-> CORE
```

| Component | Responsibility |
| --- | --- |
| Supervisor | Argument arrays, working directory, process identity, exit status, and resource sampling; no shell command concatenation |
| File observer | Treat events as hints to inspect paths, merge duplicates, and trigger reads |
| Snapshot service | Read stable file versions, persist content and checkpoint manifests, and report coverage |
| Recovery service | Build plans, detect conflicts, save pre-recovery versions, execute, and verify |
| Storage | SQLite transactions, immutable content files, recovery journals, and startup reconciliation |
| API / events | Paginated queries, controlled writes, post-commit notifications, and reconnection catch-up |
| Agent adapters (later) | Per-CLI launch methods, inherited authentication, exit semantics, and optional structured events |

The proposed stack is Python, FastAPI, SQLite, psutil, Watchdog, and React with TypeScript. Verify and pin versions during implementation. Use the official SDK for MCP integration.

## 2. Sessions and processes

1. Validate the workspace, exclusion rules, and budget, then acquire its exclusive lock. Check normalized paths, resolved paths, and nesting to reject overlapping workspaces.
2. Start file observation before capturing the baseline, and reconcile changes accumulated during capture. Refuse automatic launch without a complete baseline.
3. Create the child process and record its PID and creation time. Use a separate process group and track descendants on a best-effort basis. Recheck identity before sending signals.
4. Sample resource use and exit status. Process groups and descendant enumeration do not provide a sandbox; descendants that detach may escape control.
5. After exit, drain pending file work and perform a final scan. Mark protection incomplete if writers remain or files are unstable.

Session states include `preparing / running / stopping / exited / failed / interrupted / unknown`. Protection has separate states: `healthy / degraded / unavailable`. After a service restart, reconcile process identities before taking action; never automatically rerun the original command.

The first release does not persist environment variables, full command arguments, or terminal output. Store only display names and necessary executable information. Output recording would require a separate design for secret handling and capacity limits.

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

## 5. API draft

| Endpoint | Purpose |
| --- | --- |
| `POST /api/sessions` | Capture a baseline, then launch a session |
| `GET /api/sessions` | Query history and controlled-process states |
| `POST /api/sessions/{id}/stop` | Terminate a controlled process after verifying identity |
| `GET /api/workspaces/{id}/events?after=...` | Catch up using a persisted event cursor |
| `GET /api/checkpoints/{id}/diff` | Compare selected versions with current state |
| `POST /api/recovery-plans` | Generate a preview without writing to the workspace |
| `POST /api/recovery-plans/{id}/execute` | Consume a confirmed, valid plan |
| `WS /api/events` | Push committed events; use query endpoints to catch up after reconnecting |

Bind only to loopback in the first release. Validate Host and browser Origin, reject cross-site writes, and protect HTTP and WebSocket access with locally generated credentials. Generate credentials automatically; users do not need to purchase or supply a model API key. Serve static pages, queries, and control endpoints from the same origin. Do not enable CORS by default or support public deployment.

Credentials protect against unauthorized access without claiming resistance to malicious processes running as the same OS user. Render file history and MCP responses as data; never execute embedded instructions or HTML.

## 6. MCP integration

Start with a read-only MCP server sharing the same application services. Expose `list_agents`, `get_session_history`, `get_file_changes`, and `preview_rollback`. The initial tools cannot launch or terminate processes or execute recovery. Keep recovery confirmation in the local user interface.

Begin with local stdio and consider Streamable HTTP later. These are MCP transports; Dashboard WebSocket notifications use a separate channel. [Official MCP architecture](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture)

A later proxy acts as a server toward the agent and a client toward the target tool server. Explicitly support and test compatible protocol versions, capabilities, and error semantics on both sides. Use internal session and call IDs. Record only traffic passing through the proxy; do not persist raw tool arguments or results by default. Associations with file changes are correlation evidence only.

Initially limit the proxy to local stdio and test timeouts, cancellation, notifications, server exit, concurrent requests, and output-stream contamination. Do not promise universal transparent forwarding. Record tool errors separately from transport errors.
