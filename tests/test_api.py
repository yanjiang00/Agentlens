"""Exercise the CLI and the actual HTTP and WebSocket listeners on loopback."""

import http.client
import json
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from agentlens.storage import open_store


class ServiceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.root = Path(tmp.name) / "workspace"
        self.root.mkdir()
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.cli = [sys.executable, "-m", "agentlens", "--port", str(self.port),
                    "--data-dir", self.data, "--workspace", self.root]
        self.start_service()

    def start_service(self):
        self.server = subprocess.Popen([*self.cli, "serve"])
        self.addCleanup(self.shutdown, self.server)
        for _ in range(150):
            if self.server.poll() is not None:
                self.fail("Service exited during startup")
            try:
                token = (self.data / "service.token").read_text()
                self.headers = {"Authorization": f"Bearer {token}"}
                if self.status(self.headers) == 200:
                    return
            except (FileNotFoundError, ConnectionRefusedError):
                pass
            time.sleep(0.05)
        self.fail("Service startup timeout")

    @staticmethod
    def shutdown(server):
        if server.poll() is None:
            server.terminate()
            server.wait(timeout=8)

    def cli_json(self, *args):
        return json.loads(subprocess.check_output([*self.cli, *args], timeout=10))

    def status(self, headers):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            connection.request("GET", "/api/sessions", headers=headers)
            return connection.getresponse().status
        finally:
            connection.close()

    def test_http_and_websocket_access_and_replay(self):
        self.assertEqual(self.status({}), 403)
        self.assertEqual(self.status({**self.headers, "Host": "invalid.example"}), 403)
        self.assertEqual(self.status({**self.headers, "Origin": "https://invalid.example"}), 403)
        url = f"ws://127.0.0.1:{self.port}/api/events"
        for headers in ({}, {**self.headers, "Origin": "https://invalid.example"}):
            with self.assertRaises(InvalidStatus) as error:
                connect(url, additional_headers=headers, proxy=None)
            self.assertEqual(error.exception.response.status_code, 403)

        with connect(url, additional_headers=self.headers, proxy=None) as feed:
            row = self.cli_json("run", "--", sys.executable, "-I", "-c",
                                "open('new','w').write('data')", "private-argument")
            received = []
            while not received or received[-1]["kind"] != "exited":
                received.append(json.loads(feed.recv(timeout=5)))
        self.assertIn("new", [event["path"] for event in received])
        events = self.cli_json("events", str(row["id"]), "--after", str(received[1]["id"]))
        self.assertEqual(events, received[2:])
        with connect(url + "?after=" + str(received[-2]["id"]),
                     additional_headers=self.headers, proxy=None) as feed:
            self.assertEqual(json.loads(feed.recv(timeout=3)), received[-1])
        self.assertNotIn(b"private-argument", (self.data / "history.sqlite3").read_bytes())

    def test_stop_and_restart_after_service_crash(self):
        stopped = self.cli_json("run", "--", sys.executable, "-I", "-c",
                                "import time; time.sleep(8)")
        self.cli_json("stop", str(stopped["id"]))
        for _ in range(30):
            if self.cli_json("sessions")[0]["ended"]:
                break
            time.sleep(0.05)
        self.assertEqual(self.cli_json("sessions")[0]["exit_code"], -15)

        script = """from pathlib import Path
import time
with open('runs', 'a') as f:
    f.write('x')
for _ in range(200):
    if Path('release').exists():
        break
    time.sleep(.05)
"""
        row = self.cli_json("run", "--", sys.executable, "-I", "-c", script)
        old_headers = self.headers
        self.server.kill()
        self.server.wait(timeout=5)
        self.start_service()
        self.assertEqual(self.status(old_headers), 403)
        self.assertEqual(self.cli_json("sessions")[-1]["state"], "unknown")
        (self.root / "release").touch()
        for _ in range(30):
            if self.cli_json("sessions")[-1]["state"] == "interrupted":
                break
            time.sleep(.05)
        self.assertEqual(self.cli_json("sessions")[-1]["state"], "interrupted")
        self.assertEqual((self.root / "runs").read_text(), "x")
        with open_store(self.root, self.data) as (_, store):
            self.assertNotIn("runs", store.checkpoint(row["baseline"]).files)
