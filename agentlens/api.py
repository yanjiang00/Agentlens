"""Loopback-only API for controlled sessions."""

import asyncio
import os
import re
import secrets
import sqlite3
from contextlib import ExitStack

import psutil
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from . import alert_rules
from .activity import event_rows, session_rows
from .dashboard import BUILD_HINT, STATIC, add_dashboard
from .discovery import Discovery
from .launchers import Launchers
from .storage import database
from .supervisor import Supervisor
from .workspace import Refused


class AlertUpdate(BaseModel, extra="forbid"):
    revision: int = Field(strict=True, ge=0, le=2**63 - 1)
    settings: dict


class Launch(BaseModel):
    workspace: str
    argv: list[str] = Field(min_length=1)
    capture_output: StrictBool = False


class LocalAccess:
    def __init__(self, app, *, port, token, browser_token):
        self.app = app
        self.host = f"127.0.0.1:{port}"
        self.auth = f"Bearer {token}".encode()
        self.browser = browser_token.encode()

    def authorized(self, scope, headers):
        auth = headers.getlist("authorization")
        if len(auth) == 1 and secrets.compare_digest(auth[0].encode(), self.auth):
            return True
        if scope["type"] == "websocket":
            protocols = scope["subprotocols"]
            return (headers.get("origin") == "http://" + self.host and len(protocols) == 2
                    and protocols[0] == "agentlens"
                    and secrets.compare_digest(protocols[1].encode(), self.browser))
        path, method = scope["path"], scope["method"]
        if method == "GET" and (path == "/" or path.startswith("/assets/")):
            return True
        if method == "POST" and path == "/api/dashboard/connect":
            return True
        if len(auth) != 1 or not secrets.compare_digest(auth[0].encode(), b"Bearer " + self.browser):
            return False
        return method == "GET" or (method == "POST" and re.fullmatch(
            r"/api/(demo|alert-rules|sessions/[0-9]+/(?:stop|pause|resume)|(?:recovery|launch|cleanup)-plans(/[a-f0-9]{64}/execute)?)", path
        ))

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = Headers(scope=scope)
            allowed = (
                headers.getlist("host") == [self.host]
                and headers.getlist("origin") in ([], ["http://" + self.host])
                and self.authorized(scope, headers)
            )
            if not allowed:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await JSONResponse({"detail": "Access denied"}, 403)(scope, receive, send)
                return

        async def secured(message):
            if message["type"] == "http.response.start":
                message["headers"].extend([
                    (b"cache-control", b"no-store"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"x-content-type-options", b"nosniff"),
                    (b"content-security-policy", b"default-src 'self'; base-uri 'none'; "
                     b"frame-ancestors 'none'; object-src 'none'; connect-src 'self' ws://"
                     + self.host.encode()),
                ])
            await send(message)

        await self.app(scope, receive, secured)


def make_app(supervisor, port, token, launchers):
    app = FastAPI(openapi_url=None)
    browser_token = secrets.token_hex(32)
    app.add_middleware(LocalAccess, port=port, token=token, browser_token=browser_token)
    add_dashboard(app, supervisor, browser_token, launchers)
    discovery = Discovery(launchers.programs, node=launchers.node)
    data = supervisor.data

    @app.exception_handler(Refused)
    async def refused(request, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    async def unavailable(request, exc):
        return JSONResponse({"detail": "Process or storage unavailable"}, 503)

    for error in (OSError, sqlite3.Error, psutil.Error):
        app.add_exception_handler(error, unavailable)

    @app.get("/api/alert-rules")
    def get_rules(session_id: int | None = Query(None, gt=0, le=2**63 - 1)):
        with database(data) as db:
            if session_id is not None and not db.execute("SELECT 1 FROM sessions WHERE id=?", (session_id,)).fetchone():
                raise HTTPException(404, "Session not found")
            return alert_rules.report(db, session_id)

    @app.post("/api/alert-rules")
    def save_rules(body: AlertUpdate):
        try:
            settings = alert_rules.parse(body.settings)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        with database(data) as db:
            alert_rules.update(db, body.revision, settings)
            return alert_rules.report(db)

    @app.get("/api/processes")
    def processes():
        with supervisor.lock:
            controlled = {job.process.pid for job in supervisor.jobs.values() if job.process}
        return discovery.scan(controlled)

    @app.get("/api/sessions")
    def sessions(after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500),
                 before: int | None = Query(None, ge=1)):
        supervisor.reconcile()
        return session_rows(data, after=after, limit=limit, before=before)

    @app.get("/api/sessions/{number}")
    def session(number: int):
        rows = session_rows(data, number)
        if not rows:
            raise HTTPException(404, "Session not found")
        return rows[0]

    @app.post("/api/sessions", status_code=201)
    def start(body: Launch):
        if (not os.path.isabs(body.workspace) or not body.argv[0]
                or any("\0" in arg for arg in [body.workspace, *body.argv])):
            raise Refused("Expected an absolute workspace and a valid argument array")
        return session(supervisor.start(body.workspace, body.argv, capture_output=body.capture_output))

    @app.websocket("/api/sessions/{number}/output")
    async def output(ws: WebSocket, number: int):
        await ws.accept(subprotocol="agentlens" if "agentlens" in ws.scope["subprotocols"] else None)
        try:
            buffer = await run_in_threadpool(supervisor.output, number)
            if buffer is None:
                await ws.send_json({"available": False})
                await ws.close()
                return
            revision = -1
            while True:
                snapshot = buffer.snapshot(revision)
                if snapshot:
                    await ws.send_json({"available": True, **snapshot})
                    if snapshot["closed"]:
                        await ws.close()
                        return
                    revision = snapshot["revision"]
                try:
                    if (await asyncio.wait_for(ws.receive(), timeout=0.25))["type"] == "websocket.disconnect":
                        return
                except TimeoutError:
                    pass
        except WebSocketDisconnect:
            pass

    @app.post("/api/sessions/{number}/pause")
    def pause(number: int):
        supervisor.pause(number)
        return session(number)

    @app.post("/api/sessions/{number}/resume")
    def resume(number: int):
        supervisor.resume(number)
        return session(number)

    @app.post("/api/sessions/{number}/stop")
    def stop(number: int, force: bool = False):
        supervisor.stop(number, force)
        return session(number)

    @app.get("/api/events")
    def events(session_id: int | None = None, after: int = Query(0, ge=0),
               limit: int = Query(100, ge=1, le=500),
               before: int | None = Query(None, ge=1), files: bool = False, tools: bool = False,
               alerts: bool = False):
        if sum((files, tools, alerts)) > 1:
            raise HTTPException(422, "Choose one event filter")
        return event_rows(data, session_id, after, limit, before, files, tools, alerts)

    @app.websocket("/api/events")
    async def stream(ws: WebSocket, session_id: int | None = None, after: int = 0):
        await ws.accept(subprotocol="agentlens" if "agentlens" in ws.scope["subprotocols"] else None)
        try:
            while True:
                batch = await run_in_threadpool(event_rows, data, session_id, after, 100)
                for event in batch:
                    await ws.send_json(event)
                    after = event["id"]
                if not batch:
                    try:
                        message = await asyncio.wait_for(ws.receive(), timeout=0.25)
                        if message["type"] == "websocket.disconnect":
                            return
                    except TimeoutError:
                        pass
        except WebSocketDisconnect:
            return

    return app


def serve(data, port, workspaces=(), overrides=(), *, match_node_scripts=False, on_ready=None):
    import uvicorn

    if not 1 <= port <= 65535:
        raise Refused("Port must be between 1 and 65535")
    if on_ready and (not (STATIC / "index.html").is_file() or not (STATIC / "assets").is_dir()):
        raise Refused(BUILD_HINT)
    with ExitStack() as stack:
        launchers = Launchers(data, stack, workspaces, overrides, match_node_scripts=match_node_scripts)
        supervisor = stack.enter_context(Supervisor(data))
        token = secrets.token_hex(32)
        credentials = supervisor.data / "service.token"
        endpoint = supervisor.data / "service.port"
        # Clear remnants from a crash only after acquiring the service lock.
        for path in (credentials, endpoint):
            path.unlink(missing_ok=True)
            stack.callback(path.unlink, missing_ok=True)

        app = make_app(supervisor, port, token, launchers)

        class LocalServer(uvicorn.Server):
            async def startup(self, sockets=None):
                try:
                    await super().startup(sockets=sockets)
                except SystemExit as exc:
                    if not on_ready or not exc.code:
                        raise
                    raise Refused(f"Cannot start the dashboard on port {port}. "
                                  "If it is busy, specify a free --port before start.") from None
                if not self.started:
                    return
                # Publish credentials and open the browser only after a successful bind.
                fd = os.open(credentials, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w") as stream:
                    stream.write(token)
                with endpoint.open("x") as stream:
                    stream.write(str(port))
                if on_ready:
                    on_ready(app.state.dashboard_link()["ticket"])

            async def shutdown(self, sockets=None):
                endpoint.unlink(missing_ok=True)
                credentials.unlink(missing_ok=True)
                await super().shutdown(sockets=sockets)

        # Only the opt-in Compose override publishes a port, on host loopback.
        published = (os.path.isfile("/.dockerenv")
                     and os.getenv("AGENTLENS_CONTAINER_PORT") == str(port))
        host = "0.0.0.0" if published else "127.0.0.1"
        config = uvicorn.Config(app, host=host, port=port, access_log=False, proxy_headers=False)
        LocalServer(config).run()
