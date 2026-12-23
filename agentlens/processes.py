"""Linux process tracking for non-interactive sessions."""

import os
import signal
import subprocess
import sys
import time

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


def launch(root, argv):
    return subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", _GATE, *argv],
        cwd=f"/proc/self/fd/{root}", start_new_session=True,
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )


def members(pid, birth):
    """Find living members of the original OS session, including orphaned children."""
    if pid is None:
        return []
    found = []
    for candidate in psutil.pids():
        try:
            if os.getsid(candidate) != pid:
                continue
            process = psutil.Process(candidate)
            if candidate == pid and process.create_time() != birth:
                raise Refused("Process identity changed")
            if process.create_time() >= birth and process.status() != psutil.STATUS_ZOMBIE:
                found.append(process)
        except (ProcessLookupError, psutil.NoSuchProcess):
            continue
    return found


def send_stop(processes, pid, force):
    if not processes:
        raise Refused("No verified running processes")
    for process in processes:
        try:
            identity = psutil.Process(process.pid)
            if (identity.create_time() != process.create_time()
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
                key = (process.pid, process.create_time())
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
