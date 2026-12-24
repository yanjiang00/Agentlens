"""Exercise Gemini CLI's real file tool with fixed model responses in an offline container."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import psutil

from agentlens.activity import event_rows, session_rows
from agentlens.recovery import undo
from agentlens.storage import open_store
from agentlens.supervisor import Supervisor
from agentlens.workspace import Refused

CLI = "/opt/fixture/node_modules/.bin/gemini"
VERSION = "0.74.1"
# Test-only capture of synthetic events outside the watched directory. exec
# preserves the supervised PID. The service itself still discards command I/O.
CAPTURE = """
import os, sys
with open(sys.argv[1], 'xb') as stream:
    os.dup2(stream.fileno(), 1)
os.execv(sys.argv[2], sys.argv[2:])
"""


def check(condition, message):
    if not condition:
        raise RuntimeError(message)


def write_fixture(path):
    parts = [
        {"functionCall": {"name": "write_file",
                          "args": {"file_path": "note.txt", "content": "AFTER\n"}}},
        {"text": "End of fixture."},
    ]
    with path.open("x", encoding="utf-8") as stream:
        for part in parts:
            candidate = {"content": {"role": "model", "parts": [part]},
                         "finishReason": "STOP", "index": 0}
            reply = {"method": "generateContentStream", "response": [{"candidates": [candidate]}]}
            print(json.dumps(reply), file=stream)


def run(service, base, case):
    project = base / case
    project.mkdir()
    note = project / "note.txt"
    note.write_bytes(b"BEFORE\n")
    log = base / (case + ".jsonl")
    args = [CLI, "--model", "gemini-2.5-flash", "--fake-responses-non-strict",
            str(base / "fixture.jsonl"), "--approval-mode", "auto_edit", "--output-format",
            "stream-json", "-p", "Write AFTER to note.txt."]
    if case == "denied":
        note.chmod(0o400)
        project.chmod(0o500)
    try:
        # Use the direct CLI for the termination test, and capture the tool
        # result for the two write tests independently of the exit status.
        command = args if case == "stop" else [sys.executable, "-I", "-S", "-c", CAPTURE, log, *args]
        number = service.start(project, command, name="gemini")
        deadline = time.monotonic() + 90
        stopped = False
        while True:
            row, = session_rows(service.data, number)
            if row["ended"]:
                break
            if case == "stop" and not stopped:
                proc = psutil.Process(row["pid"])
                if os.path.samefile(proc.exe(), shutil.which("node")):
                    service.stop(number)
                    stopped = True
            if time.monotonic() >= deadline:
                if not stopped:
                    service.stop(number)
                raise RuntimeError("Timed out waiting for Gemini CLI")
            time.sleep(.05)
    finally:
        if case == "denied":
            project.chmod(0o700)

    events = event_rows(service.data, number, 0, 500)
    check(row["protection"] == "healthy" and row["baseline"] and row["final"],
          "Incomplete session protection")
    changes = [e["kind"] for e in events if e["path"] == "note.txt"]
    print(f"{case}: exit={row['exit_code']}, protection={row['protection']}, changes={changes}",
          flush=True)
    with open_store(project, service.data, wait=True) as (root, store):
        before, after = row["baseline"], row["final"]
        expected = b"AFTER\n" if case == "edit" else b"BEFORE\n"
        check(note.read_bytes() == expected, "Unexpected workspace contents")
        for checkpoint, content in ((before, b"BEFORE\n"), (after, expected)):
            version = store.checkpoint(checkpoint).version("note.txt")
            check(store.load(version) == content, "Checkpoint does not match expected bytes")

        if case == "stop":
            check(stopped and row["exit_code"] != 0 and not changes and
                  any(e["kind"] == "stop_requested" for e in events), "Stop was not observed")
            return

        messages = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
        tool, = [e for e in messages if e["type"] == "tool_use" and e["tool_name"] == "write_file"]
        result, = [e for e in messages if e["type"] == "tool_result" and e["tool_id"] == tool["tool_id"]]
        check(row["exit_code"] == 0, "CLI did not complete the replay")
        if case == "denied":
            check(not changes and result["status"] == "error" and
                  result["error"]["type"] == "permission_denied", "Missing write denial")
            print("Tool reported permission_denied. The file stayed unchanged.")
            return

        check(result["status"] == "success" and "modified" in changes, "Missing successful edit")
        confirmed = undo(root, store, before, after, "note.txt",
                         lambda preview: {"-AFTER", "+BEFORE"} <= set(preview.splitlines()))
        check(confirmed and note.read_bytes() == b"BEFORE\n", "Recovery failed")
        print("Verified recovery of the original bytes.")
        note.write_bytes(b"MANUAL\n")
        try:
            undo(root, store, before, after, "note.txt", lambda _: False)
        except Refused as exc:
            check("Conflict" in str(exc) and note.read_bytes() == b"MANUAL\n", "Unexpected refusal")
        else:
            raise RuntimeError("Manual edit was not detected")
        print("Verified conflict refusal.")


def main():
    check(Path("/.dockerenv").is_file() and os.geteuid() != 0 and
          {name for _, name in socket.if_nameindex()} == {"lo"},
          "Use a non-root disposable Docker container with --network none")
    with tempfile.TemporaryDirectory(prefix="agentlens-gemini-") as tmp:
        base = Path(tmp)
        home = base / "home"
        home.mkdir()
        os.environ.clear()
        os.environ.update({
            "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "NO_COLOR": "1",
            "GEMINI_CLI_TRUST_WORKSPACE": "true",
            # Select the API-key configuration for replay. This value is not a credential.
            "GEMINI_API_KEY": "offline-test-placeholder",
        })
        version = subprocess.check_output([CLI, "--version"], text=True, cwd=base, timeout=30)
        check(version.strip() == VERSION, "The replay fixture is version-specific")
        print("Offline Gemini CLI", VERSION, flush=True)
        write_fixture(base / "fixture.jsonl")
        with Supervisor(base / "history") as service:
            for case in ("stop", "edit", "denied"):
                run(service, base, case)


if __name__ == "__main__":
    main()
