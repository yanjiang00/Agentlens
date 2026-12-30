# Install the AgentLens Linux preview

Use Linux with Python 3.11–3.14 and [pipx](https://pipx.pypa.io/). The Python wheel includes the dashboard, fonts and license notices. Installing dependencies normally needs network access. The demo runs offline without Node.js, Docker, an AI account or an API key.

## Install a tested wheel

1. Open a successful [main branch CI run](https://github.com/yanjiang00/Agentlens/actions/workflows/ci.yml?query=branch%3Amain) for M7.1 or later. Check the commit before installing. Download the `agentlens-rewind-linux` artifact and extract the ZIP into an empty directory. CI retains artifacts for 14 days. If the artifact is unavailable, [build a wheel](#build-a-wheel-from-source).
2. In the directory containing the single `.whl` file, run

```sh
pipx install ./agentlens_rewind-*.whl
agentlens-rewind --version
agentlens-rewind demo
```

3. Review the three changes. Type `yes` to restore `main.py` or press Enter to cancel. The CLI demo uses a temporary project and removes it on exit.

This project has no PyPI release. The `agentlens` distribution on PyPI belongs to another project. Use the local wheel path including `./`. The console command is `agentlens-rewind`. pipx isolates the internal `agentlens` Python package from other applications.

## Open the dashboard

Start the local service in one terminal and leave it running.

```sh
agentlens-rewind serve
```

In another terminal, generate a one-time link.

```sh
agentlens-rewind dashboard
```

Open the link within 60 seconds. Keep it private. Select **Run demo** and wait for the mock agent to finish. Open **File changes**, inspect `draft.txt` and choose **Preview undo**. Confirm the path and select **Restore file**. The web demo keeps its temporary project and records the session in your local history.

For regular use, replace `python3 -m agentlens` in the [source examples](../README.md#run-a-controlled-session) with `agentlens-rewind`. Keep global options before the command. Source examples that reference `scripts/` require a checkout.

## Troubleshooting

- If the command is missing, run `pipx ensurepath` and reopen the terminal. Check `pipx list`.
- To select a supported interpreter, pass `--python python3.13` to `pipx install` with that interpreter on PATH.
- If port 8765 is busy, choose another port for both commands, for example `agentlens-rewind --port 8888 serve` and `agentlens-rewind --port 8888 dashboard`. Use the same data directory for both.
- If the link expires or the service restarts, run the dashboard command again.
- The wheel's `py3-none-any` suffix describes the Python code in the archive. Process supervision still needs Linux. For macOS and Windows see the [container instructions](docker.md).

## Upgrade or uninstall

Finish controlled tasks, stop the service with Ctrl+C and [back up your history](../README.md#back-up-data-clean-up-or-uninstall). Run `pipx uninstall agentlens-rewind`. To upgrade, install the new wheel from a separate directory. Uninstalling the application leaves the history store and project files in place. The default store is `~/.local/share/agentlens`. Backups are unencrypted.

## Build a wheel from source

Maintainers need Python 3.11–3.14, Node.js 22.12+ and npm. From the repository root, use a fresh virtual environment and an empty output directory.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install build==1.6.1 pipx==1.22.0 twine==7.0.0
npm --prefix web ci --ignore-scripts --no-audit --no-fund
npm --prefix web run build
.venv/bin/python -m build
.venv/bin/python -m twine check --strict dist/*
.venv/bin/python tests/package_smoke.py dist/*.whl
```

The build produces a source archive and builds the wheel from that archive. Both include the compiled interface. Regenerate it after frontend changes. A checkout without the built assets will fail packaging with instructions. The source archive includes the frontend sources and lockfile for rebuilding.

The [installation test](../tests/package_smoke.py) uses a temporary pipx home and a separate working directory. Only the installed commands appear on the runtime PATH. It checks the CLI, browser assets, a local session, a diff and confirmed recovery. It binds a temporary loopback port and leaves your application data alone. To install the result for regular use, run `pipx install ./dist/agentlens_rewind-*.whl` from the repository root.
