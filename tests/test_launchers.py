"""Check discovery and launch grants without executing a local agent."""

import os
import tempfile
import time
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from agentlens.dashboard import Tickets
from agentlens.launchers import Launchers
from agentlens.workspace import Refused


class LauncherTests(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        base = Path(self.stack.enter_context(tempfile.TemporaryDirectory()))
        self.data = base / "history"
        self.root = base / "project"
        self.root.mkdir()
        self.data.mkdir()
        self.stack.enter_context(patch.dict(os.environ, {"PATH": f".:{self.root}:{self.data}"}))

    def test_exclude_local_programs_and_invalid_overrides(self):
        first, second = self.root / "claude", self.data / "gemini"
        for path in (first, second):
            path.touch(mode=0o700)
        launchers = Launchers(self.data, self.stack, [self.root])
        self.assertEqual(launchers.programs, {})
        for override in ("unknown=/bin/true", "claude=relative", f"gemini={second}", f"claude={first}"):
            with self.subTest(override=override), self.assertRaises(Refused):
                Launchers(self.data, self.stack, [self.root], [override])
        for path in ("/", Path.home(), self.data, self.root.parent):
            with self.subTest(path=path), self.assertRaises(Refused):
                Launchers(self.data, self.stack, [path])

    def test_profile_and_deleted_binary(self):
        cli = self.root.parent / "custom CLI"
        cli.write_text("#!/bin/sh\nexit 1\n")
        cli.chmod(0o700)
        launchers = Launchers(self.data, self.stack, [self.root], [f"claude={cli}"])
        task = ("claude", str(self.root), "edit a file")
        self.assertEqual(launchers.prepare(*task)[-1],
                         [str(cli), "--no-session-persistence", "-p", task[-1]])
        cli.unlink()
        with self.assertRaises(Refused):
            launchers.prepare(*task)

    def test_expired_preview(self):
        plans = Tickets()
        key = plans.issue("unused", time.monotonic() - 1)
        with self.assertRaises(Refused):
            plans.take(key)
