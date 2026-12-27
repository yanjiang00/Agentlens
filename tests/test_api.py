"""Exercise the CLI and the actual HTTP and WebSocket listeners on loopback."""

import http.client
import json
import os
import shutil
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

    def start_service(self, *options, env=None):
        self.server = subprocess.Popen([*self.cli, "serve", *options], env=env)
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

    def test_external_process_discovery_and_control_boundary(self):
        executable = self.root.parent / "local-cli"
        shutil.copy("/bin/sleep", executable)
        self.shutdown(self.server)
        self.start_service("--agent-path", f"gemini={executable}")
        browser = self.browser()
        with subprocess.Popen([executable, "20"], env={**os.environ, "TEST": "PRIVATE"}) as external:
            try:
                row = self.cli_json("run", "--", executable, "20")
                number = str(row["id"])
                self.api("processes", headers={}, status=403)
                found = {r["pid"]: r for r in self.api("processes", headers=browser)}
                self.assertNotIn(row["pid"], found)
                match = found[external.pid]
                self.assertEqual(match["name"], "Gemini CLI")
                self.assertEqual(match["match"], "executable")
                self.assertEqual(set(match), {"name", "match", "status", "pid", "cpu_percent", "rss_bytes"})
                time.sleep(.3)
                again = {r["pid"]: r for r in self.cli_json("processes")}
                self.assertIsNotNone(again[external.pid]["cpu_percent"])
                self.api(f"processes/{external.pid}/pause", {}, headers=browser, status=403)
                self.api(f"sessions/{external.pid}/pause", {}, headers=browser, status=409)
                self.api(f"sessions/{number}/pause", {}, headers={}, status=403)
                self.assertEqual(self.cli_json("pause", number)["state"], "paused")
                self.api(f"sessions/{number}/pause", {}, headers=browser, status=409)
                self.assertEqual(self.api(f"sessions/{number}/resume", {}, headers=browser)["state"], "running")
                self.assertEqual(self.api(f"sessions/{number}/pause", {}, headers=browser)["state"], "paused")
                self.assertEqual(self.cli_json("resume", number)["state"], "running")
                self.cli_json("stop", number)
                self.assertIsNone(external.poll())
            finally:
                external.terminate()

    @unittest.skipUnless(shutil.which("node"), "Node.js is required for the npm-style process fixture")
    def test_external_node_script_opt_in_and_privacy(self):
        install = self.root.parent / "local tools"
        install.mkdir()
        # A separate runtime inode keeps the opt-in check scoped to this fixture.
        node = install / "node"
        shutil.copy(shutil.which("node"), node)
        script = install / "entry point.mjs"
        script.write_text("#!/usr/bin/env node\nsetTimeout(() => {}, 25000)\n")
        script.chmod(0o700)
        alias = install / "gemini"
        alias.symlink_to(script)
        env = {**os.environ, "PATH": str(install)}
        self.shutdown(self.server)
        self.start_service(env=env)
        with subprocess.Popen([alias, "PRIVATE_NODE_TASK"], env=env, start_new_session=True) as external:
            try:
                self.assertIsNone(self.api("agents")["node_scripts"])
                self.assertNotIn(external.pid, [row["pid"] for row in self.api("processes")])
                self.shutdown(self.server)
                self.start_service("--match-node-scripts", env=env)
                browser = self.browser()
                self.assertEqual(self.api("agents")["node_scripts"], ["Gemini CLI"])
                managed = self.cli_json("run", "--", alias, "CONTROLLED_TASK")
                try:
                    found = {row["pid"]: row for row in self.api("processes", headers=browser)}
                    self.assertNotIn(managed["pid"], found)
                    row = found[external.pid]
                    self.assertEqual((row["name"], row["match"]), ("Gemini CLI", "script"))
                    self.assertEqual(set(row), {"name", "match", "pid", "status", "cpu_percent", "rss_bytes"})
                    time.sleep(.3)
                    result = self.cli_json("processes")
                    self.assertNotIn("PRIVATE_NODE_TASK", str(result))
                    self.assertNotIn(str(install), str(result))
                    self.assertNotIn(managed["pid"], [r["pid"] for r in result])
                    self.assertIsNotNone(next(r["cpu_percent"] for r in result if r["pid"] == external.pid))
                    self.api(f"processes/{external.pid}/stop", {}, headers=browser, status=403)
                    self.assertIsNone(external.poll())
                    self.assertNotIn(b"PRIVATE_NODE_TASK", (self.data / "history.sqlite3").read_bytes())
                finally:
                    self.cli_json("stop", str(managed["id"]))
            finally:
                external.terminate()

    def test_proxy_zero_calls_and_event_filters(self):
        entry = Path(__file__).resolve().parents[1] / "scripts" / "agentlens_cli.py"
        row = self.cli_json("run", "--", sys.executable, "-I", entry, "--data-dir", self.data,
                            "proxy", "--", sys.executable, "-I", "-S", "-c", "pass")
        number = row["id"]
        browser = self.browser()
        for _ in range(120):
            if self.api(f"sessions/{number}")["ended"]:
                break
            time.sleep(.05)
        summary = self.api(f"sessions/{number}/summary", headers=browser)
        self.assertEqual(summary["tool_calls"], 0)
        self.assertEqual(self.api(f"events?session_id={number}&tools=true", headers=browser), [])
        self.api("events?files=true&tools=true", headers=browser, status=422)

    def test_storage_and_confirmed_cleanup_keep_history_and_invalidate_undo(self):
        browser = self.browser()
        note = self.root / "note"
        note.write_text("before")
        row = self.cli_json("run", "--", sys.executable, "-I", "-c",
                            "from pathlib import Path; Path('note').write_text('after')")
        number = row["id"]
        for _ in range(150):
            if self.api(f"sessions/{number}")["ended"]:
                break
            time.sleep(.05)
        event, = self.api(f"events?session_id={number}&files=true")
        undo = self.api("recovery-plans", {"event_id": event["id"]}, headers=browser)
        self.api("storage", headers={}, status=403)
        self.assertEqual(self.api("storage", headers=browser)["used_bytes"], 11)
        body = {"session_id": number}
        self.api("cleanup-plans", body, headers={}, status=403)
        self.api("cleanup-plans", {"path": "note"}, headers=browser, status=422)
        plan = self.api("cleanup-plans", body, headers=browser)
        self.assertEqual(plan["bytes"], 11)
        path = f"cleanup-plans/{plan['id']}/execute"
        self.api(path, {"confirm": "yes"}, headers=browser, status=422)
        self.api(path, {"confirm": False}, headers=browser)
        self.api(path, {"confirm": True}, headers=browser, status=409)
        self.assertEqual(self.api("storage")["used_bytes"], 11)
        plan = self.api("cleanup-plans", body, headers=browser)
        path = f"cleanup-plans/{plan['id']}/execute"
        self.api(path, {"confirm": True}, headers=browser)
        self.api(path, {"confirm": True}, headers=browser, status=409)
        self.api(f"recovery-plans/{undo['id']}/execute", {"confirm": True}, headers=browser, status=409)
        self.assertEqual(note.read_text(), "after")
        self.shutdown(self.server)
        self.start_service()
        self.assertEqual(self.api("storage")["used_bytes"], 0)
        self.assertEqual(self.api(f"sessions/{number}/summary")["points"], 0)
        self.assertEqual(self.api(f"sessions/{number}/summary")["released"], 2)
        released, = self.api(f"events?session_id={number}&files=true")
        self.assertTrue(released["released"])
        self.api(f"events/{event['id']}/diff", status=409)
        self.api(f"events/{event['id']}/original", status=409)

    def test_alert_filter_and_history_after_restart(self):
        browser = self.browser()
        row = self.cli_json("run", "--", sys.executable, "-I", "-c",
                            "from pathlib import Path; [Path(str(i)).touch() for i in range(60)]")
        for _ in range(150):
            session = self.api(f"sessions/{row['id']}")
            if session["ended"]:
                break
            time.sleep(.05)
        self.assertEqual(session["state"], "exited")
        self.assertEqual(session["protection"], "healthy")
        self.assertEqual(session["alert_count"], 1)
        path = f"events?session_id={row['id']}&alerts=true"
        self.api(path, headers={}, status=403)
        self.api(path + "&files=true", headers=browser, status=422)
        alert, = self.api(path, headers=browser)
        self.assertEqual(alert["kind"], "alert")
        self.assertEqual(alert["alert"]["rule"], "file_burst")
        self.assertEqual(self.api(path + "&after=" + str(alert["id"])), [])
        self.assertEqual(self.cli_json("events", str(row["id"]), "--alerts"), [alert])
        self.shutdown(self.server)
        self.start_service()
        self.assertEqual(self.api(path), [alert])

    def test_output_scope_live_reconnect_and_restart(self):
        browser = self.browser()
        origin = f"http://127.0.0.1:{self.port}"
        url = f"ws://127.0.0.1:{self.port}/api/sessions/1/output"
        protocols = ["agentlens", browser["Authorization"].split()[1]]
        for source, credentials in (("https://invalid.example", protocols), (origin, ["agentlens", "bad"])):
            with self.assertRaises(InvalidStatus):
                connect(url, origin=source, subprotocols=credentials, proxy=None)
        row = self.cli_json("run", "--show-output", "--", sys.executable, "-I", "-c", """
import sys, time
from pathlib import Path
print("private-output-test", flush=True)
deadline = time.monotonic() + 8
while not Path("continue").exists() and time.monotonic() < deadline:
    time.sleep(.02)
print("final message", file=sys.stderr)
""")
        self.assertEqual(row["id"], 1)
        with connect(url, origin=origin, subprotocols=protocols, proxy=None) as feed:
            first = json.loads(feed.recv(timeout=4))
            if not first["chunks"]:
                first = json.loads(feed.recv(timeout=4))
            self.assertFalse(first["closed"])
            self.assertEqual(first["chunks"], [["stdout", "private-output-test\n"]])
        (self.root / "continue").touch()
        with connect(url, origin=origin, subprotocols=protocols, proxy=None) as feed:
            while True:
                last = json.loads(feed.recv(timeout=4))
                if last["closed"]:
                    break
            self.assertEqual(last["chunks"], first["chunks"] + [["stderr", "final message\n"]])
        for _ in range(100):
            if self.api("sessions/1")["ended"]:
                break
            time.sleep(.05)
        self.assertNotIn("private-output-test", str(self.api("events")))
        self.assertNotIn("private-output-test", str(self.api("sessions")))
        self.cli_json("run", "--", sys.executable, "-I", "-c", "print('private')")
        with connect(url.replace("/1/", "/2/"), additional_headers=self.headers, proxy=None) as feed:
            self.assertEqual(json.loads(feed.recv(timeout=4)), {"available": False})
        self.shutdown(self.server)
        for path in self.data.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"private-output-test", path.read_bytes())
        self.start_service()
        with connect(url, additional_headers=self.headers, proxy=None) as feed:
            self.assertEqual(json.loads(feed.recv(timeout=4)), {"available": False})

    def test_dashboard_privileges_and_stream(self):
        browser = self.browser()
        self.assertEqual(self.api("agents", headers=browser)["workspaces"], [])
        self.api("launch-plans", {"agent": "codex", "workspace": str(self.root),
                                 "prompt": "make a change"}, headers=browser, status=409)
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

    def launcher(self):
        self.shutdown(self.server)
        program = self.data.parent / "codex"
        program.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > arguments\n")
        program.chmod(0o700)
        self.start_service("--allow-workspace", self.root, "--agent-path", f"gemini={program}",
                           env={**os.environ, "PATH": str(program.parent)})
        self.headers = self.browser()
        return program, {"agent": "codex", "workspace": str(self.root),
                         "prompt": "hello $(touch unexpected); echo 'test'\nsecond line"}

    def test_dashboard_launch(self):
        program, body = self.launcher()
        catalog = self.api("agents")
        self.assertEqual(catalog["workspaces"], [str(self.root)])
        self.assertEqual({a["id"]: a["path"] for a in catalog["agents"]},
                         {"codex": str(program), "claude": None, "gemini": str(program)})
        for invalid in ({"agent": "claude"}, {"agent": str(program)}, {"prompt": " --help"},
                        {"prompt": "  "}, {"prompt": "a\0b"}, {"workspace": str(self.root.parent)}):
            self.api("launch-plans", {**body, **invalid}, status=409)
        self.api("launch-plans", {**body, "argv": ["other"]}, status=422)
        self.api("launch-plans", {**body, "capture_output": "true"}, status=422)
        self.api("launch-plans", {**body, "prompt": "x"*4001}, status=422)
        self.assertEqual(self.api("launch-plans", {**body, "agent": "gemini"})["argv"],
                         [str(program), "-p", body["prompt"]])
        confirm = {"confirm": True, "prompt": body["prompt"]}

        def preview():
            plan = self.api("launch-plans", body)
            self.assertFalse(plan["capture_output"])
            self.assertEqual(plan["argv"], [str(program), "exec", "--ephemeral", "--sandbox",
                                            "workspace-write", body["prompt"]])
            return f"launch-plans/{plan['id']}/execute"

        for changed in ({"confirm": False}, {"prompt": "another task"}):
            url = preview()
            self.api(url, {**confirm, **changed}, status=409)
            self.api(url, confirm, status=409)
        url = preview()
        self.api(url, {**confirm, "confirm": "true"}, status=422)
        self.api(url, {**confirm, "workspace": "/"}, status=422)
        self.api(url, {**confirm, "capture_output": True}, status=422)
        self.assertEqual(self.api("sessions"), [])
        self.assertFalse(list(self.root.iterdir()))
        session = self.api(url, confirm, status=201)
        self.api(url, confirm, status=409)
        self.assertEqual(session["name"], "Codex")
        for _ in range(100):
            if self.api("sessions/1")["ended"]:
                break
            time.sleep(.05)
        self.assertEqual(self.api("sessions/1")["exit_code"], 0)
        self.assertNotIn(body["prompt"], str(self.api("sessions")))
        self.assertEqual((self.root / "arguments").read_text(),
                         "exec\n--ephemeral\n--sandbox\nworkspace-write\n" + body["prompt"] + "\n")
        event, = self.api("events?files=true")
        self.assertEqual(event["path"], "arguments")
        plan = self.api("recovery-plans", {"event_id": event["id"]})
        self.api(f"recovery-plans/{plan['id']}/execute", {"confirm": True})
        self.assertFalse(list(self.root.iterdir()))

    def test_launch_rejects_replaced_directory_and_executable(self):
        program, body = self.launcher()
        confirm = {"confirm": True, "prompt": body["prompt"]}
        first, second = [self.api("launch-plans", body)["id"] for _ in range(2)]
        moved = self.root.rename(self.root.with_name("moved"))
        self.root.mkdir()
        self.api(f"launch-plans/{first}/execute", confirm, status=409)
        self.root.rmdir()
        moved.rename(self.root)
        program.rename(program.with_suffix(".old"))
        program.write_text("#!/bin/sh\nexit 1\n")
        program.chmod(0o700)
        self.api(f"launch-plans/{second}/execute", confirm, status=409)
        self.assertEqual(self.api("sessions"), [])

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
        self.assertIsNone(summary["tool_calls"])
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
        self.assertEqual(self.cli_json("pause", str(row["id"]))["state"], "paused")
        old_headers = self.headers
        self.server.kill()
        self.server.wait(timeout=5)
        self.start_service()
        self.assertEqual(self.status(old_headers), 403)
        self.assertEqual(self.cli_json("sessions")[-1]["state"], "unknown")
        self.api(f"sessions/{row['id']}/resume", {}, status=409)
        (self.root / "release").touch()
        for _ in range(30):
            if self.cli_json("sessions")[-1]["state"] == "interrupted":
                break
            time.sleep(.05)
        self.assertEqual(self.cli_json("sessions")[-1]["state"], "interrupted")
        self.assertEqual((self.root / "runs").read_text(), "x")
        with open_store(self.root, self.data) as (_, store):
            self.assertNotIn("runs", store.checkpoint(row["baseline"]).files)
