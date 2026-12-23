"""Exercise the built image with fresh volumes and no host workspace."""

import argparse
import json
import subprocess
import time
import urllib.request
import uuid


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
        session = json.loads(cli("run", "--", "python", "-I", "-c",
                                 "open('note.txt','w').write('edited')"))
        deadline = time.monotonic() + 30
        while not session["ended"] and time.monotonic() < deadline:
            time.sleep(0.3)
            session, = json.loads(cli("sessions"))
        assert session["exit_code"] == 0 and session["protection"] == "healthy", session
        events = json.loads(cli("events", str(session["id"])))
        assert any(e["kind"] == "modified" and e["path"] == "note.txt" for e in events)
        pair = str(session["baseline"]), str(session["final"]), "note.txt"
        assert "+edited" in cli("diff", *pair)
        start()
        assert json.loads(cli("sessions")) == [session]
        assert "Verified recovery" in cli("undo", *pair, answer="yes\n")
        assert execute("cat", "note.txt") == "original"
        print("Container session, persisted checkpoints and undo passed")
    except Exception:
        subprocess.run([*compose, "logs", "--tail", "50"], check=False)
        raise
    finally:
        run("down", "--volumes")


if __name__ == "__main__":
    main()
