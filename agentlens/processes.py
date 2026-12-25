"""Linux process tracking for non-interactive sessions."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psutil

from .workspace import Refused

# If the supervisor dies before committing the PID and birth time, EOF cancels
# the launch. exec keeps both identities and the new session leader unchanged.
_GATE = """
import os, sys
if os.read(0, 1) != b'1':
    sys.exit(125)
os.execvp(sys.argv[1], sys.argv[1:])
"""


def launch(root, argv, *, capture_output=False):
    destination = subprocess.PIPE if capture_output else subprocess.DEVNULL
    return subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", _GATE, *argv],
        cwd=f"/proc/self/fd/{root}", start_new_session=True,
        stdin=subprocess.PIPE, stdout=destination, stderr=destination,
    )


def start_ticks(pid):
    """Linux /proc stat field 22, after the possibly space-containing command."""
    fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b") ", 1)[-1].split()
    return int(fields[19])


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def members(pid, birth, identity=None):
    """Find living members of the original OS session, including orphaned children."""
    if pid is None:
        return []
    if identity and identity[0] != boot_id():
        return []
    found = []
    for candidate in psutil.pids():
        try:
            if os.getsid(candidate) != pid:
                continue
            process = psutil.Process(candidate)
            # Older sessions only have an epoch timestamp. New sessions compare
            # kernel ticks so clock corrections cannot invalidate a live PID.
            started = start_ticks(candidate) if identity else process.create_time()
            leader_start = identity[1] if identity else birth
            if candidate == pid and started != leader_start:
                raise Refused("Process identity changed")
            if started >= leader_start and process.status() != psutil.STATUS_ZOMBIE:
                found.append(process)
        except (FileNotFoundError, ProcessLookupError, psutil.NoSuchProcess):
            continue
    return found


def send_stop(processes, pid, force):
    if not processes:
        raise Refused("No verified running processes")
    for process in processes:
        try:
            identity = psutil.Process(process.pid)
            if (identity != process
                    or os.getsid(process.pid) != pid or not process.is_running()):
                raise Refused("Process identity changed")
            process.send_signal(signal.SIGKILL if force else signal.SIGTERM)
        except (ProcessLookupError, psutil.NoSuchProcess):
            continue


class Sampler:
    def __init__(self):
        self.last = {}
        self.at = time.monotonic()

    def sample(self, processes, leader):
        now = time.monotonic()
        usage, rss, delta, error = {}, 0, 0, None
        for process in processes:
            try:
                key = process
                times = process.cpu_times()
                usage[key] = times.user + times.system
                rss += process.memory_info().rss
                delta += max(0, usage[key] - self.last.get(key, usage[key]))
            except psutil.Error:
                error = f"Could not sample PID {process.pid}"
        cpu = round(100 * delta / (now - self.at), 2) if self.last and now > self.at else None
        self.last, self.at = usage, now
        return dict(cpu_percent=cpu, rss_bytes=rss, sample_error=error,
                    children=sum(p.pid != leader for p in processes))
