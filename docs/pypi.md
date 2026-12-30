# AgentLens

Review a coding agent’s file changes and recover selected files, including untracked drafts. AgentLens saves a checkpoint before launching a command and records changes until the session ends.

```sh
pipx install agentlens-rewind
agentlens-rewind start
```

Choose **Run demo** in the local dashboard. Review the deletion of `draft.txt`, open the reverse diff and confirm the restore. For a terminal-only walkthrough, run `agentlens-rewind demo`.

The wheel includes the dashboard. No Node.js, Docker, model key or AgentLens account is required. Use Python 3.11–3.14 on Linux. The native macOS preview targets Python 3.13 on local APFS volumes. Pause, resume and external process discovery require Linux.

Snapshots are local and unencrypted. Other programs may change files during a session. Check coverage and stop other writers before restoring. Recovery covers regular files in the selected workspace. It cannot reverse remote requests, database transactions or other external side effects.

[Installation](https://github.com/yanjiang00/Agentlens/blob/main/docs/installation.md) · [Recording sessions](https://github.com/yanjiang00/Agentlens/blob/main/docs/sessions.md) · [Recovery limits](https://github.com/yanjiang00/Agentlens/blob/main/docs/recovery.md) · [Source and MIT license](https://github.com/yanjiang00/Agentlens)
