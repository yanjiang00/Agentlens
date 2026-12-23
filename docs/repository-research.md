# Repository research

Reviewed: 2026-12-23. Purpose: inform product scope and architecture.

This review used read-only access to public documentation and selected source files. Reference projects were not cloned, installed, or executed. No source code, tests, assets, or branding were copied. Most links target moving branches, and retrieved pages may be cached; these notes are not a full source audit or evidence of local compatibility testing. Before introducing dependencies or reusing code, pin versions and check the applicable license and attribution requirements.

## 1. Cline: Make checkpoints visible to users

**Sources:** [Checkpoint documentation](https://github.com/cline/cline/blob/main/docs/core-workflows/checkpoints.mdx). It describes a separate shadow Git repository, Compare and Restore actions, and distinct restoration options for files and task history.

**Useful idea:** Let users inspect differences before choosing what to restore. Keep checkpoint storage separate from the user's everyday Git history.

**Application here:** Provide explicit history, diff, and recovery-preview views. Restoring files must not imply restoring an agent's conversation or runtime state.

**Limitations:** Cline can capture checkpoints at its own tool execution boundaries. An independent observer lacks those boundaries and cannot make the same per-operation snapshot promise. Our first release uses an independent content store to avoid requiring Git and to include untracked files. Any efficiency advantage needs measurement.

## 2. Aider: Check current state before undoing

**Sources:** [Git integration documentation](https://github.com/Aider-AI/aider/blob/main/aider/website/docs/git.md); [`cmd_undo` / `raw_cmd_undo` in the command implementation](https://github.com/Aider-AI/aider/blob/main/aider/commands.py). The reviewed implementation checks whether a commit belongs to the current session and refuses undo when affected files have uncommitted changes.

**Useful idea:** Having an old version does not establish that overwriting the current version is safe. Check the target, its provenance, and current state.

**Application here:** Require the current content to match the historical change's result before undoing it. Subsequent manual edits create conflicts, and writes after preview invalidate confirmation. Allow exporting an old version without overwriting the workspace.

**Limitations:** Our recovery does not require Git commits or automatically commit pre-existing user edits. Treat backup coverage and Git history separately.

## 3. Claude Squad: Manage session identity with its workspace

**Sources:** [Repository overview](https://github.com/smtg-ai/claude-squad); [`session/instance.go`](https://github.com/smtg-ai/claude-squad/blob/main/session/instance.go). The project describes multiple terminal agents and separate Git workspaces; the reviewed session object includes paths, programs, states, and workspace associations.

**Useful idea:** Treat a session as a persistent product object rather than a temporary PID. Separate workspaces reduce direct write contention between tasks.

**Application here:** Store session IDs and workspace IDs separately from process identity. Allow only one controlled session per workspace initially; consider explicitly created worktrees later.

**Limitations:** Worktrees do not isolate network access, external files, or databases, and do not eliminate later merge conflicts. The first release does not introduce tmux or full task orchestration. Define our own suspension semantics before implementing them.

## 4. MCP Inspector: Test the protocol without a model

**Sources:** [Repository overview](https://github.com/modelcontextprotocol/inspector/blob/main/README.md); [CLI documentation](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md). The documentation covers CLI tool discovery and invocation, and the repository includes independent test servers.

**Useful idea:** Validate connections, tool lists, results, and errors with deterministic protocol tests. UI and automation should exercise the same protocol capabilities.

**Application here:** Once the read-only MCP server exists, use Inspector and mock servers for interoperability checks. CI does not need a real AI agent to initiate calls.

**Limitations:** Inspector is a protocol debugging tool, not a system-wide file auditor. Visibility into MCP messages does not establish visibility into, or reversibility of, every agent action. Dashboard notifications remain a separate channel from MCP transport.

## 5. restic: Persist content before publishing a snapshot

**Source:** [Repository format and write-order design](https://github.com/restic/restic/blob/master/doc/design.rst). It describes content objects, snapshot references, and the requirement that snapshots reference content already durably stored.

**Useful idea:** Backup reliability depends on references, persistence ordering, verification, and cleanup rules together. A successful file copy alone is insufficient.

**Application here:** Separate immutable content objects from checkpoint manifests. Persist content before committing metadata. Use pre-recovery snapshots and per-file journals. When the initial storage budget is reached, stop adding backups and report it rather than silently deleting restore points.

**Limitations:** Borrow snapshot organization and persistence principles only. Do not reproduce restic's format, chunking system, remote storage, or encryption implementation in the first release, or claim the reliability of a mature backup system.

## 6. Resulting design decisions

| Decision | Inspiration | Validation |
| --- | --- | --- |
| Show diffs, preview, then confirm recovery | Cline | Demonstrate every path to be overwritten or deleted in the UI |
| Conflict on subsequent manual edits during historical undo | Aider | Manually edit after an observed change; undo must refuse |
| Separate sessions from PIDs and limit workspace concurrency | Claude Squad | Test process restarts, path aliases, and nested paths |
| Start MCP integration read-only before adding a proxy | Inspector and our product scope | Run protocol integration tests without a model |
| Persist content before marking a checkpoint complete | restic | Inject interruption at each persistence boundary and restart |

These are decisions for this project. They do not imply that the reference projects implement all of our constraints in the same way.
