# Undo selected changes in the dashboard

Use **File changes** after a controlled session ends. Each row represents one observed change. You can undo changes to different files from different moments in the same session.

## Select the versions

1. Stop other writers, including editors with autosave and background builds. Open the session and choose **File changes**.
2. Open **View diff** to inspect what changed, then check the rows to undo. A file can appear several times. Select one row per path. To choose another version, uncheck the first one.
3. **Select page** adds the available, unselected files on that page in display order. If a page offers multiple changes to the same unselected file, choose the desired row first. Use **Older** or **Newer** to add files from other pages. Choose **Clear** to remove all selections.
4. Choose **Review undo**. Expand each file to inspect its reverse diff and checkpoint details. Check the workspace, action and order before pressing **Undo N files**. **Back to selection** discards the preview and keeps the selected rows.

![The demo session with three selected changes and one unselected file](file-selection.png)

The dashboard accepts up to 50 distinct paths. The combined preview is limited to 2 MiB. If the selection is too large, review smaller groups. Binary files, non-printable content and versions over 128 KiB have a metadata preview. A row marked **Released** depends on a [released checkpoint](storage.md) and cannot be selected.

## Read the preview

In the [mock demo](../README.md#try-the-dashboard), select the following changes before performing any individual undo.

| Selected change | Undo action | Result |
| --- | --- | --- |
| Modified `config.json` | Overwrite | Return to the version immediately before that edit |
| Created `tests/test_pricing.py` | Delete | Remove the created file if its current version still matches |
| Deleted `draft.txt` | Restore | Recreate the saved file if the path is still absent and its parent exists |

![One confirmation with a separate reverse diff for each file](batch-undo.png)

For example, a file edited at checkpoints 2 and 5 may have an earlier version at checkpoint 1. Undoing the last edit brings back the version just before checkpoint 5. Selecting an older row can cause a conflict if the file no longer matches the result of that edit. To compare specific checkpoints directly, use the [CLI](../README.md#recover-several-files-or-export-a-copy).

## Handle conflicts and interruptions

The preview expires after two minutes and can be used once. At confirmation AgentLens checks all selected paths, current versions, file identities, exclusions and backups again. If a check fails before the first write, the workspace stays unchanged. Keep your manual edits. Use **Download checkpoint** on an individual change to inspect an earlier copy when available.

**A batch can finish partially.** AgentLens writes in the order shown and verifies each file before continuing. On a failure, earlier verified changes stay in place and later files are skipped. Inspect the file where execution stopped. It may have changed before verification failed. After a lost connection, check **Activity** for each verified undo and inspect the recovery journal before trying again.

```sh
python3 -m agentlens --workspace /absolute/path/to/project history
```

Use the same data directory as the service. The command checks interrupted journal entries against the current files without repeating writes. Review the current state before making a new selection. File recovery cannot reverse operations in a database or remote service.
