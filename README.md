# AgentLens

**Undo a coding agent’s file changes, even before your first commit.**

Launch a command through AgentLens. It saves a local checkpoint before the command runs, so you can review the diff and restore just the files you choose.

![A mock agent deletes draft.txt. The user reviews the diff, restores the file and sees the verified result in Activity.](docs/restore.gif)

## Try it on Linux or macOS (preview)

Download `python-dist` from a [successful main build](https://github.com/yanjiang00/Agentlens/actions/workflows/ci.yml?query=branch%3Amain) with both native Mac checks passing. Unzip it and run this in the extracted folder with [pipx](https://pipx.pypa.io/) and Python 3.13.

```sh
pipx install ./agentlens_rewind-*.whl && agentlens-rewind start
```

Select **Run demo** to try the recovery above in a temporary project. No Node.js, Docker, account or model API key required.

[Installation and troubleshooting](docs/installation.md) · [Build from source](docs/installation.md#build-a-wheel-from-source)

## Why use it alongside Git?

An agent adds a useful test but deletes your untracked `draft.txt`. If you never staged, stashed or committed the draft, Git has no saved version to restore. AgentLens can bring it back from the pre-run checkpoint while keeping the new test and leaving the Git staging area untouched.

AgentLens records workspace changes during a session. Other programs can edit the same files. [Check what gets backed up](docs/recovery.md#coverage-and-storage) before using it on a real project.

[Documentation](docs/README.md) · [Roadmap](docs/roadmap.md) · [MIT license](LICENSE)
