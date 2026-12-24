import errno
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlens import processes, storage, supervisor, workspace
from agentlens.activity import event_rows, session_rows
from agentlens.recovery import undo
from agentlens.storage import open_store
from agentlens.supervisor import Supervisor
from agentlens.workspace import Refused


def wait_for(check, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.04)
    raise AssertionError("Session did not reach expected state")


def command(script):
    return [sys.executable, "-I", "-S", "-c", script]


class Sessions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name) / "data"
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()
        self.service = self.enterContext(Supervisor(self.data))

    def row(self, number):
        return session_rows(self.data, number)[0]

    def done(self, number):
        wait_for(lambda: self.row(number)["ended"])
        return self.row(number)

    def test_rapid_writes_crash_and_undo(self):
        (self.root / "source").write_text("before")
        (self.root / "gone").touch()
        number = self.service.start(self.root, command("""
from pathlib import Path
Path('source').rename('destination')
Path('gone').unlink()
for i in range(100):
    Path(str(i)).write_text(str(i))
raise SystemExit(17)
"""))
        row = self.done(number)
        self.assertEqual((row["state"], row["exit_code"]), ("failed", 17))
        with open_store(self.root, self.data) as (root, store):
            first = store.checkpoint(row["baseline"])
            last = store.checkpoint(row["final"])
            self.assertEqual(set(first.files), {"source", "gone"})
            self.assertEqual(len(last.files), 101)
            self.assertEqual(store.load(last.files["destination"]), b"before")
            for i in range(100):
                self.assertEqual(store.load(last.files[str(i)]), str(i).encode())
            undo(root, store, first.id, last.id, "source", lambda _: True)
        self.assertEqual((self.root / "source").read_text(), "before")
        events = event_rows(self.data, number, 0, 500)
        self.assertIn(("deleted", "gone"), {(e["kind"], e["path"]) for e in events})
        self.assertEqual(event_rows(self.data, number, events[5]["id"], 3), events[6:9])

    def test_failed_baseline_prevents_launch(self):
        (self.root / "large").write_bytes(b"123")
        with patch.object(workspace, "MAX_BYTES", 2), self.assertRaises(Refused):
            self.service.start(self.root, command("open('ran','w')"))
        self.assertFalse((self.root / "ran").exists())
        self.assertEqual(self.row(1)["state"], "failed")
        self.assertIsNone(self.row(1)["pid"])

    def test_monitor_start_failure_cancels_waiting_command(self):
        start = supervisor.threading.Thread.start

        def start_or_fail(thread):
            if thread.name.startswith("session-"):
                raise RuntimeError("injected monitor failure")
            return start(thread)

        with patch.object(supervisor.threading.Thread, "start", start_or_fail):
            with self.assertRaisesRegex(RuntimeError, "injected"):
                self.service.start(self.root, command("open('ran','w')"))
        self.assertFalse((self.root / "ran").exists())
        self.assertEqual(self.row(1)["state"], "failed")

    def test_periodic_scan_recovers_missed_notification(self):
        with patch.object(supervisor.Hints, "on_any_event", return_value=None), \
                patch.object(supervisor, "SCAN_INTERVAL", 0.3):
            number = self.service.start(self.root, command("""
import time
open('missed','w').write('v1')
time.sleep(5)
"""))
            wait_for(lambda: any(e["path"] == "missed"
                                 for e in event_rows(self.data, number, 0, 100)), seconds=3)
            self.assertIsNone(self.row(number)["ended"])
            self.service.stop(number)
            self.done(number)

    def test_live_events_resource_sampling_lost_events_and_stop(self):
        number = self.service.start(self.root, command("""
import time
open('live', 'w').write('v1')
time.sleep(6)
"""))
        wait_for(lambda: self.row(number)["latest"] != self.row(number)["baseline"], seconds=4)
        wait_for(lambda: self.row(number)["cpu_percent"] is not None)
        self.assertGreater(self.row(number)["rss_bytes"], 0)
        self.service.jobs[number].hints.on_events_lost(None)
        wait_for(lambda: self.row(number)["protection"] == "degraded")
        with self.assertRaises(Refused):
            self.service.stop(number, force=True)
        self.service.stop(number)
        row = self.done(number)
        self.assertEqual(row["exit_code"], -15)
        self.assertGreater(row["final"], row["baseline"])

    def test_distinct_workspaces_and_overlap_guard(self):
        child = self.root / "sub"
        child.mkdir()
        alias = self.root.parent / "alias"
        alias.symlink_to(child)
        sibling = self.root.parent / "other"
        sibling.mkdir()
        sleeper = command("import time; time.sleep(5)")
        first = self.service.start(child, sleeper)
        for directory in (child, alias, self.root):
            with self.assertRaises(Refused):
                self.service.start(directory, sleeper)
        second = self.service.start(sibling, sleeper)
        with open_store(self.root, self.data, wait=True) as (root, store):
            with self.assertRaisesRegex(Refused, "overlaps"):
                undo(root, store, 1, 2, "file", self.fail)
        self.service.stop(first)
        self.service.stop(second)
        self.done(first)
        self.done(second)

    def test_surviving_child_is_monitored_until_last_write(self):
        number = self.service.start(self.root, command("""
import os, time
if os.fork() == 0:
    time.sleep(1)
    open('late','w').write('child')
    os._exit(0)
"""))
        wait_for(lambda: self.row(number)["children"] == 1)
        self.assertIsNone(self.row(number)["ended"])
        row = self.done(number)
        self.assertEqual(row["protection"], "degraded")
        with open_store(self.root, self.data) as (_, store):
            self.assertIn("late", store.checkpoint(row["final"]).files)

    def test_budget_failure_keeps_baseline_available(self):
        (self.root / "old").write_text("x")
        with patch.object(storage, "BUDGET", 1):
            number = self.service.start(self.root, command("open('new','w').write('abc')"))
            row = self.done(number)
        self.assertIsNone(row["final"])
        self.assertEqual(row["protection"], "degraded")
        with open_store(self.root, self.data) as (_, store):
            self.assertEqual(store.load(store.checkpoint(row["baseline"]).files["old"]), b"x")

    def test_unreadable_baseline_prevents_execution(self):
        (self.root / "private").touch()
        with patch.object(workspace, "read_file", side_effect=PermissionError("unreadable")):
            with self.assertRaises(PermissionError):
                self.service.start(self.root, command("open('ran','w')"))
        self.assertFalse((self.root / "ran").exists())
        self.assertIsNone(self.row(1)["baseline"])
        self.assertEqual(self.row(1)["protection"], "degraded")

    def test_failed_end_scans_do_not_report_complete_protection(self):
        cases = [
            patch.object(storage.Store, "save", side_effect=OSError(errno.ENOSPC, "disk full")),
            patch.object(workspace, "read_file", side_effect=Refused("File changed while reading")),
        ]
        for index, fault in enumerate(cases):
            directory = self.root / str(index)
            directory.mkdir()
            with self.subTest(case=index), fault:
                number = self.service.start(directory, command("open('new','w').write('data')"))
                row = self.done(number)
                self.assertEqual(row["exit_code"], 0)
                self.assertIsNone(row["final"])
                self.assertEqual(row["protection"], "degraded")
                with open_store(directory, self.data) as (_, store):
                    self.assertEqual(store.checkpoint(row["baseline"]).files, {})

    def test_wall_clock_shift_does_not_interrupt_controlled_process(self):
        number = self.service.start(self.root, command("import time; time.sleep(8)"))
        row = self.row(number)
        job = self.service.jobs[number]
        with patch.object(processes.psutil.Process, "create_time", return_value=row["birth"] - 60):
            self.assertTrue(processes.members(row["pid"], row["birth"], job.identity))
            self.service.stop(number)
            result = self.done(number)
        self.assertEqual(result["exit_code"], -15)
        self.assertEqual(result["protection"], "healthy")

    def test_pid_reuse_blocks_signal(self):
        proc = processes.psutil.Process()
        identity = (processes.boot_id(), processes.start_ticks(proc.pid) + 1)
        with patch.object(processes.psutil, "pids", return_value=[proc.pid]), \
                patch.object(os, "getsid", return_value=proc.pid):
            with self.assertRaisesRegex(Refused, "identity changed"):
                processes.members(proc.pid, proc.create_time(), identity)
        with patch.object(processes.psutil.Process, "__ne__", return_value=True), \
                patch.object(proc, "send_signal") as send:
            with self.assertRaises(Refused):
                processes.send_stop([proc], os.getsid(proc.pid), False)
            send.assert_not_called()
