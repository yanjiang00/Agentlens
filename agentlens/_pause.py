"""Linux pidfd operations and the lifetime guard for one paused session."""

import ctypes
import os
import signal
import sys


def _libc(name, *args):
    # Some Python distributions omit the pidfd wrappers even on recent Linux.
    fn = getattr(ctypes.CDLL(None, use_errno=True), name, None)
    if fn is None:
        raise OSError("pidfd support unavailable")
    result = fn(*args)
    if result == -1:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))
    return result


def open_pid(pid):
    if hasattr(os, "pidfd_open"):
        return os.pidfd_open(pid)
    return _libc("pidfd_open", pid, 0)


def send(fd, sig):
    if hasattr(signal, "pidfd_send_signal"):
        signal.pidfd_send_signal(fd, sig)
    else:
        _libc("pidfd_send_signal", fd, sig, None, 0)


def resume(handles):
    failed = False
    for fd in handles:
        try:
            send(fd, signal.SIGCONT)
        except ProcessLookupError:
            pass
        except OSError:
            failed = True
    if failed:
        raise OSError("Could not resume all paused processes")


def guard(handles):
    # Descriptors are inherited from the supervisor. EOF also works if it crashes.
    stopped = []
    try:
        for fd in handles:
            send(fd, signal.SIGSTOP)
            stopped.append(fd)
        os.write(1, b"1")
        os.read(0, 1)
    finally:
        resume(stopped)


if __name__ == "__main__":
    guard([int(value) for value in sys.argv[1:]])
