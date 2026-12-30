"""Install a local wheel with pipx and exercise it outside the checkout."""

import argparse
import json
import os
import re
import select
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener
from zipfile import ZipFile


COMMAND = "agentlens-rewind"


def install(wheel, base):
    with ZipFile(wheel) as archive:
        license_file, = [name for name in archive.namelist() if name.endswith(".dist-info/licenses/LICENSE")]
        assert b"MIT License" in archive.read(license_file)
        assert not any(name.startswith(("web/", "scripts/", "tests/")) for name in archive.namelist())

    # Keep pipx's interpreters, app links and shared environment out of the user's installation.
    env = dict(os.environ, HOME=str(base), PIPX_HOME=str(base / "pipx"),
               PATH=str(base / "bin") + os.pathsep + os.environ["PATH"],
               PIPX_BIN_DIR=str(base / "bin"), PIPX_MAN_DIR=str(base / "man"))
    env.pop("PYTHONPATH", None)
    subprocess.run([sys.executable, "-m", "pipx", "install", "--python", sys.executable,
                    "--pip-args=--only-binary=:all:", str(wheel)],
                   cwd=base, env=env, check=True, timeout=180)


def dashboard(env, base):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    command = [COMMAND, "--port", str(port)]
    host = f"http://127.0.0.1:{port}"
    client = build_opener(ProxyHandler({}))
    headers = {"Content-Type": "application/json", "Origin": host}

    def get(path):
        with client.open(host + path, timeout=10) as response:
            return response.read()

    def api(path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with client.open(Request(host + "/api/" + path, data, headers), timeout=10) as response:
            return json.load(response)

    server = subprocess.Popen([*command, "start", "--no-browser"], cwd=base, env=env,
                              stdout=subprocess.PIPE, text=True)
    try:
        for _ in range(150):
            if server.poll() is not None:
                raise RuntimeError("Installed service exited during startup")
            if (base / ".local/share/agentlens/service.token").is_file():
                try:
                    html = get("/").decode()
                    break
                except OSError:
                    pass
            time.sleep(.1)
        else:
            raise TimeoutError("Installed dashboard did not start")

        script, = re.findall(r'src="(/assets/[^"]+\.js)"', html)
        style, = re.findall(r'href="(/assets/[^"]+\.css)"', html)
        assert get(script)
        font, = re.findall(r'url\((/assets/[^)]+\.woff2)\)', get(style).decode())
        assert get(font).startswith(b"wOF2")
        assert b"react " in get("/assets/licenses.txt")

        if not select.select([server.stdout], [], [], 10)[0]:
            raise TimeoutError("Installed start command did not print a dashboard link")
        link = server.stdout.readline().strip()
        assert link.startswith(host + "/#")
        second = subprocess.check_output([*command, "start", "--no-browser"], cwd=base, env=env,
                                         text=True, timeout=15).strip()
        assert second.startswith(host + "/#") and second != link
        token = api("dashboard/connect", {"ticket": link.strip().split("#")[1]})["token"]
        headers["Authorization"] = "Bearer " + token
        supported = sys.platform == "linux"
        assert api("agents")["capabilities"] == {"pause": supported, "discovery": supported}
        number = api("demo", {})["id"]
        for _ in range(200):
            if api(f"sessions/{number}")["ended"]:
                break
            time.sleep(.1)
        else:
            raise TimeoutError("Installed demo did not finish")
        changes = api(f"events?session_id={number}&files=true")
        assert len(changes) == 4
        event, = [row for row in changes if row["path"] == "draft.txt"]
        assert "Add a discount" in api(f"events/{event['id']}/diff")["diff"]
        plan = api("recovery-plans", {"event_id": event["id"]})
        target = Path(plan["root"]) / "draft.txt"
        assert target.is_relative_to(base) and not target.exists()
        assert api(f"recovery-plans/{plan['id']}/execute", {"confirm": True})["restored"]
        assert target.read_text() == "Add a discount to the checkout total.\n"
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=10)
        server.stdout.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    wheel = parser.parse_args().wheel.resolve(strict=True)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        install(wheel, base)
        # No checkout, developer environment, Node or Docker on the runtime PATH.
        env = {"HOME": str(base), "TMPDIR": str(base), "PATH": str(base / "bin")}

        def run(*args, answer=None, success=True):
            result = subprocess.run([COMMAND, *args], input=answer, cwd=base, env=env,
                                    capture_output=True, text=True, timeout=15)
            assert (result.returncode == 0) == success, result.stderr
            return result.stdout if success else result.stderr

        assert run("--version").strip() == f"{COMMAND} {wheel.name.split('-')[1]}"
        assert f"usage: {COMMAND}" in run("--help")
        error = run("sessions", success=False)
        assert f"{COMMAND} serve" in error and "Traceback" not in error
        assert "Cancelled" in run("demo", answer="\n")
        assert "Verified recovery of main.py" in run("demo", answer="yes\n")
        dashboard(env, base)
    print("Installed CLI, dashboard assets, session diff and confirmed undo passed")


if __name__ == "__main__":
    main()
