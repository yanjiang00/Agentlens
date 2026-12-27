"""Deterministic threshold, cooldown and isolation checks without model calls."""

import json
import sqlite3
import unittest
from contextlib import closing
from dataclasses import asdict, replace

from agentlens import alert_rules
from agentlens.alert_rules import Rule, Rules
from agentlens.activity import record
from agentlens.alerts import Detector
from agentlens.storage import SCHEMA
from agentlens.workspace import Refused


class AlertTests(unittest.TestCase):
    def setUp(self):
        self.detector = Detector(1)
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.executescript(SCHEMA)

    def call(self, at, tool="read", status="success", server="fixture"):
        detail = json.dumps({"server": server, "tool": tool, "status": status})
        self.detector.tool(detail, at, 1)

    def rules(self):
        return [alert["rule"] for alert in self.detector.pending]

    def test_strict_settings_and_allowed_ranges(self):
        self.assertEqual(alert_rules.parse(asdict(Rules())), Rules())
        for key, (low, high) in alert_rules.LIMITS.items():
            for value in (low, high, low - 1, high + 1, True, 1.5, None, "5"):
                with self.subTest(key=key, value=value):
                    raw = asdict(Rules())
                    if key == "seconds":
                        raw["file_burst"]["seconds"] = value
                    elif key == "cooldown":
                        raw[key] = value
                    else:
                        raw[key]["threshold"] = value
                    if type(value) is int and low <= value <= high:
                        self.assertEqual(asdict(alert_rules.parse(raw)), raw)
                    else:
                        with self.assertRaises(ValueError):
                            alert_rules.parse(raw)
        for invalid in [{"enabled": 1}, {"extra": True}, {"seconds": 0}]:
            raw = asdict(Rules())
            raw["high_cpu"].update(invalid)
            with self.assertRaises(ValueError):
                alert_rules.parse(raw)

    def test_custom_resource_durations_and_cooldown(self):
        self.detector = Detector(1, Rules(high_cpu=Rule(125, 2), high_memory=Rule(32, 4), cooldown=5))
        for at in range(8):
            self.detector.resources({"cpu_percent": 124 if at == 3 else 125,
                                     "rss_bytes": 32 * 1024**2}, at)
            if at == 3:
                self.assertEqual(self.rules(), ["high_cpu"])
            if at == 6:
                self.assertEqual(self.rules(), ["high_cpu", "high_memory"])
        self.assertEqual(self.rules(), ["high_cpu", "high_memory", "high_cpu"])
        self.assertIn("125%", self.detector.pending[0]["message"])

    def test_muted_file_rule_still_breaks_a_tool_pattern(self):
        self.detector = Detector(1, Rules(file_burst=Rule(2, 1, False), possible_loop=Rule(4, 3),
                                          repeated_failure=Rule(2, 1, False)))
        for i in range(3):
            self.call(i, status="tool_error")
        for path in ("a", "b"):
            self.detector.file(path, 3, 10)
        for i in range(3, 6):
            self.call(i, status="tool_error")
        self.assertEqual(self.rules(), [])
        self.call(6, status="tool_error")
        self.assertEqual(self.rules(), ["possible_loop"])
        self.assertEqual(len(self.detector.paths), 0)

    def test_custom_failure_window_and_muted_loop_and_resources(self):
        settings = Rules(repeated_failure=Rule(2, 1), possible_loop=Rule(4, 10, False),
                         high_cpu=Rule(10, 2, False), high_memory=Rule(10, 2, False))
        self.detector = Detector(1, settings)
        self.call(0, status="rpc_error")
        self.call(2, status="rpc_error")
        self.assertEqual(self.rules(), [])
        for i in range(3, 20):
            self.call(i, status="rpc_error")
            self.detector.resources({"cpu_percent": 100, "rss_bytes": 32 * 1024**2}, i)
        self.assertEqual(self.rules(), ["repeated_failure"])

    def test_legacy_sessions_have_no_snapshot_and_invalid_data_is_rejected(self):
        self.assertIsNone(alert_rules.report(self.db, 1)["session"])
        with self.db:
            alert_rules.update(self.db, 0, replace(Rules(), cooldown=5))
        with self.db:
            self.db.execute("UPDATE alert_settings SET settings='{}'")
        with self.assertRaises(Refused):
            alert_rules.current(self.db)

    def test_file_window_distinct_paths_and_cooldown(self):
        for i in range(500):
            self.detector.file(str(i % 49), 0, i)
        self.detector.file("outside", 11, 501)
        self.assertEqual(self.rules(), [])
        for i in range(1000):
            self.detector.file(str(i), 21, i)
        self.assertEqual(self.rules(), ["file_burst"])
        self.assertLessEqual(len(self.detector.paths), 50)
        for i in range(50):
            self.detector.file(str(i), 40, i)
        self.assertEqual(self.rules(), ["file_burst"])
        for i in range(50):
            self.detector.file(str(i), 81, i)
        self.assertEqual(self.rules(), ["file_burst"] * 2)

    def test_failures_require_same_server_tool_and_consecutive_errors(self):
        self.call(0, status="tool_error")
        self.call(1, status="rpc_error")
        self.call(2, status="tool_error", server="other")
        self.call(3, status="tool_error")
        self.call(4, status="tool_error")
        self.call(5, status="cancel_requested")
        self.call(6, status="rpc_error")
        self.call(7, status="tool_error")
        self.call(67, status="tool_error")
        self.assertEqual(self.rules(), [])
        self.call(67, status="rpc_error")
        self.assertEqual(self.rules(), ["repeated_failure"])

    def test_possible_loop_uses_observations_and_resets_on_progress(self):
        for i in range(9):
            self.call(i, tool=str(i % 2))
        self.detector.file("progress.py", 10, 4)
        for i in range(9):
            self.call(11 + i, tool=str(i % 2))
        self.assertEqual(self.rules(), [])
        self.call(20, tool="1")
        self.assertEqual(self.rules(), ["possible_loop"])
        for i in range(21, 100):
            self.call(i, tool=str((i - 1) % 2))
        self.assertEqual(self.rules(), ["possible_loop"])

    def test_slow_patterns_and_timeouts_do_not_trigger(self):
        for i in range(20):
            self.call(i * 5)
        for i in range(40):
            self.call(105 + i, status="timeout" if i % 8 == 0 else "success")
        self.assertEqual(self.rules(), [])

    def test_unrecognized_names_cannot_establish_a_pattern(self):
        for i in range(12):
            self.call(i, tool="[unrecognized]", status="rpc_error")
        self.assertEqual(self.rules(), [])

    def test_resources_require_uninterrupted_samples(self):
        sample = {"cpu_percent": 90, "rss_bytes": 2048 * 1024**2}
        for at in range(30):
            self.detector.resources(sample, at)
        self.detector.resources({**sample, "sample_error": "missing"}, 30)
        for at in range(31, 60):
            self.detector.resources(sample, at)
        for at in range(63, 93):
            self.detector.resources(sample, at)
        self.assertEqual(self.rules(), [])
        self.detector.resources(sample, 93)
        self.assertEqual(self.rules(), ["high_cpu", "high_memory"])
        for at in range(94, 160):
            self.detector.resources(sample, at)
        self.assertEqual(self.rules(), ["high_cpu", "high_memory"])

    def test_resource_rules_rearm_independently(self):
        for at in range(95):
            self.detector.resources({"cpu_percent": 110 if at != 31 else 1,
                                     "rss_bytes": 0}, at)
        self.assertEqual(self.rules(), ["high_cpu", "high_cpu"])

    def test_committed_activity_is_scoped_and_only_consumed_once(self):
        for number in (1, 2):
            for i in range(30):
                record(self.db, number, "created", path=f"{number}/{i}")
        self.detector.check(self.db)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM events WHERE kind='alert'").fetchone()[0], 0)
        for i in range(20):
            record(self.db, 1, "deleted", path=f"old/{i}")
        self.detector.check(self.db)
        self.detector.check(self.db)
        row, = self.db.execute("SELECT session_id,detail FROM events WHERE kind='alert'").fetchall()
        self.assertEqual(row[0], 1)
        self.assertEqual(json.loads(row[1])["rule"], "file_burst")

    def test_pause_breaks_call_and_resource_streaks(self):
        for at in range(30):
            self.detector.resources({"cpu_percent": 99}, at)
        for i in range(9):
            self.call(i)
        record(self.db, 1, "paused")
        record(self.db, 1, "resumed")
        self.detector.check(self.db)
        self.detector.resources({"cpu_percent": 99}, 30)
        self.call(10)
        self.assertEqual(self.rules(), [])
