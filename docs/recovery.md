# File recovery and storage

[Documentation](README.md) · [Record a session](sessions.md) · [Batch undo](batch-undo.md)

For a recorded session, open **File changes** after it ends. Select the file, review the diff and choose **Preview undo**. Check the reverse diff and confirm the exact path and action. The **Activity** tab records verified results. [Try the mock session](sessions.md#try-the-dashboard) to practice without using a real project.

The examples below use a source checkout. With the installed wheel, replace `python3 -m agentlens` with `agentlens-rewind`.

## Capture checkpoints manually

Choose a small local project and pause other writers before each snapshot and throughout recovery. Run the first command before starting your agent. Run the remaining commands after it exits. Replace the sample path, checkpoint IDs, and filename with your own.

```sh
python3 -m agentlens --workspace /path/to/project snapshot

python3 -m agentlens --workspace /path/to/project snapshot
python3 -m agentlens --workspace /path/to/project history
python3 -m agentlens --workspace /path/to/project diff 1 2
python3 -m agentlens --workspace /path/to/project undo 1 2 main.py
```

`undo 1 2 main.py` restores the file from checkpoint 1 only if the current content and basic permissions match checkpoint 2. A file created between checkpoints will be deleted on confirmation. A deleted file can be restored if its parent directory still exists. Review the preview and type `yes` within two minutes. If a recovery is interrupted, run `history` to check the observed result.

## Recover several files or export a copy

In the dashboard, open **File changes** for a finished session. Check up to 50 distinct files across pages and choose **Review undo**. Each selection reverses one recorded change, so the files can use different checkpoint pairs. Review the paths, actions and order before confirming. The [batch undo guide](batch-undo.md) explains conflicts and interrupted writes.

![Review three selected changes before confirming batch undo](batch-undo.png)

The CLI accepts multiple paths from the same checkpoint pair. Review each reverse diff and confirm once. AgentLens verifies all selected files and their backups before changing the first one. It applies paths in the order shown. A later failure leaves earlier changes in place and stops the batch. Check `history` for verified, interrupted and unattempted entries. The combined preview limit is 2 MiB.

Set `project` to your workspace and substitute the checkpoint IDs and paths from your history.

```sh
project=/path/to/project
python3 -m agentlens --workspace "$project" undo 1 3 note.txt src/main.py
python3 -m agentlens --workspace "$project" history
```

If a manual edit conflicts with an undo, use **Download checkpoint** in the file diff to save the previous version. For a specific checkpoint, export to a new file in an existing directory outside the project and history store. This command writes a private copy (mode 0600) and refuses an existing destination.

```sh
python3 -m agentlens --workspace "$project" export 1 note.txt "$HOME/note.original.txt"
```

## Coverage and storage

- Checkpoints record states at scan time. They can miss intermediate writes and cannot identify the writer or reverse external actions such as database updates.
- The scanner includes untracked files. It skips symbolic links, files with multiple hard links, special files, and [excluded names](../agentlens/workspace.py) such as `.git`, `.env`, and `node_modules`. Review the exclusions before using sensitive projects. Backups are unencrypted.
- The default store is `~/.local/share/agentlens`. To change it, pass `--data-dir /private/path` before the command each time. Use a dedicated directory outside the workspace with mode `0700`.
- Add optional exclusions in `exclude.txt` inside the store, one UTF-8 filename pattern per line. For example, put `*.sqlite` and `private` on separate lines. Each pattern matches a file or directory name at any depth. Slashes are rejected. The built-in rules stay active. Check **Exclusions** after a snapshot. New rules leave previously stored content intact.
- Limits are 10 MiB per file, 10,000 files per checkpoint, and 1 GiB of stored content. A failed scan can leave unreferenced content. AgentLens never deletes history automatically.
- Keep other editors, builds, and agents idle during recovery. AgentLens checks for intervening edits but cannot lock out external writers. It restores file contents and basic permission bits. Ownership, timestamps, ACLs, and extended attributes are outside this preview's scope.

## Manage local storage

Open **Local storage** at the bottom of the sessions sidebar. Review the content budget, database size and available checkpoints across all workspaces. Finish all controlled sessions before cleanup.

| Option | Effect after confirmation |
| --- | --- |
| **Review unused content** | Remove verified files that no checkpoint references. All checkpoints remain available. |
| **Review session** | Permanently release eligible checkpoints from the selected session. File events remain visible. Diffs, exports and undo that need a released checkpoint become unavailable. |

These commands show usage and previews without applying changes. Substitute the ID of an ended session for `SESSION_ID`.

```sh
python3 -m agentlens storage
python3 -m agentlens cleanup
python3 -m agentlens cleanup --session SESSION_ID
```

Add `--apply` to a cleanup command to review the plan again and confirm with `yes`. [Check the cleanup rules](storage.md) and export anything you might need before releasing checkpoints. Workspace files stay unchanged.

## Back up data, clean up or uninstall

1. Stop controlled tasks, close the service and finish any CLI operations. Export individual files as needed. For a full offline backup, copy the private data directory as a unit, including `history.sqlite3`, `blobs/` and any rules. Keep permissions private. History uses the original workspace path, device and inode. Moving a project can prevent in-place recovery.
2. To uninstall the source checkout, preserve your own changes first. Remove the checkout and its generated `.venv`, `web/node_modules` and `agentlens/static` directories. This installation creates no background startup service. The history store is separate.
3. Keep the store for future use or delete only the dedicated AgentLens directory after verifying your backup. Removing the store destroys the local recovery history. Do not delete individual blobs, which may be shared across checkpoints. Remove temporary web demo projects only after checking the exact paths shown in their sessions. For containers, see [volume cleanup](docker.md#start-with-an-isolated-workspace).
