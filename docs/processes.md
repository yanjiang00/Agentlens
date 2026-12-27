# Discover external CLI processes

Open **Processes** in the top bar or run `python3 -m agentlens processes` while the local service is running. The panel refreshes every 2.5 seconds while open. It reports the Linux PID, status, resident memory and sampled CPU usage for possible Codex, Claude Code and Gemini CLI processes. CPU needs two samples. A sleeping process may be waiting for work, input or a network response.

External matches are read-only. You cannot pause, stop or recover one through the list. To capture file history, start a new [controlled session](../README.md#run-a-controlled-session). Discovery skips members of managed Linux sessions and processes with another effective user ID.

## How to read a match

| Dashboard label | API `match` | Evidence |
| --- | --- | --- |
| Executable match | `executable` | The process executable has the device and inode of a CLI registered at service startup. |
| Node script match | `script` | The process runs the registered Node runtime and names an exact registered script entry point. This check is optional. |
| Name only | `name` | The Linux process name matches a known CLI name. Different programs can use the same name. |

These observations cannot prove what code is running or identify who changed a file. Processes can change their displayed names and arguments. A launcher and a child process can both appear.

## Include npm-style installations

Use the native Linux service with `node` and the CLI on absolute PATH entries. Finish controlled sessions before restarting. Keep your existing `--data-dir`, port and workspace grants if applicable.

```sh
.venv/bin/python -m agentlens serve --match-node-scripts
```

Open a new [dashboard link](../README.md#try-the-dashboard), choose **Processes** and expand the matching status. The panel lists the eligible profiles. If the CLI is outside PATH, add an override such as `--agent-path gemini=/absolute/path/to/gemini`. Use a trusted executable entry point. The same registration is used for dashboard launches when you approve a workspace.

The screenshot below uses a temporary script registered as Gemini CLI. The example runs locally without a provider request.

![A read-only Gemini CLI match from a temporary Node fixture](node-match.png)

### Troubleshooting

- **No registered Node scripts** means no registered executable resolved to a file ending in `.js`, `.cjs` or `.mjs`. Native binaries still use the standard checks.
- **No script match** can mean a different Node installation, a relative script path, a shell wrapper, an intervening Node flag, a rewritten process title or restricted access to Linux process metadata. The scanner accepts `node`, `nodejs` or the registered runtime paths as the launch name. The next field must be the exact absolute CLI entry path or its resolved target. A shared target registered for multiple profiles is ambiguous. A unique alias can still match.
- **After an upgrade**, restart the service to refresh executable identities. If a script or its symlink changes, the old registration may no longer match.
- **In Docker**, the panel sees only the container's processes. The standard runtime image has no Node installation. Use the native service to inspect local host CLIs.

## Privacy

The option is off by default. In that mode discovery never opens process command lines. When enabled with eligible scripts, it compares the first two fields of matching Node processes against known names and paths, one byte at a time. This can examine a prefix of an unrelated Node process's first argument. It stops on a mismatch and never scans later fields for a CLI name or task. It does not read working directories or environment variables.

The process API omits command lines, script paths and prompts. Discovery keeps previous CPU samples in memory and writes no process list to SQLite. The separate launcher catalog exposes configured CLI paths to authenticated dashboards. Restart without `--match-node-scripts` to disable the extra check.
