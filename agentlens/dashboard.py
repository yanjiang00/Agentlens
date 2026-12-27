"""Local dashboard routes. Resolve recovery inputs exclusively from stored events."""

import hashlib
import json
import secrets
import sys
import tempfile
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Query
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool

from . import cleanup
from .activity import record, session_rows
from .recovery import apply_undo, changes, prepare_undo
from .storage import History, database, open_store
from .workspace import Refused


class Tickets:
    """Bounded single-use credentials, invalidated on restart."""

    def __init__(self):
        self.lock = threading.Lock()
        self.pending = {}

    def issue(self, value, deadline):
        key = secrets.token_hex(32)
        with self.lock:
            if len(self.pending) >= 32:
                self.pending.pop(next(iter(self.pending)))
            self.pending[key] = (deadline, value)
        return key

    def take(self, key):
        with self.lock:
            deadline, value = self.pending.pop(key, (0, None))
        if time.monotonic() >= deadline:
            raise Refused("Expired or already used. Request a new link or preview.")
        return value


class Connect(BaseModel):
    ticket: str


class Preview(BaseModel):
    event_id: int


class CleanupPreview(BaseModel, extra="forbid"):
    session_id: int | None = Field(default=None, gt=0, le=2**63 - 1, strict=True)


class LaunchPreview(BaseModel, extra="forbid"):
    agent: str
    workspace: str
    prompt: str = Field(min_length=1, max_length=4000)
    capture_output: StrictBool = False


class LaunchConfirmation(BaseModel, extra="forbid"):
    confirm: StrictBool
    prompt: str = Field(min_length=1, max_length=4000)


class Confirmation(BaseModel):
    confirm: StrictBool


def mock_session(supervisor):
    project = Path(tempfile.mkdtemp(prefix="agentlens-demo-"))
    (project / "src").mkdir()
    (project / "tests").mkdir()
    (project / "src/pricing.py").write_text("def total(price, quantity):\n    return price * quantity\n")
    (project / "config.json").write_text('{\n  "currency": "USD"\n}\n')
    (project / "draft.txt").write_text("Add a discount to the checkout total.\n")
    (project / ".env.example").touch()
    script = r'''from pathlib import Path
from time import sleep

print("Inspecting checkout files…")
sleep(1)
print("Updating src/pricing.py")
Path("src/pricing.py").write_text("def total(price, quantity, discount=0):\n    subtotal = price * quantity\n    return round(subtotal * (1 - discount), 2)\n")
sleep(1)
print("Adding tests/test_pricing.py")
Path("tests/test_pricing.py").write_text("from src.pricing import total\n\ndef test_discount():\n    assert total(10, 2, 0.1) == 18\n")
sleep(1)
print("Updating config.json")
Path("config.json").write_text('{\n  "currency": "USD",\n  "discount": 0.1\n}\n')
sleep(1)
Path("draft.txt").unlink()
print("Removed draft.txt")
sleep(1)
print("Finished the demo edits.")
'''
    return supervisor.start(project, [sys.executable, "-I", "-S", "-u", "-c", script],
                            name="Mock agent", capture_output=True)


def file_event(db, number):
    row = db.execute(
        "SELECT s.id,s.root,s.workspace,e.path,e.before_id,e.after_id FROM events e "
        "JOIN sessions s ON s.id=e.session_id WHERE e.id=? "
        "AND e.kind IN ('created','modified','deleted')", (number,),
    ).fetchone()
    if not row:
        raise HTTPException(404, "File change not found")
    return row


def add_dashboard(app, supervisor, browser_token, launchers):
    data = supervisor.data
    static = Path(__file__).with_name("static")
    links, plans, launches = Tickets(), Tickets(), Tickets()
    cleanups = Tickets()

    @app.get("/api/storage")
    def storage():
        return cleanup.usage(data)

    @app.post("/api/cleanup-plans")
    def preview_cleanup(body: CleanupPreview):
        plan = cleanup.preview(data, body.session_id)
        return {"id": cleanups.issue(plan, plan.deadline), **plan.summary}

    @app.post("/api/cleanup-plans/{key}/execute")
    def execute_cleanup(key: str, body: Confirmation):
        plan = cleanups.take(key)
        if not body.confirm:
            return {"removed": False}
        return {"removed": True, **cleanup.execute(data, plan)}

    @app.get("/")
    def index():
        if not (static / "index.html").is_file():
            return PlainTextResponse("Build the dashboard with npm --prefix web ci and "
                                     "npm --prefix web run build, then restart the service.", 503)
        return FileResponse(static / "index.html")

    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"))

    @app.post("/api/dashboard/link")
    def link():
        return {"ticket": links.issue(browser_token, time.monotonic() + 60)}

    @app.post("/api/dashboard/connect")
    def connect(body: Connect):
        return {"token": links.take(body.ticket)}

    @app.post("/api/demo", status_code=201)
    def demo():
        return session_rows(data, mock_session(supervisor))[0]

    @app.get("/api/agents")
    def agents():
        return launchers.catalog()

    @app.post("/api/launch-plans")
    def preview_launch(body: LaunchPreview):
        _, _, name, argv = launchers.prepare(body.agent, body.workspace, body.prompt)
        # Keep only a digest while the browser reviews the command.
        digest = hashlib.sha256(body.prompt.encode()).digest()
        key = launches.issue((body.agent, body.workspace, digest, body.capture_output), time.monotonic() + 60)
        return {"id": key, "name": name, "root": body.workspace, "argv": argv,
                "capture_output": body.capture_output}

    @app.post("/api/launch-plans/{key}/execute", status_code=201)
    def execute_launch(key: str, body: LaunchConfirmation):
        agent, workspace, digest, capture_output = launches.take(key)
        if not body.confirm or hashlib.sha256(body.prompt.encode()).digest() != digest:
            raise Refused("Confirm the exact task from the preview")
        project, program, name, argv = launchers.prepare(agent, workspace, body.prompt)
        number = supervisor.start(workspace, argv, name=name, project=project, program=program,
                                  capture_output=capture_output)
        return session_rows(data, number)[0]

    @app.get("/api/sessions/{number}/summary")
    def summary(number: int, offset: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=200)):
        with database(data) as db:
            row = db.execute(
                "SELECT s.latest,c.skipped FROM sessions s LEFT JOIN checkpoints c "
                "ON s.latest=c.id WHERE s.id=?", (number,),
            ).fetchone()
            if not row:
                raise HTTPException(404, "Session not found")
            latest, raw = row
            skipped = sorted(json.loads(raw or "{}").items())
            files, points, released, calls = db.execute(
                "SELECT COUNT(DISTINCT CASE WHEN kind IN ('created','modified','deleted') "
                "THEN path END), COUNT(DISTINCT CASE WHEN kind IN ('baseline','observed','final') "
                "AND after_id NOT IN (SELECT checkpoint_id FROM released_checkpoints) "
                "THEN after_id END), COUNT(DISTINCT CASE WHEN kind IN ('baseline','observed','final') "
                "AND after_id IN (SELECT checkpoint_id FROM released_checkpoints) THEN after_id END), "
                "CASE WHEN SUM(kind='mcp_connected') > 0 "
                "THEN SUM(kind='mcp_call') END FROM events WHERE session_id=?", (number,),
            ).fetchone()
            return {"files": files, "points": points, "released": released, "latest": latest, "excluded": len(skipped),
                    "tool_calls": calls, "skipped": skipped[offset:offset + limit]}

    @app.get("/api/events/{number}/diff")
    def diff(number: int):
        with database(data) as db:
            _, _, workspace, path, first, second = file_event(db, number)
            history = History(db, data / "blobs", workspace)
            return {"diff": changes(history, history.checkpoint(first),
                                    history.checkpoint(second), path)}

    @app.get("/api/events/{number}/original")
    def original(number: int):
        with database(data) as db:
            _, _, workspace, path, first, _ = file_event(db, number)
            history = History(db, data / "blobs", workspace)
            version = history.checkpoint(first).version(path)
            if version is None:
                raise HTTPException(404, "No prior version for a new file")
            return Response(history.load(version), media_type="application/octet-stream",
                            headers={"Content-Disposition": "attachment"})

    @app.post("/api/recovery-plans")
    def preview(body: Preview):
        with database(data) as db:
            session, directory, workspace, path, first, second = file_event(db, body.event_id)
        with open_store(directory, data, wait=True) as (root, store):
            if store.workspace != workspace:
                raise Refused("Workspace directory changed")
            plan = prepare_undo(root, store, first, second, path)
        key = plans.issue((session, directory, plan), plan.deadline)
        return {"id": key, "diff": plan.preview, "root": directory, "path": plan.path}

    @app.post("/api/recovery-plans/{key}/execute")
    def execute(key: str, body: Confirmation):
        session, directory, plan = plans.take(key)
        if not body.confirm:
            return {"restored": False}
        with open_store(directory, data, wait=True) as (root, store):
            apply_undo(root, store, plan)
            record(store.db, session, "restored", path=plan.path,
                   before=plan.after_id, after=plan.before_id)
        return {"restored": True}
