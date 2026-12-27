"""Read-only process discovery against temporary executables and npm-style aliases."""

import io
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from agentlens.discovery import Discovery, match_field
from agentlens.launchers import Launchers
from agentlens.workspace import Refused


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


class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.node = self.base / "node"
        self.node.touch(mode=0o700)
        self.script = self.base / "entry point.js"
        self.script.touch(mode=0o700)
        self.alias = self.base / "gemini"
        self.alias.symlink_to(self.script)
        self.enterContext(patch.dict(os.environ, {"PATH": str(self.base)}))
        self.launchers = self.registry()
        self.discovery = Discovery(self.launchers.programs, node=self.launchers.node)

    def registry(self, **kwargs):
        return Launchers(self.base / "data", self.stack, match_node_scripts=True, **kwargs)

    def identify(self, prefix, runtime=None):
        (self.base / "cmdline").write_bytes(prefix + b"\0PRIVATE_TASK\0")
        return self.discovery.scripts.identify(self.base, (runtime or self.node).stat())

    def test_exact_absolute_entry_or_registered_symlink(self):
        self.assertEqual(self.launchers.catalog()["node_scripts"], ["Gemini CLI"])
        for runtime in [b"node", os.fsencode(self.node)]:
            for path in [self.script, self.alias]:
                self.assertEqual(self.identify(runtime + b"\0" + os.fsencode(path)), ("gemini", "script"))
        for prefix in [b"node\0gemini", b"node\0--eval\0", b"node\0/other/gemini\0", b"fake\0"]:
            self.assertIsNone(self.identify(prefix + os.fsencode(self.alias)))
        self.assertIsNone(self.identify(b"node\0" + os.fsencode(self.alias) + b".bak"))

    def test_prefix_stops_before_prompt_and_on_first_mismatch(self):
        prefix = b"node\0" + os.fsencode(self.alias) + b"\0"
        stream = io.BytesIO(prefix + b"PRIVATE_TASK\0")
        with patch.object(Path, "open", return_value=stream) as opened, \
                patch.object(stream, "close"):
            self.assertEqual(self.discovery.scripts.identify(self.base, self.node.stat()), ("gemini", "script"))
            opened.assert_called_once_with("rb", buffering=0)
            self.assertEqual(stream.tell(), len(prefix))
        stream = io.BytesIO(b"--eval\0" + prefix)
        self.assertIsNone(match_field(stream, [os.fsencode(self.alias)]))
        self.assertEqual(stream.tell(), 1)
        for incomplete in [b"node", b"node-too-long\0", b"", b"\0"]:
            self.assertIsNone(match_field(io.BytesIO(incomplete), [b"node"]))
        long = b"/" * 4096
        self.assertIsNone(match_field(io.BytesIO(long + b"\0"), [long]))

    def test_default_and_wrong_runtime_never_open_cmdline(self):
        disabled = Launchers(self.base / "data", self.stack)
        self.assertIsNone(disabled.catalog()["node_scripts"])
        self.assertIsNone(Discovery(disabled.programs).scripts)
        with patch.object(Path, "open", side_effect=AssertionError):
            self.assertIsNone(self.discovery.scripts.identify(self.base, self.script.stat()))
        with patch.object(Path, "open", side_effect=PermissionError):
            self.assertIsNone(self.discovery.scripts.identify(self.base, self.node.stat()))

    def test_replaced_alias_script_or_runtime_is_not_trusted(self):
        entry = b"node\0" + os.fsencode(self.alias)
        self.alias.unlink()
        self.alias.symlink_to(self.node)
        self.assertIsNone(self.identify(entry))
        self.alias.unlink()
        self.alias.symlink_to(self.script)
        self.assertEqual(self.identify(entry), ("gemini", "script"))
        self.script.write_bytes(b"edited")
        self.assertIsNone(self.identify(entry))
        new = self.registry()
        self.discovery = Discovery(new.programs, node=new.node)
        self.node.rename(self.base / "prior-node")
        self.node.touch(mode=0o700)
        self.assertIsNone(self.identify(entry))

    def test_shared_script_path_is_ambiguous_but_alias_is_specific(self):
        (self.base / "claude").symlink_to(self.script)
        registry = self.registry()
        self.discovery = Discovery(registry.programs, node=registry.node)
        self.assertIsNone(self.identify(b"node\0" + os.fsencode(self.script)))
        self.assertEqual(self.identify(b"node\0" + os.fsencode(self.alias)), ("gemini", "script"))

    def test_no_script_no_read_and_invalid_runtime_fails_at_startup(self):
        self.alias.unlink()
        self.alias.touch(mode=0o700)
        registry = self.registry()
        self.assertEqual(registry.catalog()["node_scripts"], [])
        discovery = Discovery(registry.programs, node=registry.node)
        with patch.object(Path, "open", side_effect=AssertionError):
            self.assertIsNone(discovery.scripts.identify(self.base, self.node.stat()))
        with self.assertRaises(Refused):
            self.registry(overrides=[f"claude={self.node}"])
        self.node.unlink()
        with self.assertRaises(Refused):
            self.registry()
