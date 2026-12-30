# Install AgentLens

Use [pipx](https://pipx.pypa.io/) with Python 3.11–3.14 on Linux or Python 3.13 for the [macOS preview](#native-macos-preview). The wheel includes the dashboard, fonts and license notices. Installing dependencies normally needs network access. The demo runs offline without Node.js, Docker, an AI account or an API key.

## Install a tested wheel

1. Open a successful [main branch CI run](https://github.com/yanjiang00/Agentlens/actions/workflows/ci.yml?query=branch%3Amain). Check the commit before installing. Download the `python-dist` artifact and extract the ZIP into an empty directory. On Linux, the `agentlens-rewind-linux` artifact also provides the wheel alone, including for earlier M7.2 builds. CI retains artifacts for 14 days. If unavailable, [build a wheel](#build-a-wheel-from-source).
2. In the directory containing the single `.whl` file, run

```sh
pipx install ./agentlens_rewind-*.whl
agentlens-rewind --version
agentlens-rewind demo
```

3. Review the three changes. Type `yes` to restore `main.py` or press Enter to cancel. The CLI demo uses a temporary project and removes it on exit.

The [first PyPI release](releasing.md) is pending. Until the project publishes its own distribution, use the local wheel path including `./`. The `agentlens` distribution on PyPI belongs to another project. The console command is `agentlens-rewind`.

## Native macOS preview

Use the wheel from a build where **both** native macOS jobs passed. The preview targets Apple silicon and Intel Macs running macOS 15 with a local APFS project. Try the dashboard demo before using a real project. Controlled commands, file monitoring, diffs and confirmed undo are the focus of the preview.

Pause, resume, external process discovery and `--match-node-scripts` require Linux. For a Mac agent, launch a non-interactive command through the [local service](sessions.md#run-a-controlled-session). If the browser stays closed, use `start --no-browser`.

Use consistent path spelling. The Mac preview folds case and Unicode variants when checking exclusions and overlapping paths, even on case-sensitive volumes. Recovery refuses a path that resolves to a differently spelled directory entry. Checkpoints preserve file contents and basic permissions. They omit Finder tags, extended attributes and ACLs.

## Open the dashboard

Start the local service and open the dashboard in your default browser.

```sh
agentlens-rewind start
```

Keep this terminal open. Closing a tab leaves the service running. After your sessions finish, press Ctrl+C in the original terminal to stop it. Running `start` again from another terminal opens a new tab and exits while the original service keeps running.

On a headless machine, or if opening the browser fails, the terminal shows a one-time link. To request a link explicitly, run

```sh
agentlens-rewind start --no-browser
```

Open the link within 60 seconds. Keep it private. Select **Run demo** and wait for the mock agent to finish. Open **File changes**, inspect `draft.txt` and choose **Preview undo**. Confirm the path and select **Restore file**. The web demo keeps its temporary project and records the session in your local history.

For scripts and service managers, `agentlens-rewind serve` runs without opening a browser or printing a ticket. `agentlens-rewind dashboard` prints a link for an existing service. Both commands remain available.

For regular use, replace `python3 -m agentlens` in the [source examples](sessions.md#run-a-controlled-session) with `agentlens-rewind`. Keep global options before the command. Source examples that reference `scripts/` require a checkout.

## Troubleshooting

- If the command is missing, run `pipx ensurepath` and reopen the terminal. Check `pipx list`.
- To select a supported interpreter, pass `--python python3.13` to `pipx install` with that interpreter on PATH.
- If another application uses port 8765, try `agentlens-rewind --port 8888 start`. Keep the same `--port` and `--data-dir` options before every command that connects to this service.
- If the link expires, a browser reports success without opening a tab, or the service restarts, repeat `start --no-browser` for a fresh link.
- To change workspace grants, executable paths or Node script matching, finish active sessions and stop the original service first. Start it with the desired [launch options](sessions.md#launch-a-local-agent). Reopening a running service leaves its permissions unchanged.
- The wheel's `py3-none-any` suffix describes the Python code in the archive. For Windows or a Linux container on macOS, see the [container instructions](docker.md).

## Upgrade or uninstall

Finish controlled tasks, stop the service with Ctrl+C and [back up your history](recovery.md#back-up-data-clean-up-or-uninstall). Run `pipx uninstall agentlens-rewind`. To upgrade, install the new wheel from a separate directory. Uninstalling the application leaves the history store and project files in place. The default store is `~/.local/share/agentlens`. Backups are unencrypted.

## Build a wheel from source

Maintainers need Python 3.11–3.14, Node.js 22.12+ and npm. From the repository root, use a fresh virtual environment and an empty output directory.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install build==1.6.1 pipx==1.22.0 twine==7.0.0
npm --prefix web ci --ignore-scripts --no-audit --no-fund
npm --prefix web run build
.venv/bin/python -m build
.venv/bin/python -m twine check --strict dist/*
.venv/bin/python -m scripts.check_release dist
.venv/bin/python tests/package_smoke.py dist/*.whl
```

The build produces a source archive and builds the wheel from that archive. Both include the compiled interface. Regenerate it after frontend changes. A checkout without the built assets will fail packaging with instructions. The source archive includes the frontend sources and lockfile for rebuilding.

The [installation test](../tests/package_smoke.py) uses a temporary pipx home and a separate working directory. Only the installed commands appear on the runtime PATH. It checks the CLI, browser assets, a local session, a diff and confirmed recovery. It binds a temporary loopback port and leaves your application data alone. To install the result for regular use, run `pipx install ./dist/agentlens_rewind-*.whl` from the repository root.
