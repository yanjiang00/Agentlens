"""Exercise the built image with fresh volumes and no host workspace."""

import json
import subprocess
import time
import uuid


def main():
    project = "agentlens-test-" + uuid.uuid4().hex
    compose = ["docker", "compose", "-p", project, "-f", "compose.yaml"]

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
