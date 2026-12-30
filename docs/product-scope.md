# Product scope draft

This document defines the v0.1 release goals. The [M7.2 Linux wheel](installation.md) includes [storage management](storage.md), export, [batch undo](batch-undo.md), [process discovery](processes.md), controlled pause and resume, opt-in agent launches and live output, [configurable local alerts](alerts.md), a [bounded non-interactive CLI validation](validation.md), [read-only MCP tools](mcp.md) and a [local stdio proxy](mcp-proxy.md).

## 1. Problem and audience

For developers using CLI coding agents on their own machines, answer three questions: what changed during a run, is the process still running, and can files be recovered while protecting subsequent manual edits?

The initial product delivers controlled sessions and trustworthy file recovery. General process management, task orchestration, and AI analysis are later extensions.

## 2. Scope for v0.1

| Capability | First release commitment |
| --- | --- |
| Platform | Linux with local disks. The [native Mac preview](installation.md#native-macos-preview) targets controlled runs and recovery on APFS |
| Workspace | One explicitly selected project directory; reject filesystem roots, the entire home directory, and overlapping controlled workspaces |
| Concurrency | Separate directories may have separate sessions; only one controlled session per workspace at a time |
| Process integration | Non-interactive child processes started by the launcher; mock agent first, then one validated real CLI |
| Process information | PID, creation time, exit code, CPU, and memory; report child-process sampling failures separately |
| Process control | Pause and resume verified members of a controlled Linux session. Request graceful termination before an explicit force stop |
| External processes | Linux only. Read-only executable, name and optional Node script matches, resource samples and OS status |
| File history | Pre-launch baseline, available versions after changes, and a final checkpoint; creation, modification, and deletion |
| Renames | Display moves when supported by reliable events; otherwise represent them as deletion and creation |
| History views | Sessions, timeline, coverage status, affected paths, and text diffs |
| Session alerts | Explain file bursts, repeated proxied tool calls or failures, and sustained resource use. Leave intervention to the user |
| Storage | Show local usage and preview manual cleanup. Preserve shared content, manual snapshots and recovery references |
| Recovery | Stop controlled processes, select files and saved versions, preview, confirm, reject conflicts, and verify results |
| Interface | CLI for launching and management, local web pages for approved launches, history, diffs, and recovery |

A stopped process does not establish that no other process is writing to the workspace. Users must stop editing, builds, and other writers. Export historical copies when concurrent access cannot be ruled out.

## 3. Deferred capabilities

- Automatic takeover or precise operation auditing of already-running Claude, Codex, Cursor, or other processes.
- In-browser interactive terminals, agent conversation or memory restoration, and automatic task resumption.
- Controlling detached processes or inferring semantic states such as thinking or waiting for input from low CPU usage.
- Precise attribution among multiple agents in one directory, automatic merging, and automatic conflict resolution.
- HTTP proxying, a full MCP client management interface, remote control and cloud synchronization.
- Undoing database changes, network requests, GitHub actions, system configuration changes, or writes outside the workspace.
- A complete undo/redo stack, whole-machine backup, and full restoration of directory metadata or special files.
- Model-generated summaries and machine-learning anomaly detection.

## 4. Evidence and attribution

| Source | Supported statement | Unsupported inference |
| --- | --- | --- |
| Process sampling | A controlled process is alive; sampled resource use | Which file operation it is performing; whether it is in an infinite loop |
| File observation and scans | A file in a workspace changed from version A to B | A particular agent caused the write; all intermediate versions were captured |
| MCP stdio proxy | Tool name, outcome and duration for calls passing through that proxy | All agent behavior or proof a particular call caused a particular file change |
| Future tool-specific integration | Structured events explicitly exposed by the tool and verified by the integration | Unobserved behavior inside tools without an integration |

Use wording such as "change observed during this session" by default. Even with one controlled agent, an editor, formatter, or another process may write to the same files.

## 5. Default backup policy

- Include ordinary files within the selected scope, including files untracked by Git. Do not follow symbolic links or back up files with multiple hard links, devices, or other special files.
- Exclude `.git`, dependency directories, build outputs, caches, and sensitive paths such as `.env` and known private-key files. Allow users to adjust exclusion rules and display the resulting coverage list.
- Filename exclusions cannot identify every secret. Backups may still contain source code and credentials; restrict access to the current OS user by default and do not claim that backups are encrypted.
- Initial proposed limits are 10 MiB per file, 10,000 files per workspace, and a total content-store budget of 1 GiB. These are starting points for implementation and measurement, not measured capacity claims.
- Do not automatically launch an agent if the baseline contains read failures, limit violations, or unstable files. Users must adjust the scope and retry. Deliberately excluded files remain visibly unprotected.
- If capacity is exhausted or writes fail during a run, retain existing snapshots and clearly report interrupted protection. Do not silently delete history or automatically terminate the agent.
- Recovery cannot be guaranteed for excluded files, failed backups, or files that existed only between observations.

## 6. Release acceptance scenarios

| Scenario | Required outcome |
| --- | --- |
| A file is modified or deleted | Restore content from the pre-launch baseline after showing a preview |
| Undo creation of a new file | Clearly show that the file will be deleted; save its current contents before execution |
| A user manually edits a file afterward | Historical undo detects a conflict and refuses to overwrite; allow exporting the old version |
| A file changes after the preview | Invalidate the original confirmation and require a new preview |
| Two controlled sessions target the same or nested directories | Reject the second launch |
| The agent or service crashes | Committed snapshots remain readable; reconcile session status; never report an unverified recovery as successful |
| Disk full, unreadable files, or continuous writes | Explicitly report omissions or failures; do not show complete protection |
| A symbolic link points outside the workspace | Do not read, overwrite, or delete its target |
| A batch recovery fails partway through | Keep the recovery journal and pre-recovery versions; show completed, failed, and unattempted files |
| A mock agent writes 100 files in succession | A final scan agrees with protected file contents after stopping; event counts are not evidence of complete capture |

Record performance measurements against a fixed machine and dataset. Do not advertise zero overhead, universal undo, or exact capture of every operation.
