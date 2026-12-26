"""Offline end-to-end checks for the MCP stdio relay."""

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlens.activity import event_rows, session_rows
from agentlens.mcp_proxy import Calls, session_for_proxy
from agentlens.processes import boot_id, start_ticks
from agentlens.storage import database
from agentlens.supervisor import Supervisor


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
PYTHON = [sys.executable, "-I"]


def frame(message):
    return json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False).encode() + b"\r\n"


def request(key, name):
    return {"method": "tools/call", "params": {"name": name, "arguments": {"secret": "ARG_PRIVATE"}},
            "id": key}


class ProxyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()
        self.data = self.root.with_name("history")
        self.proxy = [*PYTHON, str(SCRIPTS / "agentlens_cli.py"), "--data-dir", str(self.data),
                      "proxy", "--label", "local-test", "--"]

    def controlled(self, argv, code=0):
        with Supervisor(self.data) as service:
            number = service.start(self.root, argv, capture_output=True)
            deadline = time.monotonic() + 30
            while number in service.jobs and time.monotonic() < deadline:
                time.sleep(.04)
            self.assertNotIn(number, service.jobs)
            session, = session_rows(self.data, number)
            self.assertEqual(session["exit_code"], code, service.output(number).snapshot())
            self.assertIsNotNone(session["final"])
            return event_rows(self.data, number, 0, 100)

    def test_sdk_client_real_server_and_session_scope(self):
        events = self.controlled([*PYTHON, str(SCRIPTS / "demo_proxy.py"), "--data-dir", str(self.data)])
        calls = [e["tool_call"] for e in events if e["kind"] == "mcp_call"]
        self.assertEqual([c["tool"] for c in calls], ["list_agents", "get_session_history"])
        self.assertTrue(all(c["status"] == "success" and c["duration_ms"] >= 0 for c in calls))
        self.assertIn("mcp_connected", [e["kind"] for e in events])
        self.assertIn("mcp_closed", [e["kind"] for e in events])
        self.assertEqual(event_rows(self.data, 1, 0, 100, files=True), [])
        self.assertEqual(len(event_rows(self.data, 1, 0, 100, tools=True)), 2)
        with database(self.data) as db:
            self.assertIsNone(session_for_proxy(db))

    def test_sdk_alerts_and_source_links(self):
        events = self.controlled([*PYTHON, str(SCRIPTS / "demo_proxy.py"), "--data-dir", str(self.data),
                                  "--alerts"])
        alerts = [e["alert"] for e in events if e["kind"] == "alert"]
        self.assertEqual([a["rule"] for a in alerts], ["repeated_failure", "possible_loop"])
        self.assertEqual([e["kind"] for e in events].count("mcp_call"), 15)
        self.assertEqual(session_rows(self.data, 1)[0]["alert_count"], 2)
        calls = {e["id"]: e["tool_call"] for e in events if e["kind"] == "mcp_call"}
        self.assertEqual([calls[a["source_id"]]["status"] for a in alerts], ["tool_error", "success"])
        self.assertNotIn(str(2**63 - 1), str(alerts))

    def test_concurrent_calls_reverse_requests_cancellation_and_privacy(self):
        wire = b"".join(map(frame, [
            request(1, "slow"), request("1", "fast"), request(3, "cancel"), request(4, "bad"),
            {"method": "notifications/cancelled", "params": {"requestId": 3, "reason": "WHY_PRIVATE"}},
            {"id": 1, "result": {"roots": []}},
        ]))
        reply = b"".join(map(frame, [
            {"method": "roots/list", "id": 1},
            {"method": "notifications/progress", "params": {"progress": 0.5}},
            {"id": "1", "result": {"isError": True, "content": ["RESULT_PRIVATE"]}},
            {"id": 4, "error": {"code": -32602, "message": "ERROR_PRIVATE"}},
            {"id": 1, "result": {"content": []}},
            {"id": 3, "result": {"content": []}},
        ]))
        server = ("import sys; assert sys.stdin.buffer.read() == " + repr(wire) +
                  "; sys.stdout.buffer.write(" + repr(reply) + ")")
        client = ("import subprocess, sys; p = subprocess.run(sys.argv[1:], input=" + repr(wire) +
                  ", capture_output=True, start_new_session=True, timeout=10); "
                  "assert p.returncode == 0 and p.stdout == " + repr(reply) + " and not p.stderr")
        events = self.controlled([*PYTHON, "-c", client, *self.proxy, *PYTHON, "-S", "-c", server])
        calls = [e["tool_call"] for e in events if e["kind"] == "mcp_call"]
        self.assertEqual([(c["tool"], c["status"]) for c in calls], [
            ("cancel", "cancel_requested"), ("fast", "tool_error"), ("bad", "rpc_error"),
            ("slow", "success"),
        ])
        self.assertTrue(all(c["server"] == "local-test" for c in calls))
        for path in self.data.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"_PRIVATE", path.read_bytes())

    def test_server_exit_during_call(self):
        server = "import sys; sys.stdin.readline(); sys.exit(7)"
        client = ("import subprocess, sys; p = subprocess.run(sys.argv[1:], input=" +
                  repr(frame(request(1, "lost"))) + ", capture_output=True, timeout=6); "
                  "assert p.returncode == 7 and not p.stdout")
        events = self.controlled([*PYTHON, "-c", client, *self.proxy, *PYTHON, "-S", "-c", server])
        self.assertIn("mcp_transport_error", [e["kind"] for e in events])
        call, = [e["tool_call"] for e in events if e["kind"] == "mcp_call"]
        self.assertEqual(call["status"], "interrupted")

    def test_unattached_proxy_large_frame_and_invalid_server_stdout(self):
        wire = frame({"method": "notifications/message", "params": {"text": "中" * 80000}})
        result = subprocess.run([*self.proxy, *PYTHON, "-S", "-c",
                                 "import sys; sys.stdout.buffer.write(sys.stdin.buffer.readline())"],
                                input=wire, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, wire)
        self.assertIn(b"without history", result.stderr)
        self.assertFalse(self.data.exists())
        for data in (b"unrelated log", b"[]", b'{"jsonrpc":"2.0"}', b"\xff"):
            result = subprocess.run([*self.proxy, *PYTHON, "-S", "-c",
                                     "import sys; sys.stdout.buffer.write(" + repr(data + b"\n") + ")"],
                                    input=b"", capture_output=True, timeout=6)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, b"")
            self.assertNotIn(data, result.stderr)

    def test_timeout_does_not_double_count_late_responses(self):
        events = []
        calls = Calls(lambda _, detail: events.append(json.loads(detail)), "test", 2)
        with patch("agentlens.mcp_proxy.time.monotonic", return_value=1):
            calls.observe(request(0, "delayed"), True)
        with patch("agentlens.mcp_proxy.time.monotonic", return_value=3):
            calls.expire()
        calls.observe({"id": 0, "result": {}}, False)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["duration_ms"], 2000)
        self.assertEqual(events[0]["status"], "timeout")

    def test_requires_matching_live_identity(self):
        with Supervisor(self.data), database(self.data) as db:
            pid = os.getpid()
            ticks = start_ticks(pid)
            db.execute("INSERT INTO sessions(workspace,root,name,state,pid) "
                       "VALUES('example',?,'example','running',?)", (str(self.root), pid))
            db.execute("INSERT INTO process_identities VALUES(1,?,?)", (boot_id(), ticks + 1))
            self.assertIsNone(session_for_proxy(db))
            db.execute("UPDATE process_identities SET start_ticks=?", (ticks,))
            self.assertEqual(session_for_proxy(db), 1)
            db.execute("UPDATE process_identities SET boot_id='previous'")
            self.assertIsNone(session_for_proxy(db))

    def test_failed_spawn_records_transport_error_without_command(self):
        events = self.controlled([*self.proxy, str(self.root / "PRIVATE_MISSING_SERVER")], code=1)
        self.assertIn("mcp_transport_error", [e["kind"] for e in events])
        self.assertNotIn("PRIVATE_MISSING_SERVER", str(events))
