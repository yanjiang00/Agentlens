"""Run a real stdio client against isolated, disposable AgentLens history."""

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import Client, StdioServerParameters

from agentlens.activity import event_rows, publish, update
from agentlens.mcp_server import history
from agentlens.storage import database, open_store
from agentlens.workspace import DIR_FLAGS


class MCPTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.data = base / "history #1"
        self.root = base / "project"
        self.other = base / "sibling"
        self.session = self.record(self.root)
        self.foreign = self.record(self.other)
        self.events = {row["kind"]: row["id"] for row in event_rows(self.data, self.session, 0, 100)}
        self.preview = {"session_id": self.session, "event_id": self.events["modified"]}

    def record(self, project):
        project.mkdir()
        (project / "note").write_bytes(b"ORIGINAL\n")
        (project / "removed").touch()
        with open_store(project, self.data) as (root, store):
            number = store.db.execute(
                "INSERT INTO sessions(workspace,root,name) VALUES (?,?,?)",
                (store.workspace, str(project), "mock"),
            ).lastrowid
            first = store.capture(root, publish=lambda db, cp: publish(db, number, None, cp, "baseline"))
            (project / "note").write_bytes(b"EDITED\n")
            (project / "removed").unlink()
            (project / "added").touch()
            store.capture(root, publish=lambda db, cp: publish(db, number, first, cp, "final"))
            update(store.db, number, state="exited", ended="2026-01-01 01:23:45", exit_code=0)
        return number

    def client(self, *flags, data=None):
        params = StdioServerParameters(command=sys.executable, args=[
            "-m", "agentlens", "--workspace", str(self.root),
            "--data-dir", str(data or self.data), "mcp", *flags,
        ])
        return Client(params, read_timeout_seconds=20)

    async def call(self, client, name, **args):
        result = await client.call_tool(name, args)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(json.loads(result.content[0].text), result.structured_content)
        return result.structured_content

    async def denied(self, client, name, **args):
        result = await client.call_tool(name, args)
        self.assertTrue(result.is_error, result.content)
        self.assertIsNone(result.structured_content)
        self.assertNotIn(str(self.root.parent), result.content[0].text)
        return result.content[0].text

    async def test_stdio_discovery_scope_and_pagination(self):
        async with self.client() as client:
            tools = (await client.list_tools()).tools
            self.assertEqual({tool.name for tool in tools}, {
                "list_agents", "get_session_history", "get_file_changes", "preview_rollback",
            })
            for tool in tools:
                self.assertTrue(tool.annotations.read_only_hint)
                self.assertFalse(tool.annotations.destructive_hint)
                self.assertFalse(tool.input_schema["additionalProperties"])
            agents = await self.call(client, "list_agents")
            self.assertEqual([row["id"] for row in agents["items"]], [self.session])
            self.assertNotIn(str(self.root), json.dumps(agents))
            self.assertFalse((await self.call(client, "list_agents", active_only=True))["items"])
            params = {"session_id": self.session}
            events = await self.call(client, "get_session_history", **params)
            self.assertEqual(events["items"][0]["kind"], "baseline")
            first = await self.call(client, "get_file_changes", limit=2, **params)
            second = await self.call(client, "get_file_changes", after=first["next_after"], **params)
            self.assertEqual([e["kind"] for e in first["items"] + second["items"]],
                             ["created", "modified", "deleted"])
            self.assertIsNone(second["next_after"])

    async def test_previews_read_only_with_local_diff_opt_in(self):
        def contents():
            return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in self.root.parent.rglob("*")
                    if p.is_file()}

        initial = contents()
        async with self.client() as client:
            for kind, action in (("modified", "overwrite"), ("created", "delete"), ("deleted", "restore")):
                result = await self.call(client, "preview_rollback", session_id=self.session,
                                         event_id=self.events[kind])
                self.assertEqual(result["action"], action)
                self.assertTrue(result["requires_local_confirmation"])
                self.assertNotIn("reverse_diff", result)
                self.assertNotIn("ORIGINAL", json.dumps(result))
                self.assertNotIn("plan_id", result)
        async with self.client("--include-diffs") as client:
            result = await self.call(client, "preview_rollback", **self.preview)
            self.assertIn("-EDITED\n+ORIGINAL\n", result["reverse_diff"])
        self.assertEqual(contents(), initial)

    async def test_denies_extra_arguments_other_workspaces_and_mutations(self):
        foreign_event = event_rows(self.data, self.foreign, 0, 1, files=True)[0]["id"]
        async with self.client() as client:
            for name in ("execute_rollback", "stop", "start", "undo"):
                await self.denied(client, name, **self.preview)
            for args in ({"path": "../note"}, {"confirm": True}, {"include_diffs": True},
                         {"event_id": self.events["baseline"]}, {"event_id": foreign_event},
                         {"session_id": self.foreign, "event_id": foreign_event}):
                await self.denied(client, "preview_rollback", **(self.preview | args))
            for args in ({"limit": 101}, {"after": -1}, {"limit": True}, {"limit": "10"}):
                await self.denied(client, "list_agents", **args)
            for name in ("get_session_history", "get_file_changes"):
                await self.denied(client, name, session_id=self.foreign)
            self.assertTrue((await self.call(client, "list_agents"))["items"])
        self.assertEqual((self.root / "note").read_bytes(), b"EDITED\n")

    async def test_live_conflicts_and_replaced_workspace(self):
        async with self.client("--include-diffs") as client:
            with database(self.data) as db:
                update(db, self.session, ended=None)
            self.assertIn("active", await self.denied(client, "preview_rollback", **self.preview))
            with database(self.data) as db:
                update(db, self.session, ended="2026-01-01 01:23:45")
            note = self.root / "note"
            note.write_text("manual edit")
            self.assertIn("conflict", await self.denied(client, "preview_rollback", **self.preview))
            note.unlink()
            note.symlink_to(self.other / "note")
            await self.denied(client, "preview_rollback", **self.preview)
            self.root.rename(self.root.with_name("original"))
            self.root.mkdir()
            await self.denied(client, "list_agents")

    async def test_missing_store_not_initialized(self):
        missing = self.data.with_name("missing")
        async with self.client(data=missing) as client:
            await self.denied(client, "list_agents")
        self.assertFalse(missing.exists())

    def test_database_enforces_read_only(self):
        root = os.open(self.root, DIR_FLAGS)
        try:
            with history(root, self.root, self.data) as store:
                store.db.execute("PRAGMA query_only=OFF")
                with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                    store.db.execute("DELETE FROM events")
        finally:
            os.close(root)
