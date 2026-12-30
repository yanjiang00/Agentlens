# Development roadmap

The [M7.3 walkthrough](../README.md) shows a file recovery in 15 seconds. The [Linux preview](installation.md#open-the-dashboard) opens the dashboard with a single command. The [M5 server](mcp.md) remains read-only. PyPI publication remains pending.

The [CI workflow](../.github/workflows/ci.yml) covers the Linux Python suite, Docker session recovery on Linux AMD64 and ARM64, and isolated wheel installation on Linux and macOS. Check the [validation record](validation.md) for completed runs.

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

### M6.2: View live process output

Offer per-session capture of stdout and stderr. Keep a bounded, in-memory buffer and show plain text over an authenticated WebSocket. Users can inspect the most recent output after reconnecting.

Acceptance covers default privacy, interrupted streams, slow or absent viewers, large writes, invalid UTF-8, browser reconnection and clearing output on restart while preserving checkpoint history. Interactive input and persistent transcripts remain out of scope.

### M6.3: Observe local MCP tools

Wrap a trusted stdio command, associate metadata with its controlled session, and show observed results and duration in the dashboard. Retain the original client and server negotiation. Keep payloads outside the proxy journal.

Acceptance covers the [protocol matrix](mcp-proxy.md#protocol-coverage), SDK interoperability, concurrent calls, cancellation, timeouts, tool errors, transport failures, browser history and container operation.

### M6.4: Discover external processes and pause controlled sessions

Show read-only local CLI matches, separate them from managed sessions and expose pause and resume through the CLI and dashboard. Keep file observation active while a controlled session is paused.

Acceptance covers identity checks, pre-existing stops, child processes, unstable membership, rollback, external resumption, guard loss, service interruption and stopping a paused session.

### M6.5 Local session alerts

Flag bursts of file changes, repeated tool failures, possible loops and sustained CPU or memory use with [explainable rules](alerts.md). Keep alerts in local session history and let users inspect the triggering activity.

Acceptance covers threshold boundaries, cooldowns, session isolation, sampling gaps, short-lived commands, CLI filtering, browser navigation and persisted alerts after restart.

### M6.6 Local storage management

Measure local content and database usage. Preview unused content or release eligible checkpoints of one completed session after explicit confirmation. Preserve the activity log and every file version required by a retained checkpoint.

Acceptance covers shared blobs, recovery references, stale plans, store locks, session state, integrity checks, cancellation, interrupted cleanup and the [dashboard and CLI workflows](storage.md).

### M6.7 Discover registered Node scripts

Offer an opt-in check for npm-style CLI entry points. Match the runtime and a registered absolute script path, keep the process list read-only and preserve the default command-line privacy boundary.

Acceptance covers real Node processes using local fixtures, npm-style symlinks, ambiguous registrations, replaced executables, prefix boundaries, controlled-session exclusion, browser refresh and omission of task arguments from results and history.

### M6.8 Dashboard batch undo

Select file changes across pages of one finished session, review each reverse diff and confirm the ordered selection once. Allow separate checkpoint pairs for different paths. Verify all inputs before writing and journal each result.

Acceptance covers mixed checkpoint pairs, explicit cancellation, manual edits after preview, released checkpoints, invalid selections, partial failure, single-use confirmation, mobile layout and preservation of unselected files.

### M6.9 Configurable alert rules

Edit the five alert rules in the dashboard or CLI. Preserve the defaults for existing installations and keep the launch settings with each new session.

Acceptance covers validated inputs, disabled rules, independent thresholds and durations, concurrent edits, persistence after restart, session isolation and inspecting historical settings.

## M7 Distribution and onboarding

### M7.1 Install the Linux preview with pipx

Build a source distribution and a wheel with the dashboard and license notices. Share CLI behavior between the installed command and the module entry point. Keep the existing source and container workflows available.

Acceptance requires [installing the wheel](../tests/package_smoke.py) outside the checkout in an isolated pipx environment. Exercise the CLI demo, dashboard assets, session history, diff and confirmed recovery without Node.js or Docker on the runtime PATH.

### M7.2 Start the dashboard in one command

Run `agentlens-rewind start` to launch a foreground service and open a private dashboard link. Reuse an existing service for the same store and port. Keep the two separate commands for scripts and containers.

Acceptance covers headless sessions, browser failure, single-use tickets, conflicts, unchanged launch permissions, shutdown, an installed wheel and browser recovery.

### M7.3 Show a real recovery

Show the diff, explicit confirmation and verified result in the [README](../README.md). Explain when a checkpoint can recover an untracked file. Keep the operating instructions, examples and limitations in the [documentation](README.md).

### M7.4 Publish tested distributions

Gate [GitHub and PyPI releases](releasing.md) on a matching stable version, validated package metadata and successful platform tests. Acceptance requires a public install with `pipx install agentlens-rewind` and verified recovery from a clean environment.

### M7.5 Native Mac preview

Test the same wheel on Apple silicon and Intel Macs. Verify monitoring, file exclusions, conflicts, diffs and confirmed undo. Limit pause, resume and external process discovery to Linux. Review both native CI results and collect real installation feedback before broadening support.

## Other proposed extensions

| Priority | Extension | Evidence needed before starting |
| --- | --- | --- |
| 1 | More real CLIs and interactive terminal adapters | Actual user scenarios and compatibility tests for each tool |
| 2 | Additional MCP transports | A tested authentication, lifecycle and compatibility matrix for each transport |
| 3 | Expand process discovery to more runtimes and wrappers | Reliable entry-point evidence and a tested privacy boundary for each runtime |
| 4 | Additional Mac capabilities and native Windows support | Platform CI covering paths, file replacement, locking, permissions, and process control |
| 5 | Per-task Git worktrees and conflict assistance | A demonstrated need for concurrent work on one project, with explicit merge and cleanup workflows |
| 6 | Evaluate alert defaults and configurable retention | Real activity samples, storage-growth measurements and false-positive metrics |

Separate worktrees separate working directories, but do not provide a process sandbox or eliminate eventual merge conflicts. AI summaries and local model integration are optional future work; core features continue to operate without calling language models.
