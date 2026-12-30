"""Exercise the preview backend on Linux too. Native CI uses the real boot UUID."""

import os
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from agentlens import platforms, processes, workspace
from agentlens.activity import session_rows
from agentlens.discovery import Discovery
from agentlens.launchers import Launchers
from agentlens.recovery import changes, undo
from agentlens.storage import open_store, store_paths
from agentlens.supervisor import Supervisor
from agentlens.workspace import Refused


class MacPreview(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(platforms, MACOS=True, LINUX=False))
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.base / "My project"
        self.project.mkdir()
        self.data = self.base / "data"

    def test_controlled_session_and_undo(self):
        if sys.platform != "darwin":
            self.enterContext(patch.object(processes, "_mac_boot_id", return_value="darwin:test"))
        self.assertTrue(processes.boot_id().startswith("darwin:"))
        file = self.project / "draft.txt"
        file.write_text("before\n")
        with Supervisor(self.data) as service:
            number = service.start(self.project, [
                sys.executable, "-I", "-S", "-c",
                "import time; open('draft.txt', 'w').write('edited\\n'); time.sleep(1)",
            ])
            job = service.jobs[number]
            self.assertEqual(job.identity[1], round(job.birth * 1_000_000))
            self.assertEqual(processes.members(job.process.pid, job.birth, ("previous", 0)), [])
            job.thread.join(timeout=10)
            row, = session_rows(self.data, number)
            self.assertEqual((row["state"], row["protection"]), ("exited", "healthy"))
        with open_store(self.project, self.data) as (root, store):
            first, final = store.checkpoint(row["baseline"]), store.checkpoint(row["final"])
            self.assertIn("-before\n+edited\n", changes(store, first, final, file.name))
            self.assertTrue(undo(root, store, first.id, final.id, file.name, lambda _: True))
        self.assertEqual(file.read_text(), "before\n")

    def test_unsupported_controls_are_explicit(self):
        with ExitStack() as stack:
            catalog = Launchers(self.data, stack).catalog()
            self.assertEqual(catalog["capabilities"], {"pause": False, "discovery": False})
            with self.assertRaisesRegex(Refused, "Linux"):
                Launchers(self.data, stack, match_node_scripts=True)
        service = Supervisor(self.data)
        for action in (service.pause, service.resume, Discovery({}).scan):
            with self.assertRaisesRegex(Refused, "Linux"):
                action(1)

    def test_path_aliases_and_exclusions(self):
        self.assertTrue(workspace.excluded(".ENV.local"))
        self.assertTrue(workspace.excluded("é.txt", ["?.txt"]))
        self.assertTrue(workspace.excluded("Café.KEY", ["CAFE\u0301.key"]))
        with self.assertRaises(Refused):
            store_paths(self.project, self.base / "MY PROJECT" / "store")
        original = self.project / "Draft"
        original.touch()
        with open_store(self.project, self.data) as (root, _):
            # Simulate a differently spelled directory entry on case-sensitive CI.
            with patch.object(os, "listdir", return_value=["DRAFT"]):
                with self.assertRaisesRegex(Refused, "spelling"):
                    with workspace.parent(root, "Draft"):
                        self.fail("An alias reached recovery")
            if (self.project / "draft").exists():
                with self.assertRaisesRegex(Refused, "spelling"):
                    with workspace.parent(root, "draft"):
                        self.fail("APFS accepted a renamed file")

    def test_invalid_boot_id_blocks_launch(self):
        processes._mac_boot_id.cache_clear()
        self.addCleanup(processes._mac_boot_id.cache_clear)
        with patch.object(processes.subprocess, "check_output", return_value=""), self.assertRaises(Refused):
            processes.boot_id()
