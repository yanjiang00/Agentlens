"""Start the local dashboard without the frontend build or a real browser."""

import json
import os
import select
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


class StartTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.data = self.base / "history"
        # CI runs the Python suite before building the real dashboard.
        package = self.base / "agentlens"
        shutil.copytree(Path(__file__).resolve().parents[1] / "agentlens", package,
                        ignore=shutil.ignore_patterns("static", "__pycache__"))
        self.static = package / "static"
        (self.static / "assets").mkdir(parents=True)
        (self.static / "index.html").write_text("test dashboard")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.host = f"http://127.0.0.1:{self.port}"
        self.cli = [sys.executable, "-m", "agentlens", "--data-dir", str(self.data), "--port", str(self.port)]
        self.env = {"HOME": str(self.base), "PATH": str(self.base)}
        self.client = build_opener(ProxyHandler({}))

    def command(self, *args, success=True):
        result = subprocess.run([*self.cli, *args], cwd=self.base, env=self.env, timeout=15,
                                capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stderr)
        self.assertNotIn("Traceback", result.stderr)
        if not success:
            self.assertEqual(result.stdout, "")
        return result.stdout.strip() if success else result.stderr

    def start(self, *args):
        process = subprocess.Popen([*self.cli, "start", *args], cwd=self.base, env=self.env,
                                   stdout=subprocess.PIPE, text=True)
        self.addCleanup(process.stdout.close)
        self.addCleanup(self.stop, process)
        return process

    @staticmethod
    def stop(process):
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            process.wait(timeout=10)

    def open_link(self, link):
        self.assertTrue(link.startswith(self.host + "/#"))
        ticket = link.split("#")[1]
        self.assertRegex(ticket, r"^[0-9a-f]{64}$")
        self.assertNotEqual(ticket, (self.data / "service.token").read_text())
        request = Request(self.host + "/api/dashboard/connect", json.dumps({"ticket": ticket}).encode(),
                          {"Content-Type": "application/json"})
        with self.client.open(request, timeout=5) as response:
            token = json.load(response)["token"]
        with self.assertRaises(HTTPError) as error:
            self.client.open(request, timeout=5)
        self.assertEqual(error.exception.code, 409)
        return token

    def test_headless_start_reuse_and_shutdown(self):
        self.data.mkdir(mode=0o700)
        (self.data / "service.port").write_text("1")
        (self.data / "service.token").write_text("stale")
        project = self.base / "project"
        project.mkdir()
        server = self.start("--allow-workspace", str(project))
        self.assertTrue(select.select([server.stdout], [], [], 15)[0])
        first = server.stdout.readline().strip()
        token = self.open_link(first)
        self.assertEqual((self.data / "service.port").read_text(), str(self.port))
        request = Request(self.host + "/api/agents", headers={"Authorization": "Bearer " + token})
        with self.client.open(request, timeout=5) as response:
            self.assertEqual(json.load(response)["workspaces"], [str(project)])
        second = self.command("start", "--no-browser")
        self.assertNotEqual(first, second)
        self.assertEqual(self.open_link(second), token)
        self.assertIn("Restart", self.command("start", "--allow-workspace", str(project), success=False))
        self.assertIn("already running", self.command("serve", success=False))
        self.assertEqual(self.open_link(self.command("dashboard")), token)
        self.stop(server)
        self.assertEqual(server.returncode, 0)
        self.assertFalse((self.data / "service.port").exists())
        self.assertFalse((self.data / "service.token").exists())

    def test_browser_launch_and_opt_out(self):
        browser = self.base / "browser"
        browser.write_text('#!/bin/sh\nprintf "%s" "$1" > "$HOME/opened"\n')
        browser.chmod(0o700)
        self.env["BROWSER"] = str(browser) + " %s"
        server = self.start()
        opened = self.base / "opened"
        for _ in range(150):
            if opened.exists() and opened.stat().st_size:
                break
            self.assertIsNone(server.poll())
            time.sleep(.1)
        token = self.open_link(opened.read_text())
        opened.unlink()
        self.assertEqual(self.open_link(self.command("start", "--no-browser")), token)
        self.assertFalse(opened.exists())
        browser.write_text("#!/bin/sh\nexit 1\n")
        self.assertEqual(self.open_link(self.command("start")), token)
        self.stop(server)
        self.assertEqual(server.stdout.read(), "")

    def test_missing_assets_and_invalid_port(self):
        self.assertIn("Port", self.command("--port", "65536", "start", success=False))
        (self.static / "index.html").unlink()
        self.assertIn("npm --prefix web run build", self.command("start", success=False))
        self.assertFalse(self.data.exists())

    def test_wrong_port_and_busy_listener_never_receive_credentials(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            wrong = ["--port", str(listener.getsockname()[1])]
            self.assertIn("--port", self.command(*wrong, "start", success=False))
            self.assertFalse((self.data / "service.token").exists())
            self.assertFalse((self.data / "service.port").exists())
            server = self.start("--no-browser")
            self.assertTrue(select.select([server.stdout], [], [], 15)[0])
            self.open_link(server.stdout.readline().strip())
            for command in ("start", "dashboard", "sessions"):
                self.assertIn("another port", self.command(*wrong, command, success=False))
            self.assertFalse(select.select([listener], [], [], 0)[0])
