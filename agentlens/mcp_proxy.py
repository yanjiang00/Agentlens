"""Observe a single local MCP stdio connection without changing its messages."""

import json
import os
import queue
import re
import select
import selectors
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager

import psutil

from . import processes
from .storage import prepare_data
from .workspace import Refused


MAX_FRAME = 8 * 1024 * 1024
MAX_PENDING = 1024
NAME = re.compile(r"[a-zA-Z0-9_.-]{1,128}")
IO_ERRORS = (OSError, sqlite3.Error, psutil.Error, Refused)


def warn(text):
    print("AgentLens proxy - " + text, file=sys.stderr, flush=True)


def session_for_proxy(db):
    """Match the closest live launcher, even when the SDK creates a new OS session."""
    active = {pid: (number, ticks) for pid, number, ticks in db.execute(
        "SELECT s.pid, s.id, p.start_ticks FROM sessions s JOIN process_identities p ON s.id=p.session_id "
        "WHERE s.ended IS NULL AND s.state IN ('running','paused','stopping') AND p.boot_id=? "
        "AND s.pid IS NOT NULL", (processes.boot_id(),),
    )}
    process = psutil.Process()
    for parent in [process, *process.parents()]:
        if parent.pid in active:
            number, ticks = active[parent.pid]
            if ticks == processes.start_ticks(parent.pid):
                return number
    return None


@contextmanager
def journal(data):
    """Only existing history is eligible. Keep database waits out of the byte relay."""
    number = None
    try:
        data = data.expanduser().resolve()
        prepare_data(data, create=False)
        path = data / "history.sqlite3"
        if path.is_file() and not path.is_symlink():
            uri = path.as_uri() + "?mode=rw"
            with closing(sqlite3.connect(uri, uri=True, timeout=.25)) as db:
                number = session_for_proxy(db)
    except IO_ERRORS:
        pass
    if number is None:
        warn("No matching controlled session. Forwarding without history.")
        yield lambda kind, detail: None
        return

    backlog = queue.Queue(maxsize=2048)
    failed = threading.Event()

    def write():
        try:
            with closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
                while (item := backlog.get()) is not None:
                    with db:
                        row = db.execute(
                            "INSERT INTO events(session_id,kind,detail) "
                            "SELECT id,?,? FROM sessions WHERE id=? AND ended IS NULL",
                            (*item, number),
                        )
                        if not row.rowcount:
                            failed.set()
                            return
        except sqlite3.Error:
            failed.set()

    def emit(kind, detail):
        if not failed.is_set():
            try:
                backlog.put_nowait((kind, detail))
            except queue.Full:
                failed.set()

    writer = threading.Thread(target=write, name="mcp-history", daemon=True)
    writer.start()
    try:
        yield emit
    finally:
        try:
            backlog.put(None, timeout=.2)
        except queue.Full:
            failed.set()
        writer.join(timeout=1.5)
        if failed.is_set() or writer.is_alive():
            warn("History incomplete. Some events could not be saved.")


class Calls:
    def __init__(self, emit, label, timeout):
        self.emit = emit
        self.label = label
        self.timeout = timeout
        self.pending = {}

    def finish(self, key, status, now):
        if key in self.pending:
            name, started = self.pending.pop(key)
            self.emit("mcp_call", json.dumps({
                "server": self.label, "tool": name, "status": status,
                "duration_ms": round((now - started) * 1000),
            }))

    def observe(self, message, client):
        method = message.get("method")
        params = message.get("params")
        params = params if isinstance(params, dict) else {}
        key = message.get("id")
        now = time.monotonic()
        if client and method == "notifications/cancelled":
            key = params.get("requestId")
            if type(key) in (str, int):
                self.finish(key, "cancel_requested", now)
        elif client and method == "tools/call" and type(key) in (str, int):
            if len(str(key)) > 256 or len(self.pending) >= MAX_PENDING or key in self.pending:
                raise Refused("Exceeded tracking limits or duplicate in-flight request ID")
            name = params.get("name")
            if not isinstance(name, str) or not NAME.fullmatch(name):
                name = "[unrecognized]"
            self.pending[key] = (name, now)
        elif not client and method is None and type(key) in (str, int):
            result = message.get("result")
            if "error" in message:
                status = "rpc_error"
            elif not isinstance(result, dict):
                status = "invalid_result"
            elif result.get("isError") is True:
                status = "tool_error"
            elif isinstance(result.get("task"), dict):
                status = "task_accepted"
            elif not isinstance(result.get("content"), list):
                status = "invalid_result"
            else:
                status = "success"
            self.finish(key, status, now)

    def expire(self, closing=False):
        now = time.monotonic()
        for key, (_, start) in list(self.pending.items()):
            if closing or now - start >= self.timeout:
                self.finish(key, "interrupted" if closing else "timeout", now)


class Direction:
    """One bounded newline framer per direction. Forward original bytes, including CRLF."""

    def __init__(self, source, target, client):
        self.source = source
        self.target = target
        self.client = client
        self.fragment = bytearray()
        self.outgoing = bytearray()
        self.eof = False

    def read(self, calls):
        block = os.read(self.source, 65536)
        if not block:
            self.eof = True
            if self.fragment:
                raise Refused("Incomplete MCP frame")
            return
        for part in block.splitlines(keepends=True):
            self.fragment.extend(part)
            if len(self.fragment) > MAX_FRAME:
                raise Refused("MCP frame exceeds 8 MiB")
            if not part.endswith(b"\n"):
                continue
            try:
                msg = json.loads(self.fragment.decode("utf-8"))
            except (ValueError, RecursionError):
                raise Refused("Invalid MCP stdio frame") from None
            if (not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0"
                    or not (isinstance(msg.get("method"), str)
                            or ("id" in msg and ("error" in msg or "result" in msg)))):
                raise Refused("Expected a JSON-RPC 2.0 message")
            calls.observe(msg, self.client)
            self.outgoing.extend(self.fragment)
            self.fragment.clear()

    def ready(self, selector):
        if self.outgoing:
            selector.register(self.target, selectors.EVENT_WRITE, self)
        elif not self.eof:
            selector.register(self.source, selectors.EVENT_READ, self)


def relay(server, calls, stopping):
    incoming = Direction(sys.stdin.fileno(), server.stdin.fileno(), True)
    outgoing = Direction(server.stdout.fileno(), sys.stdout.fileno(), False)
    deadline = None
    while not stopping.is_set() and not outgoing.eof:
        calls.expire()
        if incoming.eof or server.poll() is not None:
            if deadline is None:
                deadline = time.monotonic() + 2
            elif time.monotonic() >= deadline:
                raise Refused("MCP shutdown timed out")
        with selectors.PollSelector() as selector:
            if server.returncode is None:
                incoming.ready(selector)
            outgoing.ready(selector)
            for key, mask in selector.select(.1):
                direction = key.data
                if mask & selectors.EVENT_WRITE:
                    # Writes up to PIPE_BUF cannot block on a writable pipe.
                    n = os.write(key.fd, direction.outgoing[:select.PIPE_BUF])
                    del direction.outgoing[:n]
                else:
                    direction.read(calls)
                    if incoming.eof and not server.stdin.closed:
                        server.stdin.close()


def run_proxy(data, label, timeout, argv):
    if not argv or not argv[0]:
        raise Refused("Expected proxy -- PROGRAM [ARG ...]")
    if not NAME.fullmatch(label) or not 1 <= timeout <= 86400:
        raise Refused("Use a short public label and a timeout of 1–86400 seconds")
    stopping = threading.Event()
    with journal(data) as emit:
        calls = Calls(emit, label, timeout)
        try:
            server = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
        except OSError:
            emit("mcp_transport_error", label)
            warn("Could not start the MCP server. Check the executable and permissions.")
            return 1
        emit("mcp_connected", label)
        previous = signal.signal(signal.SIGTERM, lambda *_: stopping.set())
        try:
            try:
                relay(server, calls, stopping)
            finally:
                calls.expire(closing=True)
                server.stdin.close()
                server.stdout.close()
                if stopping.is_set():
                    server.terminate()
                try:
                    code = server.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    server.kill()
                    code = server.wait()
            emit("mcp_closed" if code == 0 else "mcp_transport_error", label)
            return code if code >= 0 else 128 - code
        except (OSError, Refused, KeyboardInterrupt):
            emit("mcp_transport_error", label)
            warn("MCP transport interrupted. Check the server command and stdio framing.")
            return 1
        finally:
            signal.signal(signal.SIGTERM, previous)
