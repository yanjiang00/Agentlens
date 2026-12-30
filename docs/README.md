# AgentLens documentation

[Project home](../README.md) · [Install AgentLens](installation.md) · [Try the dashboard](sessions.md#try-the-dashboard)

Run a non-interactive command through the local service to capture a baseline, observe changes, and save a final checkpoint. Review the timeline, compare file versions, and confirm undo in the local dashboard or terminal. A [read-only MCP server](mcp.md) lets a local client inspect one workspace. No model key or AI account is required.

## Guides and reference

| Document | Contents |
| --- | --- |
| [Installation](installation.md) | Linux and macOS previews, pipx, troubleshooting, local builds and installation checks |
| [Releasing](releasing.md) | Trusted publishing setup, release checks, GitHub downloads and PyPI verification |
| [Sessions](sessions.md) | Dashboard demo, agent launches, live output and CLI examples |
| [File recovery](recovery.md) | Checkpoints, diffs, undo, export, storage limits and uninstalling |
| [Product scope](product-scope.md) | Target users, first release features, limitations, and acceptance scenarios |
| [Architecture](architecture.md) | Components, data flow, snapshots, and recovery constraints |
| [Batch undo](batch-undo.md) | Select changes across pages, verify results and handle conflicts |
| [Process discovery](processes.md) | Read-only matches, npm entry points and privacy limits |
| [Alert rules](alerts.md) | Default thresholds, session settings and CLI configuration |
| [Storage management](storage.md) | Usage, cleanup previews, shared content and interrupted cleanup |
| [Read-only MCP](mcp.md) | Workspace selection, tool arguments, preview privacy and Inspector tests |
| [MCP proxy](mcp-proxy.md) | Connect a local stdio server and review recorded tool calls |
| [Validation](validation.md) | Live CLI fixture, mock acceptance checks, timing and dependency notices |
| [Docker and CI/CD](docker.md) | Container workflows, platform limits, tests, and versioned image publishing |
| [Roadmap](roadmap.md) | Milestones with acceptance criteria |
| [Repository research](repository-research.md) | Sources, useful design ideas, and their application to this project |

## Common tasks

- [Launch a supported agent](sessions.md#launch-a-local-agent) or [record a batch command](sessions.md#run-a-controlled-session).
- [Inspect an alert](sessions.md#review-session-alerts) or [review live output](sessions.md#watch-live-output).
- [Restore several files or export a copy](recovery.md#recover-several-files-or-export-a-copy).
- [Review coverage and exclusions](recovery.md#coverage-and-storage) before recording sensitive projects.
- [Back up or uninstall](recovery.md#back-up-data-clean-up-or-uninstall).

## Run the tests

With the service dependencies installed, run the full suite. Integration tests bind temporary loopback ports and use disposable workspaces.

```sh
.venv/bin/python -m unittest discover -s tests -v
```

For just the standard-library checkpoint tests, run `python3 -m unittest discover -s tests -p test_checkpoints.py`.

For the optional browser smoke test, build the dashboard first and keep `node` on PATH. The test starts its own service with disposable storage and a local Node fixture.

```sh
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python tests/dashboard_smoke.py
```

## Principles

- **Local first:** run on your own machine, with no account required.
- **No model API key required:** core features do not call language models. Your existing agents retain their own authentication, subscriptions, and usage costs.
- **No telemetry by default:** keep data on your machine and make backup coverage, omissions, and monitoring interruptions visible.
- **Controlled sessions first:** establish reliable session records and file recovery before expanding process discovery, MCP support, and platform coverage.

## First release workflow

Select a workspace → capture a baseline → launch a controlled process → save observed file versions → inspect diffs → stop the process → preview and confirm recovery.

The [M4 validation record](validation.md) covers an authenticated non-interactive CLI invocation, a controlled stop, a failed output write and verified recovery. A separate [offline Gemini CLI replay](validation.md#gemini-cli-offline-replay) exercises the real file tool using synthetic model responses. This preview does not claim general compatibility with interactive agents.

## License

Licensed under the [MIT License](../LICENSE).
