"""Exercise the built image with fresh volumes and no host workspace."""

import argparse
import json
import subprocess
import time
import urllib.request
import uuid
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dashboard", action="store_true", help="also test host loopback port 8765")
    args = parser.parse_args()
    project = "agentlens-test-" + uuid.uuid4().hex
    compose = ["docker", "compose", "-p", project, "-f", "compose.yaml"]
    if args.dashboard:
        compose.extend(["-f", "compose.dashboard.yaml"])

    def run(*args, answer=None):
        return subprocess.check_output(
            [*compose, *args], input=answer, text=True, timeout=100
        )

    def execute(*args, answer=None):
        return run("exec", "-T", "agentlens", *args, answer=answer)

    def cli(*args, answer=None):
        return execute("agentlens", *args, answer=answer)

    def start():
        run("up", "--detach", "--wait", "--wait-timeout", "60", "--no-build",
            "--pull", "never", "--force-recreate")

    try:
        start()
        assert execute("id", "-u").strip() != "0"
        assert execute("cat", "/opt/agentlens/LICENSE") == Path("LICENSE").read_text()
        notices = execute("cat", "/opt/agentlens/agentlens/static/assets/licenses.txt")
        for package in ("react ", "react-dom ", "scheduler ", "lucide-react ",
                        "@fontsource-variable/inter ", "vite "):
            assert "\n" + package in notices, package
        execute("python", "-I", "-c", """
import json
from importlib.metadata import distribution
from pathlib import Path
packages = json.loads(Path('/opt/agentlens/dependencies.json').read_text())['install']
assert packages
for item in packages:
    dist = distribution(item['metadata']['name'])
    assert dist.version == item['metadata']['version']
    assert item['download_info']['archive_info']['hashes']['sha256']
    assert any(p.name.upper().startswith(('LICENSE', 'COPYING')) and p.locate().is_file()
               for p in dist.files), dist.name
""")
        if args.dashboard:
            with urllib.request.urlopen("http://127.0.0.1:8765/", timeout=5) as response:
                assert b"AgentLens" in response.read()
        assert cli("dashboard").startswith("http://127.0.0.1:8765/#")
        execute("python", "-I", "-c",
                "import urllib.request as u, re; base = 'http://127.0.0.1:8765'; "
                "html = u.urlopen(base).read().decode(); "
                "assets = re.findall(r'/assets/[^\\\"]+', html); assert assets; "
                "assert all(u.urlopen(base + path).status == 200 for path in assets)")
        execute("python", "-I", "-c", "open('note.txt','w').write('original')")
        rules = json.loads(cli("alert-rules", "--rule", "file_burst", "--threshold", "25"))
        session = json.loads(cli("run", "--show-output", "--", "python", "-I", "-c", """
import asyncio
import time
from pathlib import Path
from mcp import Client, StdioServerParameters

async def check_proxy():
    params = StdioServerParameters(command="agentlens", args=["proxy", "--", "agentlens", "mcp"])
    async with Client(params, read_timeout_seconds=15) as client:
        result = await client.call_tool("list_agents", {})
        assert not result.is_error

time.sleep(2)
asyncio.run(check_proxy())
open('note.txt','w').write('edited')
for index in range(50):
    Path(f'sample-{index}.txt').touch()
print('edit done')
"""))
        assert json.loads(cli("pause", str(session["id"])))["state"] == "paused"
        assert json.loads(cli("resume", str(session["id"])))["state"] == "running"
        deadline = time.monotonic() + 30
        while not session["ended"] and time.monotonic() < deadline:
            time.sleep(0.3)
            session, = json.loads(cli("sessions"))
        assert session["exit_code"] == 0 and session["protection"] == "healthy", session
        assert session["alert_count"] == 1, session
        alert, = json.loads(cli("events", str(session["id"]), "--alerts"))
        assert alert["alert"]["rule"] == "file_burst", alert
        assert "25 distinct paths" in alert["alert"]["message"]
        events = json.loads(cli("events", str(session["id"])))
        call, = [e["tool_call"] for e in events if e["kind"] == "mcp_call"]
        assert call["tool"] == "list_agents" and call["status"] == "success", call
        assert any(e["kind"] == "modified" and e["path"] == "note.txt" for e in events)
        pair = str(session["baseline"]), str(session["final"]), "note.txt"
        assert "+edited" in cli("diff", *pair)
        read_output = """
import sys
from pathlib import Path
from websockets.sync.client import connect
token = (Path.home() / ".local/share/agentlens/service.token").read_text()
url = "ws://127.0.0.1:8765/api/sessions/" + sys.argv[1] + "/output"
with connect(url, additional_headers={"Authorization": "Bearer " + token}, proxy=None) as feed:
    print(feed.recv(timeout=5))
"""
        output = json.loads(execute("python", "-I", "-c", read_output, str(session["id"])))
        assert output["closed"] and output["chunks"] == [["stdout", "edit done\n"]]
        start()
        assert json.loads(cli("sessions")) == [session]
        assert json.loads(cli("alert-rules")) == rules
        assert json.loads(cli("alert-rules", "--session", str(session["id"])))["session"]["settings"] == rules["settings"]
        assert json.loads(cli("events", str(session["id"]), "--alerts")) == [alert]
        assert not json.loads(execute("python", "-I", "-c", read_output, str(session["id"])))["available"]
        execute("python", "-I", "-c", """
import asyncio
from mcp import Client, StdioServerParameters

async def check():
    params = StdioServerParameters(command="agentlens", args=["mcp"])
    async with Client(params) as client:
        agents = await client.call_tool("list_agents", {})
        session, = agents.structured_content["items"]
        changes = await client.call_tool("get_file_changes", {"session_id": session["id"]})
        assert any(row["path"] == "note.txt" for row in changes.structured_content["items"])

asyncio.run(check())
""")
        restored = cli("undo", *pair, "sample-0.txt", answer="yes\n")
        assert restored.count("Verified recovery") == 2, restored
        execute("python", "-I", "-c",
                "from pathlib import Path; assert not Path('sample-0.txt').exists() and Path('sample-1.txt').exists()")
        before = json.loads(cli("storage"))["used_bytes"]
        execute("python", "-I", "-c", """
import hashlib
from pathlib import Path
data = b"unreferenced data"
path = Path.home() / ".local/share/agentlens/blobs" / hashlib.sha256(data).hexdigest()
path.write_bytes(data)
""")
        assert "Preview only" in cli("cleanup")
        assert json.loads(cli("storage"))["used_bytes"] > before
        assert "Cleanup complete" in cli("cleanup", "--apply", answer="yes\n")
        assert json.loads(cli("storage"))["used_bytes"] == before
        assert "+edited" in cli("diff", *pair)
        assert execute("cat", "note.txt") == "original"
        print("Container session, persisted checkpoints and undo passed")
    except Exception:
        subprocess.run([*compose, "logs", "--tail", "50"], check=False)
        raise
    finally:
        run("down", "--volumes")


if __name__ == "__main__":
    main()
