# Manage local storage

Open **Local storage** at the bottom of the sessions sidebar. On a narrow screen, open the sessions menu first. The panel covers all workspaces in the selected store. Use **Refresh** to check the latest totals.

![Local storage showing content usage, checkpoint counts and the two cleanup options](storage.png)

## What counts toward the limit

The default content budget is 1 GiB. AgentLens stores identical file contents once, even across projects. The usage figure sums entry sizes in the store's `blobs/` directory, including leftover temporary entries. The database figure counts SQLite pages separately. These are logical sizes. Filesystem allocation, compression and the SQLite journal can affect actual disk usage.

Use `python3 -m agentlens storage` to print the figures in bytes, counts of available and released checkpoints, and the number of sessions without a confirmed end. These CLI commands work with an existing store while the service is offline. For a custom store, put `--data-dir /absolute/path` before the command. The `--workspace` option does not limit store-wide cleanup.

## Choose a cleanup scope

Finish all active sessions first. A paused or unverified session also blocks cleanup. If a previous service stopped unexpectedly, restart the service so it can check process identities. Retry a busy store once the current capture or recovery finishes.

### Unused content

Choose **Review unused content** or run the preview below. This includes valid content files left over from failed scans or interrupted cleanup. AgentLens checks all workspaces, including projects that no longer exist on disk.

```sh
python3 -m agentlens cleanup
```

All checkpoint references stay intact. The preview skips symbolic links, files with multiple hard links, special files, oversized entries and unexpected names. Missing or unsafe referenced content blocks cleanup. Execution verifies the contents of every removal candidate before applying the plan. A failed check calls for inspecting the store and backups.

### Checkpoints from one ended session

Select a session in the sidebar and choose **Review session**. In the CLI, substitute its numeric ID for `SESSION_ID`.

```sh
python3 -m agentlens cleanup --session SESSION_ID
```

The preview lists the workspace, checkpoint IDs, number of stored files and potential savings. It can include the baseline and final checkpoint, even for the most recent session. Any manual snapshot, checkpoint referenced by another session, or checkpoint involved in a recorded recovery stays available. This includes both versions of an interrupted recovery. Unrelated unused content stays outside this plan.

**Release is permanent.** Export important versions or [back up the store](../README.md#back-up-data-clean-up-or-uninstall) first. Even a plan showing zero bytes can release checkpoints when all contents are shared. The activity timeline keeps file paths, timestamps and original IDs. Released checkpoints disappear from the available count and CLI checkpoint list. Any diff, export, recovery or MCP rollback preview that depends on one becomes unavailable. Workspace files stay unchanged.

## Confirm or cancel

The dashboard shows a separate confirmation screen. The CLI only prompts when you add `--apply` to the chosen command. Review the fresh preview, then type `yes` to proceed. Any other answer cancels. In Docker, use `docker compose exec agentlens agentlens storage` or `docker compose exec agentlens agentlens cleanup` against the container store.

The preview expires after two minutes. AgentLens takes the store lock again and verifies the selection before execution. If the selection changed, request another preview. If cleanup stopped **after** committing a release, review unused content again to remove leftover files. The release itself is already recorded.

Cleanup keeps session metadata, events, exclusions and recovery records. SQLite can reuse freed pages internally. Its database file may stay the same size. This feature does not perform secure erasure or automatic retention. Keep the private store protected from other writers.
