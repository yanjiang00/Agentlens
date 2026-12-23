"""Loopback-only API for controlled sessions."""

import asyncio
import os
import secrets
import sqlite3

import psutil
from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers

from .activity import event_rows, session_rows
from .supervisor import Supervisor
from .workspace import Refused


class Launch(BaseModel):
    workspace: str
    argv: list[str] = Field(min_length=1)


class LocalAccess:
    def __init__(self, app, *, port, token):
        self.app = app
        self.host = f"127.0.0.1:{port}"
        self.auth = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] in ("http", "websocket"):
            headers = Headers(scope=scope)
            allowed = (
                headers.getlist("host") == [self.host]
                and headers.getlist("origin") in ([], ["http://" + self.host])
                and len(headers.getlist("authorization")) == 1
                and secrets.compare_digest(headers["authorization"].encode(), self.auth)
            )
            if not allowed:
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await JSONResponse({"detail": "Access denied"}, 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def make_app(supervisor, port, token):
    app = FastAPI(openapi_url=None)
    app.add_middleware(LocalAccess, port=port, token=token)
    data = supervisor.data

    @app.exception_handler(Refused)
    async def refused(request, exc):
        return JSONResponse({"detail": str(exc)}, 409)

    async def unavailable(request, exc):
        return JSONResponse({"detail": "Process or storage unavailable"}, 503)

    for error in (OSError, sqlite3.Error, psutil.Error):
        app.add_exception_handler(error, unavailable)

    @app.get("/api/sessions")
    def sessions(after: int = Query(0, ge=0), limit: int = Query(100, ge=1, le=500)):
        supervisor.reconcile()
        return session_rows(data, after=after, limit=limit)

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
        return session(supervisor.start(body.workspace, body.argv))

    @app.post("/api/sessions/{number}/stop")
    def stop(number: int, force: bool = False):
        supervisor.stop(number, force)
        return session(number)

    @app.get("/api/events")
    def events(session_id: int | None = None, after: int = Query(0, ge=0),
               limit: int = Query(100, ge=1, le=500)):
        return event_rows(data, session_id, after, limit)

    @app.websocket("/api/events")
    async def stream(ws: WebSocket, session_id: int | None = None, after: int = 0):
        await ws.accept()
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


def serve(data, port):
    import uvicorn

    if not 1 <= port <= 65535:
        raise Refused("Port must be between 1 and 65535")
    with Supervisor(data) as supervisor:
        token = secrets.token_hex(32)
        credentials = supervisor.data / "service.token"
        credentials.unlink(missing_ok=True)
        fd = os.open(credentials, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "w") as stream:
                stream.write(token)
            uvicorn.run(make_app(supervisor, port, token), host="127.0.0.1", port=port,
                        access_log=False, proxy_headers=False)
        finally:
            credentials.unlink(missing_ok=True)
