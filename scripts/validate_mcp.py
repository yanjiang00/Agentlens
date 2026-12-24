"""Smoke-test the local stdio server with the official Inspector CLI 2.20.0."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from agentlens.activity import session_rows
from agentlens.supervisor import Supervisor


def validate(base):
    inspector = shutil.which("mcp-inspector")
    if inspector is None:
        raise SystemExit("Install the Inspector CLI as described in docs/mcp.md")
    project = base / "project"
    data = base / "history"
    project.mkdir()
    note = project / "note.txt"
    note.write_text("before\n")
    with Supervisor(data) as service:
        number = service.start(project, [sys.executable, "-I", "-S", "-c",
                                         "open('note.txt','w').write('after\\n')"])
        deadline = time.monotonic() + 15
        while not session_rows(data, number)[0]["ended"]:
            if time.monotonic() > deadline:
                raise TimeoutError("Mock session did not finish")
            time.sleep(.05)

    config = base / "mcp.json"
    config.write_text(json.dumps({"mcpServers": {"agentlens": {
        "command": sys.executable,
        "args": ["-m", "agentlens", "--workspace", str(project), "--data-dir", str(data), "mcp"],
    }}}))
    command = [inspector, "--cli", "--config", str(config), "--server", "agentlens",
               "--format", "json", "--method"]
    env = {"HOME": str(base), "PATH": os.environ["PATH"], "MCP_INSPECTOR_SECRET_STORE": "memory"}

    def invoke(tool=None, *, reject=False, **args):
        argv = command + (["tools/call", "--tool-name", tool] if tool else ["tools/list"])
        if args:
            argv += ["--tool-arg", *(f"{key}={value}" for key, value in args.items())]
        process = subprocess.run(argv, capture_output=True, text=True, timeout=45, env=env)
        payloads = [json.loads(line) for line in process.stdout.splitlines() if line.strip()]
        results = [payload["result"] for payload in payloads if "result" in payload]
        if len(results) != 1 or process.returncode != (5 if reject else 0):
            raise RuntimeError(f"Inspector failed for {tool or 'tools/list'}: {process.stderr[-500:]}")
        result = results[0]
        if bool(result.get("isError")) != reject:
            raise RuntimeError(f"Unexpected result for {tool}")
        if reject:
            return
        return result["structuredContent"] if tool else result["tools"]

    tools = invoke()
    expected = {"list_agents", "get_session_history", "get_file_changes", "preview_rollback"}
    if {t["name"] for t in tools} != expected or not all(t["annotations"]["readOnlyHint"] for t in tools):
        raise RuntimeError("Unexpected tool list")
    agent, = invoke("list_agents")["items"]
    events = invoke("get_session_history", session_id=agent["id"])["items"]
    change, = invoke("get_file_changes", session_id=number)["items"]
    if change["path"] != "note.txt" or change not in events:
        raise RuntimeError("History and file changes disagree")
    preview = invoke("preview_rollback", session_id=number, event_id=change["id"])
    if preview["action"] != "overwrite" or "reverse_diff" in preview:
        raise RuntimeError("Unexpected preview")
    invoke("preview_rollback", session_id=number, event_id=events[0]["id"], reject=True)
    invoke("get_session_history", session_id=number + 1, reject=True)
    if note.read_bytes() != b"after\n":
        raise RuntimeError("Preview changed the workspace")
    print("Inspector passed discovery, all four tools, invalid event and unavailable session checks.")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="agentlens-inspector-") as tmp:
        validate(Path(tmp))
