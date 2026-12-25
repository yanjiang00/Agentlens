"""Read-only process discovery against a temporary name match."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlens.discovery import Discovery


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        binary = Path(tmp.name) / "claude"
        shutil.copy("/bin/sleep", binary)
        self.child = subprocess.Popen([binary, "15"], start_new_session=True)
        self.addCleanup(self.child.wait, timeout=3)
        self.addCleanup(self.child.terminate)
        self.pid = self.child.pid
        self.enterContext(patch("agentlens.discovery.psutil.pids", return_value=[self.pid]))
        self.discovery = Discovery({})

    def test_name_is_only_a_hint(self):
        with patch("psutil.Process.cmdline", side_effect=AssertionError), \
                patch("psutil.Process.environ", side_effect=AssertionError), \
                patch("psutil.Process.cwd", side_effect=AssertionError):
            row, = self.discovery.scan(set())
        self.assertEqual(row["match"], "name")
        self.assertEqual(row["name"], "Claude Code")
        self.assertEqual(row["pid"], self.pid)
        self.assertIsNone(row["cpu_percent"])
        self.assertEqual(self.discovery.scan({self.pid}), [])
        self.assertIsNone(self.child.poll())

    def test_skip_other_owners_reused_ids_and_exited_processes(self):
        with patch("agentlens.discovery.os.geteuid", return_value=os.geteuid() + 1):
            self.assertEqual(self.discovery.scan(set()), [])
        with patch("agentlens.discovery.start_ticks", side_effect=[100, 101]):
            self.assertEqual(self.discovery.scan(set()), [])
        self.child.terminate()
        self.child.wait(timeout=3)
        self.assertEqual(self.discovery.scan(set()), [])
