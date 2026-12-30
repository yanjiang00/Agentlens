"""Coordinate checkpoint creation, process supervision and service restarts."""

import fcntl
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path

import psutil
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from . import alert_rules, platforms, processes
from .activity import publish, record, session_rows, update
from .alerts import Detector
from .output import Output, RECENT_SESSIONS
from .storage import database, open_store, prepare_data
from .workspace import Refused

SCAN_INTERVAL = 5
STOP_GRACE = 3
POLL = 0.2
OBSERVATION_ERRORS = (OSError, Refused, sqlite3.Error)
LOG = logging.getLogger(__name__)


class Hints(FileSystemEventHandler):
    def __init__(self):
        self.dirty = threading.Event()
        self.lost = threading.Event()

    def on_any_event(self, event):
        # Our own scans generate open and close-without-write events.
        if event.event_type in {"created", "modified", "moved", "deleted", "closed", "attrib"}:
            self.dirty.set()

    def on_events_lost(self, event):
        self.lost.set()
        self.dirty.set()


def finish(db, number, state, code=None, detail=None):
    update(db, number, state=state, exit_code=code)
    db.execute("UPDATE sessions SET ended=CURRENT_TIMESTAMP WHERE id=?", (number,))
    record(db, number, state, detail=detail)


def warn(db, number, message):
    update(db, number, protection="degraded", detail=message)
    record(db, number, "degraded", detail=message)


class ServiceRunning(Refused):
    """Another supervisor holds the data directory lock."""


class Supervisor:
    def __init__(self, data):
        self.data = Path(data).expanduser().resolve()
        self.lock = threading.RLock()
        self.jobs = {}
        self.recent_output = {}
        self.closing = threading.Event()

    def __enter__(self):
        prepare_data(self.data)
        self.guard = os.open(self.data / "service.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            try:
                fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ServiceRunning("A service is already running for this data directory") from exc
            with database(self.data, initialize=True):
                pass
            self.reconcile()
            return self
        except BaseException:
            os.close(self.guard)
            raise

    def __exit__(self, *_):
        self.closing.set()
        with self.lock:
            threads = [job.thread for job in self.jobs.values()]
        for thread in threads:
            thread.join()
        self.recent_output.clear()
        os.close(self.guard)

    def reconcile(self):
        """Keep stale sessions locked while any original group members remain."""
        with self.lock:
            for row in session_rows(self.data, active=True, limit=-1):
                number = row["id"]
                if number in self.jobs:
                    continue
                with database(self.data) as db:
                    identity = db.execute(
                        "SELECT boot_id,start_ticks FROM process_identities WHERE session_id=?",
                        (number,),
                    ).fetchone()
                try:
                    alive = processes.members(row["pid"], row["birth"], identity)
                except (Refused, OSError, psutil.Error):
                    alive = True
                with database(self.data) as db:
                    if row["state"] != "unknown":
                        warn(db, number, "Observation interrupted. Check the workspace manually.")
                    if alive:
                        update(db, number, state="unknown")
                    else:
                        finish(db, number, "interrupted")

    def output(self, number):
        with self.lock:
            job = self.jobs.get(number)
            return job.output if job else self.recent_output.get(number)

    def start(self, workspace, argv, *, name=None, project=None, program=None, capture_output=False):
        self.reconcile()
        with open_store(workspace, self.data, wait=True) as (root, store):
            if project:
                project.check(store.root_path, root)
            store.require_idle()
            db = store.db
            with self.lock:
                if self.closing.is_set():
                    raise Refused("Service is shutting down")
                with db:
                    number = db.execute(
                        "INSERT INTO sessions(workspace,root,name) VALUES(?,?,?)",
                        (store.workspace, str(store.root_path), name or Path(argv[0]).name),
                    ).lastrowid
                    rules = alert_rules.capture(db, number)
                    record(db, number, "preparing")
                job = Job(self, number, store, rules)
                self.jobs[number] = job
                try:
                    job.start(root, store, argv, program, capture_output)
                except Exception:
                    job.cleanup()
                    self.jobs.pop(number, None)
                    with db:
                        warn(db, number, "Could not prepare or launch the command")
                        finish(db, number, "failed")
                    raise
            return number

    def controlled(self, number):
        job = self.jobs.get(number)
        if self.closing.is_set() or job is None or job.process is None or job.birth is None:
            raise Refused("No controlled process for this session")
        return job

    def pause(self, number):
        if not platforms.LINUX:
            raise Refused("Pause and resume are only available on Linux")
        with self.lock:
            job = self.controlled(number)
            if job.pause or job.stop_at or job.process.poll() is not None:
                raise Refused("Only a running session can be paused")
            try:
                job.pause = processes.Pause(job.process.pid, job.birth, job.identity)
            except (OSError, psutil.Error) as exc:
                raise Refused("Pause failed. Check process identity, permissions and Linux pidfd support") from exc
            try:
                with database(self.data) as db:
                    update(db, number, state="paused")
                    record(db, number, "paused")
            except BaseException:
                job.release_pause()
                raise

    def resume(self, number):
        if not platforms.LINUX:
            raise Refused("Pause and resume are only available on Linux")
        with self.lock:
            job = self.controlled(number)
            if not job.pause:
                raise Refused("Only a session paused by AgentLens can be resumed")
            job.release_pause()
            with database(self.data) as db:
                update(db, number, state="running")
                record(db, number, "resumed")

    def stop(self, number, force=False):
        with self.lock:
            job = self.controlled(number)
            if force and (not job.stop_at or time.monotonic() - job.stop_at < STOP_GRACE):
                raise Refused(f"Request a graceful stop and wait {STOP_GRACE} seconds first")
            pid = job.process.pid
            targets = processes.members(pid, job.birth, job.identity)
            processes.send_stop(targets, pid, force)
            # A stopped process cannot handle the pending SIGTERM until resumed.
            job.release_pause()
            job.stop_at = job.stop_at or time.monotonic()
            with database(self.data) as db:
                update(db, number, state="stopping")
                record(db, number, "force_requested" if force else "stop_requested")


class Job:
    def __init__(self, owner, number, store, rules):
        self.owner = owner
        self.data = owner.data
        self.number = number
        self.rules = rules
        self.path = store.root_path
        self.key = store.workspace
        self.hints = Hints()
        self.observer = Observer()
        self.thread = threading.Thread(target=self.monitor, name=f"session-{number}")
        self.process = self.birth = self.stop_at = None
        self.identity = None
        self.last_warning = None
        self.output = None
        self.pause = None

    def release_pause(self):
        if self.pause:
            try:
                self.pause.release()
            finally:
                self.pause = None

    def start(self, root, store, argv, program, capture_output):
        self.observer.schedule(self.hints, str(self.path), recursive=True)
        self.observer.start()
        self.previous = store.capture(
            root, publish=lambda db, cp: publish(db, self.number, None, cp, "baseline"),
        )
        if program:
            program.check()
        self.process = processes.launch(root, argv, capture_output=capture_output)
        if capture_output:
            self.output = Output()
            self.output.start(self.process)
        self.birth = psutil.Process(self.process.pid).create_time()
        self.identity = (processes.boot_id(), processes.start_ticks(self.process.pid))
        with store.db as db:
            db.execute("INSERT INTO process_identities(session_id,boot_id,start_ticks) VALUES(?,?,?)",
                       (self.number, *self.identity))
            update(db, self.number, state="running", pid=self.process.pid, birth=self.birth)
            record(db, self.number, "running")
        self.thread.start()
        # A thread-start failure must leave the gate closed. If the waiting
        # child has already exited, the monitor records its actual exit code.
        try:
            with self.process.stdin as gate:
                gate.write(b"1")
        except BrokenPipeError:
            pass

    def cleanup(self):
        if self.observer.is_alive():
            self.observer.stop()
            self.observer.join()
        if self.process and not self.thread.is_alive() and not self.process.stdin.closed:
            self.process.stdin.close()
            self.process.wait()
        if self.output:
            self.output.finish()

    def degrade(self, message):
        if self.last_warning != message:
            with database(self.data) as db:
                warn(db, self.number, message)
            self.last_warning = message

    def capture(self, final=False):
        for attempt in range(3):
            try:
                with open_store(self.path, self.data, wait=True) as (root, store):
                    if store.workspace != self.key:
                        raise Refused("Workspace directory changed")
                    stage = "final" if final else "observed"
                    self.previous = store.capture(
                        root, previous=None if final else self.previous,
                        publish=lambda db, cp: publish(db, self.number, self.previous, cp, stage),
                    )
                return
            except OBSERVATION_ERRORS as exc:
                if attempt < 2:
                    time.sleep(0.05)
                else:
                    self.degrade(f"Could not capture {self.path!s} ({exc})")

    def monitor(self):
        try:
            self.observe()
        except Exception:
            LOG.exception("Observation interrupted for session %s", self.number)
            with database(self.data) as db:
                warn(db, self.number, "Monitor interrupted. Verify the process and workspace.")
                update(db, self.number, state="unknown")
        finally:
            with self.owner.lock:
                try:
                    self.release_pause()
                except OSError:
                    LOG.exception("Could not release paused session %s", self.number)
            self.cleanup()
            with self.owner.lock:
                if self.output:
                    recent = self.owner.recent_output
                    recent[self.number] = self.output
                    if len(recent) > RECENT_SESSIONS:
                        recent.pop(next(iter(recent)))
                self.owner.jobs.pop(self.number, None)

    def observe(self):
        sampler = processes.Sampler()
        detector = Detector(self.number, self.rules)
        deadline = time.monotonic() + SCAN_INTERVAL
        leader = self.process.pid
        orphaned = False
        while not self.owner.closing.is_set():
            code = self.process.poll()
            pause = self.pause
            group = processes.members(leader, self.birth, self.identity)
            if pause:
                with self.owner.lock:
                    if self.pause is pause and not pause.verified(group):
                        self.release_pause()
                        with database(self.data) as db:
                            update(db, self.number, state="running")
                            record(db, self.number, "pause_interrupted",
                                   detail="The paused process set changed. Remaining members were released.")
            if code is not None and not group:
                break
            if code is not None and not orphaned:
                orphaned = True
                self.degrade("Leader exited with surviving processes. Waiting for descendants.")
            with database(self.data) as db:
                sample = sampler.sample(group, leader)
                update(db, self.number, exit_code=code, **sample)
                detector.check(db, None if self.pause or self.stop_at else sample)
            if self.hints.lost.is_set():
                self.degrade("File events lost. Reconciling by scan.")
                self.hints.lost.clear()
                self.hints.dirty.set()
            if not self.observer.is_alive() or not all(e.is_alive() for e in self.observer.emitters):
                self.degrade("File observer stopped. Using periodic scans.")
            if self.hints.dirty.is_set() or time.monotonic() >= deadline:
                self.hints.dirty.clear()
                self.capture()
                deadline = time.monotonic() + SCAN_INTERVAL
            self.owner.closing.wait(POLL)
        else:
            with database(self.data) as db:
                warn(db, self.number, "Service stopped during observation")
                update(db, self.number, state="unknown")
            return

        self.observer.stop()
        self.observer.join()
        if self.hints.lost.is_set():
            self.degrade("File events lost before final scan")
        if self.output:
            self.output.finish()
        self.capture(final=True)
        with self.owner.lock, database(self.data) as db:
            db.execute("BEGIN IMMEDIATE")
            detector.check(db)
            state = "exited" if code == 0 or self.stop_at else "failed"
            finish(db, self.number, state, code)
