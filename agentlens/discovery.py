"""On-demand read-only sampling of known local CLI processes."""

import os
import threading
import time
from pathlib import Path

import psutil

from .launchers import PROFILES
from .processes import start_ticks


class Discovery:
    def __init__(self, programs):
        self.binaries = {(p.identity.st_dev, p.identity.st_ino): key for key, p in programs.items()}
        self.lock = threading.Lock()
        self.previous = {}

    def identify(self, pid):
        # Do not read command lines, environment variables or working directories.
        root = Path("/proc") / str(pid)
        try:
            binary = (root / "exe").stat()
            key = self.binaries.get((binary.st_dev, binary.st_ino))
            if key:
                return key, "executable"
        except (FileNotFoundError, PermissionError):
            pass
        name = (root / "comm").read_text(errors="replace").strip()
        if name in PROFILES:
            return name, "name"
        return None

    def scan(self, controlled):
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
