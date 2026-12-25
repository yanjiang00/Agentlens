"""Drain non-interactive process pipes independently of dashboard readers."""

import codecs
import os
import re
import selectors
import threading
import time
from collections import deque


MAX_CHARS = 65536
MAX_CHUNKS = 512
RECENT_SESSIONS = 8

# Display plain text only. Never interpret terminal commands or embedded markup.
_COLOR = re.compile(r"\x1b\[[0-9;:]*m")
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")


class Output:
    def __init__(self):
        self.lock = threading.Lock()
        self.chunks = deque()
        self.size = self.revision = 0
        self.truncated = self.closed = self.interrupted = False
        self.stopping = threading.Event()
        self.thread = None

    def append(self, channel, text):
        text = _CONTROLS.sub("", _COLOR.sub("", text.replace("\r\n", "\n").replace("\r", "\n")))
        if not text:
            return
        with self.lock:
            self.chunks.append((channel, text))
            self.size += len(text)
            self.revision += 1
            while self.size > MAX_CHARS or len(self.chunks) > MAX_CHUNKS:
                self.truncated = True
                stream, head = self.chunks[0]
                excess = self.size - MAX_CHARS
                if len(self.chunks) <= MAX_CHUNKS and excess < len(head):
                    self.chunks[0] = (stream, head[excess:])
                    self.size = MAX_CHARS
                else:
                    self.chunks.popleft()
                    self.size -= len(head)

    def snapshot(self, previous=-1):
        with self.lock:
            if previous == self.revision:
                return None
            return {"revision": self.revision, "chunks": list(self.chunks),
                    "truncated": self.truncated, "closed": self.closed,
                    "interrupted": self.interrupted}

    def start(self, process):
        self.thread = threading.Thread(target=self.drain, args=(process,), name=f"output-{process.pid}")
        try:
            self.thread.start()
        except Exception:
            process.stdout.close()
            process.stderr.close()
            self.thread = None
            raise

    def finish(self):
        if self.thread:
            self.stopping.set()
            self.thread.join()
            self.thread = None

    def drain(self, process):
        interrupted = False
        try:
            with process.stdout, process.stderr, selectors.PollSelector() as selector:
                for channel, pipe in (("stdout", process.stdout), ("stderr", process.stderr)):
                    os.set_blocking(pipe.fileno(), False)
                    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
                    selector.register(pipe, selectors.EVENT_READ, (channel, decoder))
                deadline = None
                while selector.get_map():
                    # Escaped descendants may hold a write end indefinitely.
                    if self.stopping.is_set() and deadline is None:
                        deadline = time.monotonic() + 0.25
                    if deadline is not None and time.monotonic() >= deadline:
                        interrupted = True
                        break
                    for key, _ in selector.select(0.05):
                        channel, decoder = key.data
                        try:
                            data = os.read(key.fd, 16384)
                        except BlockingIOError:
                            continue
                        self.append(channel, decoder.decode(data, final=not data))
                        if not data:
                            selector.unregister(key.fileobj)
        except OSError:
            interrupted = True
        finally:
            with self.lock:
                self.interrupted = interrupted
                self.closed = True
                self.revision += 1
