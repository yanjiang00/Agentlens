# Validation record

## M7.4 Release preparation and M7.5 Mac preview

On 2026-12-30 the Linux suite passed 121 tests on each of Python 3.11, 3.12, 3.13 and 3.14. TypeScript, Vite, the Chromium recovery test and actionlint passed. The [release checks](../tests/test_release.py) covered development versions, mismatched tags, stale files, incorrect project names and inconsistent metadata. An isolated copy with version `0.1.0` passed strict distribution checks, accepted `v0.1.0` and rejected `v0.1.1`. Its pipx installation completed the CLI and dashboard recovery tests. No tag or public package was created.

The [Mac preview tests](../tests/test_macos.py) exercised process creation times, controlled edits, diff, undo, unsupported controls and path handling on Linux with a stand-in boot UUID. A separate failure case checked malformed UUID handling. Chromium received a simulated Mac capability response, hid the Linux controls and completed a demo. The [workflow](../.github/workflows/ci.yml) schedules native macOS 15 jobs on Apple silicon and Intel with Python 3.13, the real boot identifier and the same wheel as Linux. Native validation remains pending.

## M7.3 Recovery walkthrough

On 2026-12-30 Chromium recorded the [dashboard demo](sessions.md#try-the-dashboard) in a temporary project. The [15-second recording](restore.gif) shows the deletion of `draft.txt`, the diff, the reverse preview and the verified result in **Activity**. The restored draft matched its original text. The pricing code, configuration and new test matched their contents immediately before the undo.

A separate disposable Git repository contained a staged file with additional unstaged edits and a new untracked draft. Between two manual checkpoints the draft was removed and a test file was created. Restoring only the draft preserved the test, the unstaged edit and the exact bytes of the Git index. Neither exercise called a model.

## M7.2 One-command dashboard startup

On 2026-12-30 all 114 Linux tests passed locally on each of Python 3.11, 3.12, 3.13 and 3.14. The [startup tests](../tests/test_start.py) used a temporary store, loopback sockets and a stand-in browser. They covered opening a tab, opting out, a failed browser command, headless startup, stale files, single-use tickets, a second invocation, unchanged workspace grants and cleanup after Ctrl+C. A listener on a different port received no connections. An occupied port produced no dashboard link.

The TypeScript and Vite build passed. [Chromium](../tests/dashboard_smoke.py) checked the sign-in instructions on a custom port, connected with a link issued by `start --no-browser` against a running `serve` process and completed the recovery suite. The source archive and wheel passed strict metadata checks. The [pipx test](../tests/package_smoke.py) launched the installed `0.1.0.dev2` wheel, reopened the same service, inspected a diff and confirmed recovery of a deleted file.

The local WSL environment lacked a working Docker socket. Both AMD64 and ARM64 container jobs passed in [GitHub Actions for 5b79b52](https://github.com/yanjiang00/Agentlens/actions/runs/52699633702).

## M7.1 Linux wheel

On 2026-12-27 the Linux suite passed all 110 tests on each of Python 3.11, 3.12, 3.13 and 3.14. A separate [installation check](../tests/package_smoke.py) used pipx and Python 3.13.5 to install the local `agentlens-rewind` wheel outside the checkout. The runtime PATH contained only the pipx application directory. Both cancelling and confirming the CLI demo worked. With the service stopped, the CLI suggested the installed command without printing a traceback.

The TypeScript and Vite build passed. A packaging attempt in a temporary checkout without dashboard assets stopped with build instructions. The [normal build](installation.md#build-a-wheel-from-source) produced a source archive and built the wheel from it. Both passed `twine check --strict`. The wheel's Python files and dashboard assets matched the checkout byte for byte, and its dependencies matched `requirements.txt`.

The installed service served the JavaScript, CSS, font and license notices. The mock session recorded four changed files. The test read a diff and confirmed recovery of `draft.txt`. A separate Chromium run opened the installed dashboard, started the demo, previewed the undo and verified the restored file on disk. These checks used local artifacts and no model calls. PyPI publication and native macOS and Windows support remain pending.

## M6.9 configurable alert rules

On 2026-12-27 all 110 tests passed locally on Linux with each of Python 3.11, 3.12, 3.13 and 3.14. One concurrent Python 3.13 run ended with SIGTERM. A full rerun passed without code changes.

The [rule tests](../tests/test_alerts.py) covered the accepted ranges, disabled rules, independent resource durations, cooldowns and missing settings on older sessions. The [API tests](../tests/test_api.py) checked authorization, stale revisions, CLI edits and persistence after a service restart. Disabling file alerts during a running session left that session's threshold intact. The following session recorded all 60 changed paths with healthy protection and no alerts.

In a separate [offline MCP demo](alerts.md#try-it-locally), the repeated failure threshold was two and the loop rule was off. The proxy logged all 15 calls. The only alert linked to the second consecutive failure. The first attempt timed out during initialization in the sandbox. The same fixture completed on the local host. No model was called. These checks do not measure false positives on real workloads.

The TypeScript and Vite build passed. [Chromium](../tests/dashboard_smoke.py) rejected a zero file threshold, saved a threshold of eight and showed one alert for 12 new files. After resetting the default to 50, the session still showed eight. A 360-pixel viewport covered inspecting the saved rules and discarding an edit. The [AMD64 Compose test](../tests/docker_smoke.py) verified a threshold of 25, the session settings and the alert after container recreation.

## M6.8 dashboard batch undo

On 2026-12-27 all 103 tests passed locally on Linux with each of Python 3.11, 3.12, 3.13 and 3.14.

The [API tests](../tests/test_api.py) used a finished session with separate checkpoints for successive edits to one file, a deletion and a creation. They checked reverse diff direction, selection order, cancellation, single-use confirmation, mixed-session and duplicate-path rejection, stale files, released checkpoints and per-file activity. The single-event request format still passed its original checks.

The [recovery tests](../tests/test_checkpoints.py) injected a failure while writing the second of three files. The first file had a verified journal entry and a matching activity event. The second remained pending for inspection and the third stayed unattempted. A separate local exercise reversed 50 distinct checkpoint pairs in the requested order, verified 50 activity entries and compared the resulting file manifest with the original baseline.

The TypeScript and Vite build passed. [Chromium](../tests/dashboard_smoke.py) exercised cancellation, an intervening manual edit, a fresh preview and a successful two-file undo at a narrow viewport. A second fixture selected 11 changes across two pages and preserved the twelfth file. The AMD64 Compose test verified a two-file CLI recovery after container recreation and preserved the unselected sample.

## M6.7 Node script discovery

On 2026-12-27 all 98 tests passed locally on Linux with each of Python 3.11, 3.12, 3.13 and 3.14.

The [discovery tests](../tests/test_discovery.py) checked exact entry paths, aliases, ambiguous targets, changed scripts, runtime replacement, denied access and a bounded unbuffered read that stopped before a synthetic task. An in-memory stream recorded the final read position. The default configuration and wrong-runtime checks left the command line unopened.

The [API fixture](../tests/test_api.py) used Node.js 22.23.3, a temporary executable `.mjs` script and an npm-style `gemini` symlink. A private copy of Node isolated the runtime identity. With matching off, the process was absent. With matching on, the CLI and dashboard could see the external process while the same command under supervision stayed out of the list. An external stop request was denied. The synthetic task marker was absent from discovery results and the history database.

The TypeScript and Vite build passed. Chromium displayed the read-only script match at desktop and 360-pixel widths and removed it after the process exited. The same temporary `.cjs` installation also ran through the controlled launcher. The AMD64 Compose test passed with the default runtime image, which has no Node installation. These checks used local fixtures without a model request. The [example screenshot](processes.md#include-npm-style-installations) shows only a fixture process. No live Gemini, Claude or Codex session was required.

## M6.6 storage checks

On 2026-12-26 all 91 tests passed locally on Linux with each of Python 3.11, 3.12, 3.13 and 3.14.

The [cleanup tests](../tests/test_cleanup.py) used disposable stores. They covered shared content across workspaces, manual snapshots, recovery references, older databases, duplicate manifest keys, unsafe directory entries, changed candidates, expired plans and lock contention. A simulated unlink failure left the release committed. The next unused-content preview found both leftover files, and a second cleanup removed them.

In a separate capacity check, 128 distinct 64 KiB files filled 8 MiB. A manual snapshot and a session baseline shared those files. Rewriting 64 files brought usage to a temporary 12 MiB limit, which blocked another capture. The session preview estimated 4 MiB of savings. After confirmation, content usage measured 8 MiB and all 128 manual versions matched their original bytes. After restoring the fixture inputs, a new capture with three additional bytes succeeded. This test measured logical content size.

The [API tests](../tests/test_api.py) confirmed that an outstanding undo plan could no longer write after its checkpoints were released. A service restart retained the activity events and release markers. The TypeScript and Vite build passed. Chromium exercised review, cancellation, confirmation, a 360-pixel viewport, and the released file row. The AMD64 Compose test created unused content, verified the preview left it intact and checked that a confirmed cleanup restored the previous usage while preserving the original diff.

## M6.5 session alert checks

On 2026-12-26 the Linux suite passed 79 tests on each of Python 3.11, 3.12, 3.13 and 3.14. The [rule tests](../tests/test_alerts.py) used synthetic timestamps and process samples to check thresholds, cooldowns, pauses, missing samples, unrecognized names and session isolation. A short-lived command changed 100 files and exited with an error. Its file alert was recorded before session completion and protection remained healthy.

The [offline example](sessions.md#review-session-alerts) used the MCP Python SDK and the local read-only server to produce two tool alerts. The TypeScript and Vite build passed. Chromium checked empty and populated alert views, the source event ID, navigation back to the latest calls, reload and a 360-pixel viewport. The [API tests](../tests/test_api.py) verified filtering, authorization, CLI output and history after a service restart. The AMD64 Compose test verified a file alert after container recreation and recovered the edited file.

No model was called. The fixtures establish rule behavior. False-positive rates on real agent workloads and suitable CPU and memory thresholds for different machines remain unmeasured.

## M6.4 process checks

On 2026-12-25 the Linux suite passed 68 tests on each of Python 3.11, 3.12, 3.13 and 3.14. The [discovery tests](../tests/test_discovery.py) used a renamed copy of a local sleep program. They checked name matching, skipped users, PID reuse, missing processes and command-line privacy. The [API tests](../tests/test_api.py) used an executable override to distinguish an external process from a controlled instance of the same program. They also terminated a test service while its session was paused and verified that the program continued without being launched twice.

The [session tests](../tests/test_sessions.py) covered a parent and child, continued file observation, workspace overlap protection, a failed pause check, an externally stopped process, guard loss, external resume and graceful stop while paused. The TypeScript and Vite build and Chromium checks passed. The AMD64 Docker smoke test paused and resumed a controlled process before its local MCP call. No model service was used. Interpreter-only discovery, detached descendants, simultaneous loss of the service and guard, and native macOS and Windows support remain outside this evidence.

## M6.3 MCP stdio proxy checks

On 2026-12-25 the Linux suite passed all 60 tests on Python 3.11, 3.12, 3.13 and 3.14. The [proxy tests](../tests/test_proxy.py) used the official MCP Python SDK 2.4.1 as client and server. The [offline example](mcp-proxy.md#try-two-calls-offline) discovered tools and called `list_agents` and `get_session_history` through the proxy. A separate local handshake with an `initialize` request for version `2025-11-25` received a response both directly and through the relay.

Synthetic peers exercised out-of-order results, reverse requests, cancellation, a late reply after an observation timeout, malformed output, a large split UTF-8 frame, nonzero server exit and failed launch. The privacy fixture searched the test store for markers from arguments, results, errors and cancellation reasons. Identity checks covered stale start ticks and a different boot ID.

The TypeScript and Vite build and Chromium checks passed. The browser displayed both recorded calls after reload and the navigation fit a narrow screen. The AMD64 Docker test ran a client through the proxy, retrieved the recorded tool metadata and verified history and recovery after container recreation. No paid provider request was made. These checks cover the local [protocol matrix](mcp-proxy.md#protocol-coverage). Third-party agent configurations, remote transports and interoperability with other SDK versions remain unverified.

## M6.2 live output checks

The Linux suite passed 52 tests on each of Python 3.11, 3.12, 3.13 and 3.14. The [session checks](../tests/test_sessions.py) ran a writer producing 4 MiB across stdout and stderr without a browser. They verified bounded retention, the final messages, exit code and final checkpoint. Other cases included split UTF-8, invalid bytes, pipe writers that stay open, process termination and buffer eviction.

The [API checks](../tests/test_api.py) covered authentication, Origin rejection, reconnecting mid-run, default privacy and a service restart. The [Chromium test](../tests/dashboard_smoke.py) exercised both streams, reconnection, plain-text rendering of markup, narrow screens and the existing file recovery flow. The [Linux AMD64 Docker check](../tests/docker_smoke.py) verified that recreating the container cleared the output buffer while preserving session history, read-only MCP queries and undo. The fixtures used no model credentials.

## M6.1 dashboard launch checks

On 2026-12-24 the Linux suite passed all 47 tests on each of Python 3.11, 3.12, 3.13 and 3.14. The TypeScript and Vite build, Chromium workflow and local AMD64 Docker smoke test passed. The Docker check covered the default dashboard, persisted history, read-only MCP queries and undo after container recreation.

The [launcher tests](../tests/test_launchers.py) and [HTTP tests](../tests/test_api.py) use disposable executables and projects. They cover default denial, fixed profiles, explicit paths, task validation, expiry, changed confirmations, replay rejection, directory replacement, executable replacement, file history and recovery. The [Chromium test](../tests/dashboard_smoke.py) uses a temporary PATH with two shell fixtures. It selects a specific agent and the second of two workspaces, reviews the command on a narrow screen, goes back, launches on desktop and opens the new file's undo preview.

The local Codex and Claude Code help screens listed the options used by their profiles. Gemini CLI was absent from the service PATH. None of these checks submitted a live task to a model. The M4 checks below used different invocations and do not establish end-to-end provider compatibility for these dashboard profiles.

## M5 read-only MCP checks

On 2026-12-24 the local Linux suite passed 42 tests on each of Python 3.11, 3.12, 3.13 and 3.14. Six [MCP tests](../tests/test_mcp.py) cover stdio discovery, scoped queries, pagination, preview privacy, invalid inputs, stale workspaces and storage write protection. The official Python client and server used SDK 2.4.1.

The [Inspector check](mcp.md#verify-without-a-model) passed with Inspector CLI 2.20.0 and Node 22.23.4. It discovered exactly four tools, called all four, rejected a non-file event and rejected a missing session. A separate call with the documented client configuration and explicit diff sharing returned the reverse diff for a synthetic file. No model or real agent credentials were involved. The Chromium recovery test and the Linux AMD64 Docker test also passed, including querying session history over stdio after container recreation.

## M4 scope

AgentLens remains a technical preview. These results cover one authenticated CLI check and one offline Gemini CLI replay on synthetic files. They establish compatibility with the specific invocations below. A version tag and distribution review are separate steps.

## Opt-in CLI check

The local check on 2026-12-23 used Ubuntu 24.04.3 LTS on WSL2 x86_64, kernel `6.18.58.1-microsoft-standard-WSL2`, Python 3.13.5, and `codex-cli 0.180.0-alpha.5.1` with an existing ChatGPT login. Claude Code 2.1.319 also reported a local login, but its service rejected the expired session. No Claude compatibility claim is made.

After [installing the service dependencies](sessions.md#run-a-controlled-session), run the check as an ordinary Linux user with the tested CLI on PATH. The check consumes existing subscription quota. It refuses to run in CI, as root or without the explicit flag. It does not purchase access, sign in, or copy credentials.

```sh
.venv/bin/python -m scripts.validate_cli --live
```

The [check](../scripts/validate_cli.py) calls the same supervisor used by the local service. It creates separate temporary workspace and history directories. It invokes the following argument array without a shell, substituting the relative output path for each case.

```sh
codex exec --ephemeral --ignore-user-config --no-read-memories --no-subagents \
  --skip-git-repo-check --sandbox read-only --web-search disabled \
  --output-last-message note.txt \
  'Reply with only the literal word AFTER. Do not use any tools or read any files.'
```

| Case | Local observation |
| --- | --- |
| Graceful stop | After the CLI replaced the Python launch gate, the supervisor requested termination. The process exited with signal 15 (return code −15). Both baseline and final snapshots were available. |
| Login, working directory and normal exit | With inherited authentication, the CLI returned 0 and wrote its final answer to the relative path `note.txt` inside the selected project. The file changed from `BEFORE` followed by a newline to `AFTER`. The timeline included a modification. |
| Recovery | The fixture confirmed only the expected reverse diff. The restored bytes matched the original including the trailing newline. |
| Write failure | The output path was changed to `locked/note.txt` with directory mode 0500 and file mode 0400. The CLI returned 1 and the file remained unchanged. No file event was recorded for it. |

All three sessions retained healthy file observation. A process failure and a failed checkpoint are separate outcomes. The supervisor discarded stdout and stderr for these checks. The read-only test checks the exit code, permissions and resulting bytes. It does not inspect the provider's error text. This exercise covers the CLI's own final-message writer. It leaves autonomous edits, authentication renewal, interactive prompts, long-running tool use and other versions unverified.

## Gemini CLI offline replay

On 2026-12-23 the [offline fixture](../scripts/validate_gemini.py) ran the official [Gemini CLI npm package](https://geminicli.com/docs/get-started/installation/) 0.74.1 with Node.js 22.23.3 in a Linux AMD64 container with networking disabled. The CLI's version-specific `--fake-responses-non-strict` option supplied synthetic model responses. The CLI itself executed its built-in `write_file` tool. Google sign-in, model availability, billing and online tool selection remain unverified.

| Case | Observation |
| --- | --- |
| Graceful stop | AgentLens signaled the Node process after launch. Exit code −15, no file change. |
| File modification | The tool reported success, the process exited with 0 and AgentLens recorded a modification of `note.txt`. The final checkpoint contained `AFTER` and a newline. |
| Undo and later edit | The fixture checked the reverse diff, confirmed the restore and verified the exact original bytes. A subsequent manual edit caused a conflict and survived unchanged. |
| Read-only file and directory | The tool returned `permission_denied`, yet the CLI exited with 0. Both checkpoints contained the original bytes and the timeline showed no modification. |

All three sessions retained healthy observation. A successful process exit does not prove that every tool succeeded. The test captures only synthetic CLI events in a temporary directory outside the watched project, using an exec wrapper that preserves the process ID. Output sharing was disabled for this replay.

To reproduce on Linux, use Docker and a compatible Linux Node.js executable on the same architecture as the image. From the repository root, build the local image and install the pinned CLI in a fresh temporary directory. Only setup requires network access.

```sh
docker build -t agentlens:gemini-check .
fixture=$(mktemp -d)
npm install --prefix "$fixture" --ignore-scripts --no-audit --no-fund @google/gemini-cli@0.74.1
docker run --rm --network none --cap-drop ALL --security-opt no-new-privileges \
  -v "$(command -v node):/usr/local/bin/node:ro" \
  -v "$fixture/node_modules:/opt/fixture/node_modules:ro" \
  -v "$PWD/scripts/validate_gemini.py:/opt/agentlens/scripts/validate_gemini.py:ro" \
  --workdir /opt/agentlens --entrypoint python agentlens:gemini-check \
  -m scripts.validate_gemini
```

The script uses a disposable home, a non-secret placeholder for CLI configuration and automatic edit approval only inside the isolated container. Do not mount login files or a real project. Remove the temporary npm directory after the run. The Gemini package is kept outside the production image and default CI.

## Offline acceptance checks

The local matrix passed 36 tests on each of Python 3.11, 3.12, 3.13 and 3.14. Chromium completed the dashboard workflow. The AMD64 and emulated ARM64 Linux images both passed the Compose checks, including history after recreation. Native ARM64 CI and publication are separate from these local results.

| Scenario | Evidence |
| --- | --- |
| Modification, deletion, creation and later edits | [Checkpoint tests](../tests/test_checkpoints.py) compare restored bytes, modes, absent states and backups. Conflicts preserve manual edits and support export. |
| Changed preview, links, altered workspace or corrupt content | The checkpoint tests exercise expiry, replacement of a parent with a link, hard links, changed directory identity and content integrity checks. |
| Multiple selected files | A failure on the second of three paths leaves the first verified, the second interrupted and the third unattempted. A preflight conflict on the second file leaves both files untouched. |
| Overlap, agent death, storage pressure and rapid writes | [Supervisor tests](../tests/test_sessions.py) check nested path refusal, a crashing child, unreadable files, capacity limits, injected disk-full and unstable-file errors, and final contents for 100 rapid writes. |
| Process identity | The supervisor tests simulate a wall-clock change and a reused PID. A valid session remains controllable across a time adjustment. Mismatched identities block signaling. |
| Service restart and confirmation | [API tests](../tests/test_api.py) check restart reconciliation, session history, credential rotation and single-use recovery plans. |
| Dashboard | The [browser test](../tests/dashboard_smoke.py) runs the fixed local demo, reconnects the event feed, reloads, rejects a stale preview, downloads the original and restores a deletion. Its page rejects non-local HTTP requests. |
| Container | The [container test](../tests/docker_smoke.py) checks bundled notices, private workspace and history volumes, container recreation and confirmed recovery. |

The default tests and mock agents require no model provider. The CLI demo completed verified recovery in a container with networking disabled. CI repeats this check with `docker run --network none`. It downloads dependencies and browser binaries during setup and never runs the live check.

### Local timing sample

On the machine above with an Intel Core i7-1165G7 and an ext4 temporary directory, a single run took 0.755 seconds as reported by unittest. The test renames a file, deletes another, writes 100 tiny files containing their decimal indices, exits with code 17, verifies the final versions and restores one file. This includes process supervision, verification and teardown. It is a reproducibility sample, with no inference about overhead on larger projects.

```sh
.venv/bin/python -m unittest discover -s tests -k rapid_writes_crash_and_undo
```

## Artifact checks

The image retains the project MIT notice in `/opt/agentlens/LICENSE`. The dashboard build copies the project license and the license files from installed frontend packages into `/assets/licenses.txt`. The Help dialog links to that file. [The build script](../web/notices.mjs) records the npm archive URLs and integrity entries from the lockfile. The checked packages were React and React DOM 19.3.1, Scheduler 0.28.0 and Vite 7.3.8 (MIT), Lucide React 0.577.0 (ISC with Feather's MIT notice), and Inter 5.3.2 (OFL-1.1).

The Linux AMD64 build installed Python wheels from `files.pythonhosted.org`. The image contains pip's installation report at `/opt/agentlens/dependencies.json` with source URLs, archive hashes and resolved versions. The installed distributions keep their original license and notice files. The smoke test checks version correspondence, archive hashes and the presence of license files.

| License recorded in the checked packages | Python distributions |
| --- | --- |
| MIT | fastapi, annotated-doc, annotated-types, anyio, attrs, h11, jsonschema, jsonschema-specifications, mcp, mcp-types, pydantic, pydantic_core, PyJWT, referencing, rpds-py, truststore, typing-inspection |
| MIT-0 | cffi |
| BSD-3-Clause | click, httpcore2, httpx2, idna, psutil, pycparser, sse-starlette, starlette, uvicorn, websockets |
| Apache-2.0 | opentelemetry-api, python-multipart, watchdog |
| Apache-2.0 OR BSD-3-Clause | cryptography |
| PSF-2.0 | typing_extensions |

Before publishing, review the reports and accompanying notices from both final images, including the base distribution and any changes to transitive packages. Preserve upstream attribution and license files. No third-party agent binary, login or copied reference project is included in the image.
