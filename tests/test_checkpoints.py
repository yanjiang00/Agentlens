import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlens import storage, workspace
from agentlens.recovery import apply_selection, changes, export_file, prepare_selection, reconcile, undo, undo_many
from agentlens.storage import open_store
from agentlens.workspace import Refused


def yes(_):
    return True


class CheckpointTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name) / "project"
        self.project.mkdir()
        self.data = Path(tmp.name) / "store"
        self.file = self.project / "main.py"

    def opened(self):
        return open_store(self.project, self.data)

    def capture_pair(self, root, store):
        self.file.write_bytes(b"old\n")
        first = store.capture(root)
        self.file.write_bytes(b"new\n")
        second = store.capture(root)
        return first.id, second.id

    def test_create_edit_delete_and_deduplication(self):
        old = self.project / "deleted"
        new = self.project / "created"
        self.file.write_text("before\n")
        self.file.chmod(0o750)
        old.write_bytes(b"\x00\xff")
        with self.opened() as (root, store):
            first = store.capture(root)
            old.rename(new)
            self.file.write_text("after\n")
            self.file.chmod(0o600)
            second = store.capture(root)
            self.assertEqual(len(list(store.blobs.iterdir())), 3)
            self.assertIn("-before\n+after\n", changes(store, first, second, "main.py"))
            for path in ("main.py", "deleted", "created"):
                self.assertTrue(undo(root, store, first.id, second.id, path, yes))
            self.assertEqual(self.file.read_bytes(), b"before\n")
            self.assertEqual(self.file.stat().st_mode & 0o777, 0o750)
            self.assertEqual(old.read_bytes(), b"\x00\xff")
            self.assertFalse(new.exists())
            self.assertEqual(store.load(second.files["created"]), b"\x00\xff")
            self.assertEqual(store.load(second.files["main.py"]), b"after\n")
            self.assertEqual([r[-1] for r in store.recoveries()], ["verified"] * 3)

    def test_cancel_and_expiry_do_not_write(self):
        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            self.assertFalse(undo(root, store, *pair, "main.py", lambda _: False))
            with patch("agentlens.recovery.time.monotonic", side_effect=[0, 121]):
                with self.assertRaisesRegex(Refused, "expired"):
                    undo(root, store, *pair, "main.py", yes)
            self.assertEqual(self.file.read_bytes(), b"new\n")
            self.assertFalse(list(store.recoveries()))

    def test_manual_edit_before_preview(self):
        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            self.file.write_bytes(b"manual")
            with self.assertRaisesRegex(Refused, "Conflict"):
                undo(root, store, *pair, "main.py", self.fail)
            self.assertEqual(self.file.read_bytes(), b"manual")

    def test_manual_edit_during_preview(self):
        def edit(preview):
            self.assertIn("-new\n+old\n", preview)
            self.file.write_text("manual")
            return True

        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            with self.assertRaisesRegex(Refused, "after preview"):
                undo(root, store, *pair, "main.py", edit)
            self.assertEqual(self.file.read_text(), "manual")

    def test_exclusions_and_unsafe_paths(self):
        outer = self.project.parent / "outside"
        outer.write_text("secret")
        (self.project / "alias").symlink_to(outer)
        (self.project / "linked").hardlink_to(outer)
        (self.project / ".env").write_text("secret")
        (self.project / ".git").mkdir()
        (self.project / ".git/config").write_text("secret")
        os.mkfifo(self.project / "fifo")
        with self.opened() as (root, store):
            first = store.capture(root)
            self.assertEqual(set(first.skipped), {"alias", "linked", ".env", ".git", "fifo"})
            self.assertFalse(list(store.blobs.iterdir()))
            (self.project / "alias").unlink()
            (self.project / "alias").write_text("tracked")
            second = store.capture(root)
            for path in ("alias", ".env", "../outside", str(outer), "sub/../../outside"):
                with self.subTest(path=path), self.assertRaises(Refused):
                    undo(root, store, first.id, second.id, path, yes)
        self.assertEqual(outer.read_text(), "secret")

    def test_parent_swapped_for_symlink_after_preview(self):
        folder = self.project / "src"
        folder.mkdir()
        self.file = folder / "main.py"
        outside = self.project.parent / "outside"

        def swap(_):
            folder.rename(outside)
            folder.symlink_to(outside, target_is_directory=True)
            return True

        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            with self.assertRaises((Refused, OSError)):
                undo(root, store, *pair, "src/main.py", swap)
            self.assertEqual((outside / "main.py").read_text(), "new\n")

    def test_new_hard_link_blocks_recovery(self):
        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            alias = self.project.parent / "alias"
            alias.hardlink_to(self.file)
            with self.assertRaises(Refused):
                undo(root, store, *pair, "main.py", yes)
            self.assertEqual(alias.read_bytes(), b"new\n")

    def test_workspace_moved_during_confirmation(self):
        moved = self.project.parent / "moved"

        def move(_):
            self.project.rename(moved)
            self.project.mkdir()
            return True

        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            with self.assertRaisesRegex(Refused, "Workspace directory changed"):
                undo(root, store, *pair, "main.py", move)
        self.assertFalse(self.file.exists())
        self.assertEqual((moved / "main.py").read_text(), "new\n")

    def test_cli_across_invocations(self):
        def cli(*args, answer=""):
            result = subprocess.run(
                [sys.executable, "-m", "agentlens", "--workspace", self.project,
                 "--data-dir", self.data, *args],
                capture_output=True, text=True, input=answer, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            return result.stdout

        self.file.write_text("start\n")
        cli("snapshot")
        self.file.write_text("end\n")
        cli("snapshot")
        self.assertIn("-start\n+end\n", cli("diff", "1", "2"))
        copy = self.project.parent / "export.txt"
        cli("export", "1", "main.py", copy)
        self.assertEqual(copy.read_bytes(), b"start\n")
        args = ("undo", "1", "2", "main.py")
        self.assertIn("Cancelled", cli(*args, answer="no\n"))
        self.assertEqual(self.file.read_text(), "end\n")
        self.assertIn("-end\n+start\n", cli(*args, answer="yes\n"))
        self.assertEqual(self.file.read_text(), "start\n")
        self.assertIn("verified", cli("history"))

    def test_export_after_conflict_is_private_and_never_clobbers(self):
        destination = self.project.parent / "saved"
        with self.opened() as (root, store):
            first, second = self.capture_pair(root, store)
            self.file.write_bytes(b"manual")
            with self.assertRaisesRegex(Refused, "Conflict"):
                undo(root, store, first, second, "main.py", self.fail)
            export_file(store, first, "main.py", destination)
            self.assertEqual(destination.read_bytes(), b"old\n")
            self.assertEqual(destination.stat().st_mode & 0o777, 0o600)
            link = self.project.parent / "link"
            link.symlink_to(self.file)
            for path in (destination, link, self.data / "copy", self.project / "copy"):
                with self.subTest(path=path), self.assertRaises(Refused):
                    export_file(store, second, "main.py", path)
            self.assertEqual(self.file.read_bytes(), b"manual")
            self.assertEqual(destination.read_bytes(), b"old\n")
            with self.assertRaisesRegex(Refused, "absent"):
                export_file(store, first, "missing", self.project.parent / "none")

    def test_local_exclusions_keep_defaults_and_protect_old_paths(self):
        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            (self.project / ".env").touch()
            (self.project / "private").mkdir()
            (self.project / "private" / "note").write_text("sensitive")
            rules = self.data / "exclude.txt"
            rules.write_text("*.py\nprivate\n")
            checkpoint = store.capture(root)
            self.assertEqual(checkpoint.files, {})
            self.assertEqual(set(checkpoint.skipped), {"main.py", "private", ".env"})
            with self.assertRaisesRegex(Refused, "local rule"):
                undo(root, store, *pair, "main.py", yes)
            self.assertEqual(self.file.read_bytes(), b"new\n")
            rules.write_text("bad/path")
            with self.assertRaisesRegex(Refused, "filename patterns"):
                store.capture(root)

    def test_batch_preflight_refuses_late_change_before_first_write(self):
        other = self.project / "other"
        with self.opened() as (root, store):
            first = store.capture(root)
            self.file.write_text("new")
            other.write_text("new")
            second = store.capture(root)
            paths = ["main.py", "other"]

            def edit(preview):
                self.assertEqual(preview.count("DELETE "), 2)
                other.write_text("manual")
                return True

            with self.assertRaisesRegex(Refused, "after preview"):
                undo_many(root, store, first.id, second.id, paths, edit)
            self.assertEqual(self.file.read_text(), "new")
            self.assertEqual(other.read_text(), "manual")
            self.assertEqual(list(store.recoveries()), [])

    def test_batch_failure_keeps_verified_interrupted_and_unattempted_items(self):
        paths = ["a", "b", "c"]
        with self.opened() as (root, store):
            first = store.capture(root)
            for name in paths:
                (self.project / name).write_text(name)
            second = store.capture(root)
            with self.assertRaisesRegex(Refused, "distinct"):
                undo_many(root, store, first.id, second.id, ["a", "a"], self.fail)
            self.assertFalse(undo_many(root, store, first.id, second.id, paths, lambda _: False))
            self.assertEqual(list(store.recoveries()), [])
            original = workspace.replace

            def fail_second(directory, name, *args):
                if name == "b":
                    raise OSError("injected write failure")
                original(directory, name, *args)

            with patch.object(workspace, "replace", fail_second), self.assertRaises(OSError):
                undo_many(root, store, first.id, second.id, paths, yes)
        with self.opened() as (root, store):
            self.assertIn("prior state present", next(reconcile(root, store)))
            self.assertEqual([(r[1], r[-1]) for r in store.recoveries()], [
                ("a", "verified"), ("b", "interrupted - prior state present"), ("c", "unattempted"),
            ])
            self.assertFalse((self.project / "a").exists())
            for name in paths:
                self.assertEqual(store.load(second.files[name]), name.encode())
            self.assertTrue(undo_many(root, store, first.id, second.id, ["b", "c"], yes))
            self.assertFalse(list(self.project.iterdir()))

    def test_dashboard_partial_batch_preserves_verified_activity_and_journal(self):
        with self.opened() as (root, store):
            session = store.db.execute(
                "INSERT INTO sessions(workspace,root,name,ended) VALUES(?,?,'fixture',CURRENT_TIMESTAMP)",
                (store.workspace, str(self.project)),
            ).lastrowid
            previous = store.capture(root)
            entries = []
            for name in ("a", "b", "c"):
                (self.project / name).write_text(name)
                point = store.capture(root)
                entries.append((previous.id, point.id, name))
                previous = point
            selection = prepare_selection(root, store, entries)
            original = workspace.replace

            def fail_second(directory, name, *args):
                if name == "b":
                    raise OSError("injected failure")
                original(directory, name, *args)

            with patch.object(workspace, "replace", fail_second), self.assertRaisesRegex(
                    Refused, "Verified 1 of 3 files. Stopped at 'b'"):
                apply_selection(root, store, selection, session=session)
        with self.opened() as (_, store):
            self.assertEqual([row[-1] for row in store.recoveries()], ["verified", "pending", "unattempted"])
            self.assertEqual(store.db.execute("SELECT kind,path,before_id,after_id FROM events").fetchall(),
                             [("restored", "a", entries[0][1], entries[0][0])])
            self.assertEqual(sorted(p.name for p in self.project.iterdir()), ["b", "c"])

    def test_combined_preview_size_is_bounded_across_files(self):
        with self.opened() as (root, store):
            first = store.capture(root)
            for name in ["one", "two"]:
                (self.project / name).write_text("data")
            last = store.capture(root)
            with patch("agentlens.recovery.changes", return_value="x" * (1024**2 + 1)), \
                    self.assertRaisesRegex(Refused, "2 MiB"):
                prepare_selection(root, store, [(first.id, last.id, name) for name in ("one", "two")])
            self.assertEqual(list(store.recoveries()), [])

    def test_storage_separation_and_workspace_identity(self):
        with self.assertRaises(Refused), open_store(self.project, self.project / "backups"):
            self.fail()
        with self.opened() as (root, store):
            number = store.capture(root).id
        self.project.rename(self.project.parent / "previous")
        self.project.mkdir()
        with self.opened() as (_, store), self.assertRaises(Refused):
            store.checkpoint(number)

    def test_limits_do_not_publish_incomplete_checkpoints(self):
        self.file.write_bytes(b"1234")
        with self.opened() as (root, store):
            for module, name, limit in ((storage, "BUDGET", 3), (workspace, "MAX_BYTES", 3),
                                        (workspace, "MAX_FILES", 0)):
                with self.subTest(name=name), patch.object(module, name, limit):
                    with self.assertRaises(Refused):
                        store.capture(root)
            self.assertFalse(list(store.history()))

    def test_corrupt_blob_blocks_recovery(self):
        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            version = store.checkpoint(pair[0]).files["main.py"]
            (store.blobs / version.digest).write_bytes(b"bad")
            with self.assertRaisesRegex(Refused, "integrity"):
                undo(root, store, *pair, "main.py", yes)
            self.assertEqual(self.file.read_bytes(), b"new\n")

    def test_sql_failure_after_content_publication(self):
        with self.opened() as (root, store):
            first, second = self.capture_pair(root, store)
            store.db.execute("""CREATE TEMP TRIGGER fail BEFORE INSERT ON checkpoints
                                BEGIN SELECT RAISE(ABORT, 'injected'); END""")
            self.file.write_text("uncommitted")
            with self.assertRaises(sqlite3.IntegrityError):
                store.capture(root)
        with self.opened() as (_, store):
            self.assertEqual([row[0] for row in store.history()], [first, second])
            self.assertEqual(store.load(store.checkpoint(first).files["main.py"]), b"old\n")

    def test_interruption_before_replace_preserves_current_state(self):
        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            with patch.object(os, "replace", side_effect=OSError("injected")):
                with self.assertRaises(OSError):
                    undo(root, store, *pair, "main.py", yes)
        with self.opened() as (root, store):
            self.assertIn("prior state present", next(reconcile(root, store)))
            self.assertEqual(self.file.read_bytes(), b"new\n")
            self.assertEqual(list(self.project.iterdir()), [self.file])

    def test_exit_after_replace_before_journal_completion(self):
        with self.opened() as (root, store):
            self.capture_pair(root, store)
        child = """import os, sys
from agentlens.storage import open_store
from agentlens.recovery import undo
with open_store(*sys.argv[1:]) as (root, store):
    store.finish = lambda *_: os._exit(42)
    undo(root, store, 1, 2, 'main.py', lambda _: True)
"""
        result = subprocess.run([sys.executable, "-c", child, self.project, self.data])
        self.assertEqual(result.returncode, 42)
        with self.opened() as (root, store):
            self.assertIn("target present", next(reconcile(root, store)))
            self.assertEqual(self.file.read_text(), "old\n")
            self.assertFalse(list(reconcile(root, store)))

    def test_edit_before_restart_is_never_replayed(self):
        with self.opened() as (root, store):
            pair = self.capture_pair(root, store)
            with patch.object(store, "finish", side_effect=OSError("injected")):
                with self.assertRaises(OSError):
                    undo(root, store, *pair, "main.py", yes)
        self.file.write_text("manual")
        with self.opened() as (root, store):
            self.assertIn("conflict", next(reconcile(root, store)))
            self.assertEqual(self.file.read_text(), "manual")
