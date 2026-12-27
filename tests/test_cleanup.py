"""Storage cleanup runs only against disposable stores."""

import json
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from agentlens import cleanup
from agentlens.activity import publish
from agentlens.storage import database, open_store
from agentlens.workspace import Refused, digest


class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "project"
        self.root.mkdir()
        self.data = self.root.with_name("history")
        self.blobs = self.data / "blobs"
        self.file = self.root / "note"
        self.file.write_bytes(b"shared")
        with open_store(self.root, self.data) as (root, store):
            number = store.db.execute(
                "INSERT INTO sessions(workspace,root,name,state,ended) "
                "VALUES(?,?,'test','exited',CURRENT_TIMESTAMP)", (store.workspace, str(self.root))
            ).lastrowid
            self.first = store.capture(root, publish=lambda db, cp: publish(db, number, None, cp, "baseline"))
            self.file.write_bytes(b"unique")
            self.last = store.capture(root, publish=lambda db, cp: publish(db, number, self.first, cp, "final"))

    def orphan(self, data=b"orphan"):
        path = self.blobs / digest(data)
        path.write_bytes(data)
        return path

    def test_usage_and_orphans_do_not_touch_history_or_unknown_entries(self):
        orphan = self.orphan()
        (self.blobs / "temporary").write_bytes(b"123")
        link = self.blobs / ("a" * 64)
        link.symlink_to(self.file)
        hard = self.blobs / ("b" * 64)
        hard.hardlink_to(self.file)
        before = cleanup.usage(self.data)
        self.assertEqual(before["checkpoints"], 2)
        plan = cleanup.preview(self.data)
        self.assertEqual(plan.summary["ignored"], 3)
        self.assertEqual(plan.summary["blobs"], 1)
        self.assertTrue(orphan.exists())
        cleanup.execute(self.data, plan)
        self.assertEqual(cleanup.usage(self.data)["used_bytes"], before["used_bytes"] - 6)
        self.assertTrue(link.is_symlink() and hard.exists())
        self.assertEqual(self.file.read_bytes(), b"unique")
        self.assertEqual(cleanup.preview(self.data).summary["blobs"], 0)

    def test_session_release_preserves_shared_data_manual_points_and_stable_ids(self):
        other = self.root.with_name("other")
        other.mkdir()
        (other / "duplicate").write_bytes(b"shared")
        with open_store(other, self.data) as (root, store):
            manual = store.capture(root)
        orphan = self.orphan()
        plan = cleanup.preview(self.data, 1)
        self.assertEqual(plan.summary["checkpoints"], [1, 2])
        self.assertEqual(plan.summary["bytes"], 6)
        cleanup.execute(self.data, plan)
        self.assertTrue(orphan.exists())
        self.assertEqual(self.file.read_bytes(), b"unique")
        self.assertFalse((self.blobs / digest(b"unique")).exists())
        with open_store(other, self.data) as (_, store):
            self.assertEqual(store.load(store.checkpoint(manual.id).version("duplicate")), b"shared")
        with open_store(self.root, self.data) as (root, store):
            self.assertEqual(list(store.history()), [])
            with self.assertRaisesRegex(Refused, "released"):
                store.checkpoint(self.last.id)
            self.assertGreater(store.capture(root).id, manual.id)
        self.assertEqual(cleanup.preview(self.data, 1).summary["checkpoints"], [])

    def test_recovery_journal_pins_both_sides(self):
        with open_store(self.root, self.data) as (_, store):
            store.reserve_recoveries(["note"], self.last.id, self.first.id)
        plan = cleanup.preview(self.data, 1)
        self.assertEqual(plan.summary["checkpoints"], [])
        self.assertEqual(plan.summary["blobs"], 0)

    def test_other_session_reference_and_expired_preview(self):
        plan = cleanup.preview(self.data, 1)
        with self.assertRaisesRegex(Refused, "expired"):
            cleanup.execute(self.data, replace(plan, deadline=0))
        with database(self.data) as db:
            db.execute("INSERT INTO sessions(workspace,root,name,ended,latest) "
                       "SELECT workspace,root,name,ended,latest FROM sessions")
        with self.assertRaisesRegex(Refused, "changed"):
            cleanup.execute(self.data, plan)
        self.assertEqual(cleanup.preview(self.data, 1).summary["checkpoints"], [self.first.id])

    def test_store_lock_and_unverified_session_block_cleanup(self):
        plan = cleanup.preview(self.data, 1)
        with open_store(self.root, self.data):
            with self.assertRaisesRegex(Refused, "busy"):
                cleanup.execute(self.data, plan)
        with database(self.data) as db:
            db.execute("UPDATE sessions SET ended=NULL,state='unknown'")
        self.assertEqual(cleanup.usage(self.data)["active"], 1)
        with self.assertRaisesRegex(Refused, "unverified"):
            cleanup.execute(self.data, plan)
        with self.assertRaises(Refused):
            cleanup.preview(self.data)

    def test_orphan_becomes_referenced_while_waiting_for_confirmation(self):
        orphan = self.orphan()
        plan = cleanup.preview(self.data)
        self.file.write_bytes(b"orphan")
        with open_store(self.root, self.data) as (root, store):
            store.capture(root)
        with self.assertRaisesRegex(Refused, "changed"):
            cleanup.execute(self.data, plan)
        self.assertTrue(orphan.exists())

    def test_duplicate_keys_cannot_hide_a_reference(self):
        with database(self.data) as db:
            db.execute("UPDATE checkpoints SET manifest=? WHERE id=2", ('{"note":{}, "note":{}}',))
        with self.assertRaisesRegex(Refused, "Invalid manifest"):
            cleanup.preview(self.data)

    def test_malformed_manifest_and_missing_content_fail_closed(self):
        orphan = self.orphan()
        (self.blobs / digest(b"unique")).unlink()
        with self.assertRaisesRegex(Refused, "Missing"):
            cleanup.preview(self.data)
        with database(self.data) as db:
            db.execute("UPDATE checkpoints SET manifest='null' WHERE id=2")
        with self.assertRaisesRegex(Refused, "Invalid manifest"):
            cleanup.preview(self.data)
        self.assertTrue(orphan.exists())

    def test_integrity_failure_and_replaced_candidate_prevent_writes(self):
        damaged = self.blobs / digest(b"unique")
        damaged.write_bytes(b"broken")
        with self.assertRaisesRegex(Refused, "verification"):
            cleanup.execute(self.data, cleanup.preview(self.data, 1))
        self.assertEqual(cleanup.usage(self.data)["released"], 0)
        orphan = self.orphan()
        plan = cleanup.preview(self.data)
        orphan.unlink()
        orphan.symlink_to(self.file)
        with self.assertRaisesRegex(Refused, "changed"):
            cleanup.execute(self.data, plan)
        self.assertTrue(orphan.is_symlink())

    def test_interruption_after_commit_is_recoverable_as_orphans(self):
        plan = cleanup.preview(self.data, 1)
        with patch("agentlens.cleanup.os.unlink", side_effect=OSError("test")):
            with self.assertRaisesRegex(Refused, "incomplete"):
                cleanup.execute(self.data, plan)
        self.assertEqual(cleanup.usage(self.data)["released"], 2)
        retry = cleanup.preview(self.data)
        self.assertEqual(retry.summary["blobs"], 2)
        cleanup.execute(self.data, retry)
        self.assertEqual(cleanup.usage(self.data)["used_bytes"], 0)

    def test_cli_preview_decline_and_confirm_for_older_store(self):
        cli = [sys.executable, "-m", "agentlens", "--data-dir", self.data]
        with database(self.data) as db:
            db.execute("DROP TABLE released_checkpoints")
        self.assertEqual(json.loads(subprocess.check_output([*cli, "storage"]))["used_bytes"], 12)
        args = [*cli, "cleanup", "--session", "1"]
        self.assertIn("Preview only", subprocess.check_output(args, text=True))
        self.assertIn("Cancelled", subprocess.check_output([*args, "--apply"], text=True, input="no\n"))
        self.assertEqual(cleanup.usage(self.data)["used_bytes"], 12)
        self.assertIn("Cleanup complete", subprocess.check_output([*args, "--apply"], text=True, input="yes\n"))
        self.assertEqual(cleanup.usage(self.data)["used_bytes"], 0)
