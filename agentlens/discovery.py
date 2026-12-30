"""On-demand read-only sampling of known local CLI processes."""

import os
import threading
import time
from pathlib import Path

import psutil

from . import platforms
from .launchers import PROFILES
from .processes import start_ticks
from .workspace import Refused


def match_field(stream, choices):
    """Compare one NUL-terminated field without buffering subsequent arguments."""
    for offset in range(4096):
        byte = stream.read(1)
        if not byte:
            return None
        if byte == b"\0":
            return next((value for value in choices if len(value) == offset), None)
        choices = [value for value in choices if value[offset:offset + 1] == byte]
        if not choices:
            return None
    return None


class NodeScripts:
    """Compare only known launch paths. Never look up a path supplied by a process."""

    def __init__(self, node, programs):
        self.node = node
        self.runtime_names = {b"node", b"nodejs", os.fsencode(node.entry), os.fsencode(node.path)}
        self.entries = {}
        for key, program in programs.items():
            if not program.node_script:
                continue
            for path in {program.entry, program.path}:
                name = os.fsencode(path)
                # Multiple profiles can point to the same entry point.
                self.entries[name] = (key, program, path) if name not in self.entries else None

    def identify(self, root, binary):
        if not self.entries or not os.path.samestat(binary, self.node.identity):
            return None
        try:
            self.node.check()
            with (root / "cmdline").open("rb", buffering=0) as stream:
                if not match_field(stream, self.runtime_names):
                    return None
                entry = self.entries.get(match_field(stream, self.entries))
            if not entry:
                return None
            key, program, path = entry
            program.check()
            if os.path.samestat(path.stat(), program.identity):
                return key, "script"
        except (OSError, Refused):
            pass
        return None


class Discovery:
    def __init__(self, programs, *, node=None):
        self.binaries = {(p.identity.st_dev, p.identity.st_ino): key for key, p in programs.items()}
        self.scripts = NodeScripts(node, programs) if node else None
        self.lock = threading.Lock()
        self.previous = {}

    def identify(self, pid):
        root = Path("/proc") / str(pid)
        try:
            binary = (root / "exe").stat()
            key = self.binaries.get((binary.st_dev, binary.st_ino))
            if key:
                return key, "executable"
            if self.scripts:
                match = self.scripts.identify(root, binary)
                if match:
                    return match
        except (FileNotFoundError, PermissionError):
            pass
        name = (root / "comm").read_text(errors="replace").strip()
        if name in PROFILES:
            return name, "name"
        return None

    def scan(self, controlled):
        if not platforms.LINUX:
            raise Refused("External process discovery is only available on Linux")
        with self.lock:
            rows, samples = [], {}
            for pid in psutil.pids():
                try:
                    process = psutil.Process(pid)
                    if process.uids().effective != os.geteuid() or os.getsid(pid) in controlled:
                        continue
                    identity = (pid, start_ticks(pid))
                    match = self.identify(pid)
                    if not match or process.status() == psutil.STATUS_ZOMBIE:
                        continue
                    key, evidence = match
                    now = time.monotonic()
                    times = process.cpu_times()
                    total = times.user + times.system
                    rss = process.memory_info().rss
                    state = process.status()
                    if not process.is_running() or start_ticks(pid) != identity[1]:
                        continue
                    cpu = None
                    samples[identity] = (now, total)
                    if identity in self.previous:
                        last, used = self.previous[identity]
                        if now - last >= .25:
                            cpu = round(100 * max(0, total - used) / (now - last), 2)
                        else:
                            samples[identity] = (last, used)
                    rows.append({"name": PROFILES[key][0], "pid": pid, "match": evidence,
                                 "status": state, "rss_bytes": rss, "cpu_percent": cpu})
                except (OSError, psutil.Error):
                    continue
            self.previous = samples
            return rows
