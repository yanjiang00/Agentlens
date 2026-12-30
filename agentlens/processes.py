"""Process tracking for non-interactive POSIX sessions."""

import os
import select
import signal
import subprocess
import sys
import time
from functools import cache
from pathlib import Path
from uuid import UUID

import psutil

from . import _pause, platforms
from .workspace import Refused

# If the supervisor dies before committing the PID and birth time, EOF cancels
# the launch. exec keeps both identities and the new session leader unchanged.
_GATE = """
import os, sys
root = int(sys.argv[1])
os.fchdir(root)
os.close(root)
if os.read(0, 1) != b'1':
    sys.exit(125)
os.execvp(sys.argv[2], sys.argv[2:])
"""


def launch(root, argv, *, capture_output=False):
    destination = subprocess.PIPE if capture_output else subprocess.DEVNULL
    return subprocess.Popen(
        [sys.executable, "-I", "-S", "-c", _GATE, str(root), *argv],
        pass_fds=(root,), start_new_session=True,
        stdin=subprocess.PIPE, stdout=destination, stderr=destination,
    )


def start_ticks(pid):
    """Birth time in macOS microseconds or Linux /proc stat field 22."""
    if platforms.MACOS:
        return round(psutil.Process(pid).create_time() * 1_000_000)
    fields = Path(f"/proc/{pid}/stat").read_bytes().rsplit(b") ", 1)[-1].split()
    return int(fields[19])


@cache
def _mac_boot_id():
    # A reboot always ends the service. Avoid spawning sysctl on every sample.
    try:
        value = subprocess.check_output(
            ["/usr/sbin/sysctl", "-n", "kern.bootsessionuuid"], timeout=5, text=True,
        )
        return "darwin:" + str(UUID(value.strip()))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise Refused("Could not verify the macOS boot session") from exc


def boot_id():
    if platforms.MACOS:
        return _mac_boot_id()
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
            # Older sessions only have an epoch timestamp.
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


class Pause:
    """Keep handles for the verified session members until they are resumed."""

    def __init__(self, pid, birth, identity):
        self.handles = {}
        self.guard = None
        group = members(pid, birth, identity)
        if not identity or not any(p.pid == pid for p in group):
            raise Refused("Pause requires a verified live session leader")
        try:
            for process in group:
                fd = _pause.open_pid(process.pid)
                self.handles[process.pid] = fd
                ticks = start_ticks(process.pid)
                if (process != psutil.Process(process.pid) or not process.is_running()
                        or os.getsid(process.pid) != pid or ticks < identity[1]
                        or (process.pid == pid and ticks != identity[1])):
                    raise Refused("Process identity changed")
                if process.status() in (psutil.STATUS_STOPPED, psutil.STATUS_TRACING_STOP):
                    raise Refused("A session process is already stopped outside AgentLens")
            handles = list(self.handles.values())
            self.guard = subprocess.Popen(
                [sys.executable, "-I", "-S", _pause.__file__, *map(str, handles)],
                pass_fds=handles, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
            ready = select.poll()
            ready.register(self.guard.stdout, select.POLLIN)
            if not ready.poll(2000) or self.guard.stdout.read(1) != b"1":
                raise Refused("Pause unavailable. Check Linux pidfd and signal permissions")
            deadline = time.monotonic() + 1
            while not self.verified(members(pid, birth, identity)):
                if time.monotonic() >= deadline:
                    raise Refused("Could not verify a stable paused session")
                time.sleep(.02)
        except BaseException:
            self.release()
            raise

    def verified(self, group):
        try:
            return (self.guard.poll() is None and self.handles.keys() == {p.pid for p in group}
                    and all(p.status() == psutil.STATUS_STOPPED for p in group))
        except psutil.NoSuchProcess:
            return False

    def release(self):
        try:
            if self.guard:
                self.guard.stdin.close()
                self.guard.stdout.close()
                try:
                    self.guard.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    self.guard.kill()
                    self.guard.wait()
                if self.guard.returncode:
                    _pause.resume(self.handles.values())
        finally:
            for fd in self.handles.values():
                os.close(fd)
            self.handles.clear()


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
