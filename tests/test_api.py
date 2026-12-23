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

    def api(self, path, body=None, *, status=200, headers=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            auth = self.headers if headers is None else headers
            connection.request("GET" if body is None else "POST", "/api/" + path,
                               None if body is None else json.dumps(body),
                               {**auth, "Content-Type": "application/json"})
            response = connection.getresponse()
            self.assertEqual(response.status, status, path)
            return json.loads(response.read())
        finally:
            connection.close()

    def browser(self):
        url = subprocess.check_output([*self.cli, "dashboard"], text=True).strip()
        self.assertTrue(url.startswith(f"http://127.0.0.1:{self.port}/#"))
        ticket = {"ticket": url.split("#")[1]}
        token = self.api("dashboard/connect", ticket, headers={})["token"]
        self.api("dashboard/connect", ticket, headers={}, status=409)
        return {"Authorization": f"Bearer {token}"}

    def test_dashboard_privileges_and_stream(self):
        browser = self.browser()
        self.assertNotEqual(browser, self.headers)
        self.assertEqual(self.status(browser), 200)
        self.api("sessions", {}, headers=browser, status=403)
        self.api("dashboard/link", {}, headers=browser, status=403)
        self.api("demo", {}, headers={**browser, "Origin": "https://invalid.example"}, status=403)
        url = f"ws://127.0.0.1:{self.port}/api/events"
        origin = f"http://127.0.0.1:{self.port}"
        protocols = ["agentlens", browser["Authorization"].split()[1]]
        with self.assertRaises(InvalidStatus):
            connect(url, subprotocols=protocols, origin="https://invalid.example", proxy=None)
        with connect(url, subprotocols=protocols, origin=origin, proxy=None) as feed:
            self.assertEqual(feed.subprotocol, "agentlens")
            row = self.cli_json("run", "--", sys.executable, "-I", "-c", "pass")
            self.assertEqual(json.loads(feed.recv(timeout=4))["session_id"], row["id"])
        self.shutdown(self.server)
        self.start_service()
        self.assertEqual(self.status(browser), 403)
        self.assertEqual(self.api("sessions", headers=self.browser())[0]["id"], row["id"])

    def test_preview_conflict_confirmation_and_history(self):
        note = self.root / "note"
        note.write_text("before")
        (self.root / ".env").touch()
        row = self.cli_json("run", "--", sys.executable, "-I", "-c",
                            "open('note','w').write('edited'); open('other','w').close()")
        self.headers = self.browser()
        for _ in range(100):
            if self.api("sessions/1")["ended"]:
                break
            time.sleep(.05)
        summary = self.api("sessions/1/summary")
        self.assertEqual(summary["files"], 2)
        self.assertEqual(summary["skipped"], [[".env", "excluded by name"]])
        latest, = self.api("events?files=true&limit=1&before=999")
        change, = self.api(f"events?files=true&limit=1&before={latest['id']}")
        self.assertEqual(change["session_id"], row["id"])
        diff = f"events/{change['id']}/diff"
        self.assertIn("+edited", self.api(diff)["diff"])

        def preview():
            return self.api("recovery-plans", {"event_id": change["id"]})

        def execute(plan, confirm, status=200):
            return self.api(f"recovery-plans/{plan['id']}/execute",
                            {"confirm": confirm}, status=status)

        cancelled = preview()
        self.assertEqual(cancelled["path"], "note")
        self.assertIn("+before", cancelled["diff"])
        self.assertFalse(execute(cancelled, False)["restored"])
        execute(cancelled, True, 409)
        stale = preview()
        note.write_text("manual edit")
        execute(stale, True, 409)
        self.assertEqual(note.read_text(), "manual edit")
        note.write_text("edited")
        plan = preview()
        execute(plan, "false", 422)
        self.assertTrue(execute(plan, True)["restored"])
        execute(plan, True, 409)
        self.assertEqual(note.read_text(), "before")
        self.assertEqual(self.api("events?before=999&limit=1")[0]["kind"], "restored")
        self.root.rename(self.root.with_name("moved"))
        self.assertIn("+edited", self.api(diff)["diff"])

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
