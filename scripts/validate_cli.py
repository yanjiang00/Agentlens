"""Opt-in non-interactive CLI integration check. Never run as part of CI."""

import argparse
import os
import platform
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import psutil

from agentlens.activity import event_rows, session_rows
from agentlens.recovery import undo
from agentlens.storage import open_store
from agentlens.supervisor import Supervisor

OPTIONS = [
    "exec", "--ephemeral", "--ignore-user-config", "--no-read-memories", "--no-subagents",
    "--skip-git-repo-check", "--sandbox", "read-only", "--web-search", "disabled",
    "--output-last-message",
]
PROMPT = "Reply with only the literal word AFTER. Do not use any tools or read any files."


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(service, project, binary, output, *, stop=False):
    number = service.start(project, [binary, *OPTIONS, output, PROMPT])
    deadline = time.monotonic() + 120
    requested = False
    while True:
        row, = session_rows(service.data, number)
        if row["ended"]:
            break
        if not requested and (stop or time.monotonic() >= deadline):
            # Do not stop the Python launch gate before exec.
            try:
                running = os.path.samefile(psutil.Process(row["pid"]).exe(), binary)
            except psutil.NoSuchProcess:
                running = False
            if running or time.monotonic() >= deadline:
                service.stop(number)
                requested = True
                deadline = time.monotonic() + 15
        elif requested and time.monotonic() >= deadline:
            raise RuntimeError("Termination timed out. Check the process before retrying.")
        time.sleep(0.05)
    events = event_rows(service.data, number, 0, 500)
    print(f"Session {number}: {row['state']}, exit={row['exit_code']}, "
          f"protection={row['protection']}, baseline={row['baseline']}, final={row['final']}",
          flush=True)
    require(row["baseline"] and row["final"] and row["protection"] == "healthy",
            "Incomplete session protection")
    require(requested == stop, "Unexpected timeout or early exit")
    if stop:
        require(any(e["kind"] == "stop_requested" for e in events), "Missing stop event")

    return row, events


def validate(base, binary):
    project = base / "project"
    project.mkdir()
    version = subprocess.check_output([binary, "--version"], cwd=project, text=True, timeout=15)
    status = subprocess.run([binary, "login", "status"], cwd=project, timeout=15,
                            text=True, capture_output=True)
    require(status.returncode == 0 and "Logged in using ChatGPT" in status.stdout + status.stderr,
            "This check needs an existing ChatGPT login")
    print(platform.freedesktop_os_release()["PRETTY_NAME"], platform.release(), platform.machine(),
          platform.python_version(), version.strip(), flush=True)
    note = project / "note.txt"
    note.write_bytes(b"BEFORE\n")
    with Supervisor(base / "history") as service:
        stopped, _ = run(service, project, binary, "note.txt", stop=True)
        require(stopped["exit_code"] != 0, "Did not observe early termination")
        row, events = run(service, project, binary, "note.txt")
        require(row["exit_code"] == 0 and note.read_bytes() in (b"AFTER", b"AFTER\n"),
                "Expected edit not observed")
        require(any(e["path"] == "note.txt" and e["kind"] == "modified" for e in events),
                "Missing file event")
        with open_store(project, service.data, wait=True) as (root, store):
            # Confirm only this exact, synthetic fixture.
            def confirm(preview):
                # The CLI can omit the trailing newline on its final message.
                return {"-AFTER", "+BEFORE"} <= set(preview.splitlines())

            confirmed = undo(root, store, row["baseline"], row["final"], "note.txt", confirm)
            require(confirmed and note.read_bytes() == b"BEFORE\n", "Recovery failed")
        print("Observed edit and verified recovery", flush=True)

        locked = project / "locked"
        locked.mkdir()
        target = locked / "note.txt"
        target.write_bytes(b"ORIGINAL\n")
        target.chmod(0o400)
        locked.chmod(0o500)
        try:
            require(not os.access(target, os.W_OK) and not os.access(locked, os.W_OK),
                    "Run as a non-root user on a filesystem enforcing Linux modes")
            failed, events = run(service, project, binary, "locked/note.txt")
            require(failed["exit_code"] != 0, "CLI did not signal a write failure")
            require(target.read_bytes() == b"ORIGINAL\n", "Read-only file changed")
            require(not any(e["path"] == "locked/note.txt" for e in events),
                    "Unexpected change to the read-only file")
            print(f"Read-only file unchanged, CLI exit={failed['exit_code']}")
        finally:
            locked.chmod(0o700)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true", help="use existing ChatGPT subscription quota")
    args = parser.parse_args()
    if not args.live or os.getenv("CI") or os.geteuid() == 0:
        parser.error("Use --live locally as a non-root user, outside CI")
    if any(os.getenv(key) for key in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL")):
        parser.error("Use a subscription login without provider overrides")
    binary = shutil.which("codex")
    if not binary:
        parser.error("Codex CLI not found")
    with tempfile.TemporaryDirectory(prefix="agentlens-live-") as tmp:
        validate(Path(tmp), binary)


if __name__ == "__main__":
    main()
