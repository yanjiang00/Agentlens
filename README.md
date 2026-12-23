# AgentLens

Inspect file changes during a coding session and undo a change after reviewing the diff.

**M1 preview · Linux · Python 3.11+ · Standard library only**

The CLI supports manual checkpoints, diffs, and single-file undo. Automatic observation, supervision of real agents, the web dashboard, and MCP integration are planned. AgentLens is a working title.

## Try it in a temporary workspace

From the repository root, run

```sh
python3 -m agentlens demo
```

The demo captures a baseline, runs a mock agent in a separate process, and shows three changes. It then previews the reverse diff for `main.py`. Type `yes` to restore just that file or press Enter to cancel. The temporary workspace and its history are removed on exit. The demo needs no network access, model key, or AI account.

## Inspect your own workspace

Choose a small local project and pause other writers before each snapshot and throughout recovery. Run the first command before starting your agent. Run the remaining commands after it exits. Replace the sample path, checkpoint IDs, and filename with your own.

```sh
python3 -m agentlens --workspace /path/to/project snapshot

python3 -m agentlens --workspace /path/to/project snapshot
python3 -m agentlens --workspace /path/to/project history
python3 -m agentlens --workspace /path/to/project diff 1 2
python3 -m agentlens --workspace /path/to/project undo 1 2 main.py
```

`undo 1 2 main.py` restores the file from checkpoint 1 only if the current content and basic permissions match checkpoint 2. A file created between checkpoints will be deleted on confirmation. A deleted file can be restored if its parent directory still exists. Review the preview and type `yes` within two minutes. If a recovery is interrupted, run `history` to check the observed result.

### Coverage and storage

- Checkpoints record states at scan time. They can miss intermediate writes and cannot identify the writer or reverse external actions such as database updates.
- The scanner includes untracked files. It skips symbolic links, files with multiple hard links, special files, and [excluded names](agentlens/workspace.py) such as `.git`, `.env`, and `node_modules`. Review the exclusions before using sensitive projects. Backups are unencrypted.
- The default store is `~/.local/share/agentlens`. To change it, pass `--data-dir /private/path` before the command each time. Use a dedicated directory outside the workspace with mode `0700`.
- Limits are 10 MiB per file, 10,000 files per checkpoint, and 1 GiB of stored content. A failed scan can leave unreferenced content. There is no automatic cleanup yet.
- Keep other editors, builds, and agents idle during recovery. The CLI checks for intervening edits but cannot lock out external writers. It restores file contents and basic permission bits. Ownership, timestamps, ACLs, and extended attributes are outside this preview's scope.

## Run the tests

```sh
python3 -m unittest discover -s tests -v
```

## Principles

- **Local first:** run on your own machine, with no account required.
- **No model API key required:** core features do not call language models. Your existing agents retain their own authentication, subscriptions, and usage costs.
- **No telemetry by default:** keep data on your machine and make backup coverage, omissions, and monitoring interruptions visible.
- **Controlled sessions first:** establish reliable session records and file recovery before expanding process discovery, MCP support, and platform coverage.

## First release workflow

Select a workspace → capture a baseline → launch a controlled process → save observed file versions → inspect diffs → stop the process → preview and confirm recovery.

Before the first release, we plan to validate non-interactive execution of one real CLI using its existing authentication.

## Documentation

| Document | Contents |
| --- | --- |
| [Product scope](docs/product-scope.md) | Target users, first release features, limitations, and acceptance scenarios |
| [Architecture](docs/architecture.md) | Components, data flow, snapshots, and recovery constraints |
| [Roadmap](docs/roadmap.md) | Milestones with acceptance criteria |
| [Repository research](docs/repository-research.md) | Sources, useful design ideas, and their application to this project |

## License

Licensed under the [MIT License](LICENSE).
