# Development roadmap

The [M6.2 technical preview](../README.md#watch-live-output) adds optional live output to dashboard launches and CLI sessions. The [M5 server](mcp.md) remains read-only. Publication remains pending.

The [CI and container workflow](../.github/workflows/ci.yml) covers the Python test suite and Docker session recovery on Linux AMD64 and ARM64. Native macOS and Windows support remains in M6.

## M0: Planning baseline

Deliver the product scope, architecture, reference research, and this roadmap. Define evidence, backup coverage, recovery conflicts, and first release boundaries. Do not install reference projects or import their code.

## M1: Validate snapshots and recovery

Deliver the Python core, SQLite metadata, content storage, mock scenarios in isolated temporary workspaces, and a minimal CLI.

- Capture a pre-launch baseline and ordinary file contents; support absent-file states, exclusions, and capacity limits.
- Generate diffs and recovery plans between versions; implement pre-recovery backups, conflict rejection, and single-file recovery.
- Test creation, modification, deletion, subsequent manual edits, stale previews, symbolic links, multiple hard links, and paths outside the allowed scope.
- Inject failures between content persistence, metadata commits, file replacement, and result journaling; verify that state can be determined after a restart.

Acceptance: demonstrate modification → diff → preview → confirmed recovery in a temporary directory without an AI account. Historical undo must not silently overwrite subsequent manual edits.

## M2: Add controlled sessions and observation

Deliver the background service, supervisor, file-event handling, reconciliation scans, resource sampling, and history query API.

- Use mocks to test rapid writes, deletion, renames, crashes, surviving child processes, and service restarts.
- Support sessions in separate directories; reject identical or nested workspaces. Verify PID and creation time before signaling a process.
- Make protection degradation visible when storage fails, files remain unstable, or events are lost.
- Add local credentials, Host/Origin checks, and HTTP/WebSocket access tests.

Acceptance: capture the baseline before the agent's first write; reconcile protected files in the final scan after stopping; retain valid committed snapshots after abnormal service exit.

## M3: Build a usable local dashboard

Deliver session lists, basic CPU/memory views, activity timelines, diffs, and recovery confirmation pages.

- Clearly display observed changes, evidence sources, exclusions, interrupted protection, and recovery conflicts.
- Paginate lists, limit diff size, and catch up by cursor after WebSocket disconnection.
- Show real available data. Do not fabricate tool-call counts when MCP is not connected.
- Separate graceful and forced termination. Show the specific paths a recovery will overwrite or delete.

Acceptance: users can complete the mock demonstration without manipulating the database. Persistent history remains available after browser refreshes and service restarts.

## M4: Meet the v0.1 release gate

Select one CLI already installed and authenticated by the user, and validate its non-interactive mode. Do not require another model provider or newly purchased API access.

- Record the OS, CLI version, argument format, and limitations actually tested. An executable being present does not establish compatibility.
- Validate inherited authentication, working directory, normal exit, user termination, write failures, and recovery.
- Use mocks and temporary directories in CI; do not depend on real model keys, user directories, or paid requests.
- Run core tests, failure injection, frontend builds, and an end-to-end recovery demonstration in CI. Tests may operate only on temporary directories they explicitly create.
- Document local installation, uninstallation, data locations, exclusions, data export, and cleanup.
- Keep the MIT license notice in release artifacts, and verify the source and license requirements of actual dependencies or any code reused in the future before distributing source and packages.

Acceptance: all product-scope acceptance scenarios pass; the mock workflow makes no model-service calls; evidence for one real CLI integration is reproducible. Remain a technical preview if any condition is missing.

## M5: Add a read-only MCP server

Deliver tools for session queries, file changes, history, and recovery previews. Support local stdio first.

Acceptance: use the official Inspector CLI and automated clients to validate tool discovery, calls, errors, and access boundaries without a language model. Agents cannot confirm or execute recovery through these tools.

## M6: Expand incrementally

### M6.1: Launch agents from the dashboard

Discover local Codex, Claude Code and Gemini CLI executables without invoking them. Allow the service owner to supply trusted executable paths and project directories. Review the exact command, confirm once, then open the monitored session.

Acceptance requires offline fixtures for discovery, launch restrictions, workspace identity, confirmation, file history and recovery. Live compatibility for each CLI remains a separate validation task.

### M6.2: View live process output (current preview)

Offer per-session capture of stdout and stderr. Keep a bounded, in-memory buffer and show plain text over an authenticated WebSocket. Users can inspect the most recent output after reconnecting.

Acceptance covers default privacy, interrupted streams, slow or absent viewers, large writes, invalid UTF-8, browser reconnection and clearing output on restart while preserving checkpoint history. Interactive input and persistent transcripts remain out of scope.

### Remaining work

| Priority | Extension | Evidence needed before starting |
| --- | --- | --- |
| 1 | More real CLIs and interactive terminal adapters | Actual user scenarios and compatibility tests for each tool |
| 2 | MCP stdio proxy | An explicit protocol support matrix and error, cancellation, and concurrency tests |
| 3 | Process discovery and suspend/resume | Verified process identity and descendant-control behavior on each platform |
| 4 | macOS and Windows | Platform CI covering paths, file replacement, locking, permissions, and process control |
| 5 | Per-task Git worktrees and conflict assistance | A demonstrated need for concurrent work on one project, with explicit merge and cleanup workflows |
| 6 | Rule-based alerts, retention, and safe cleanup | Real activity samples, storage-growth measurements, and false-positive metrics |

Separate worktrees separate working directories, but do not provide a process sandbox or eliminate eventual merge conflicts. AI summaries and local model integration are optional future work; core features continue to operate without calling language models.
