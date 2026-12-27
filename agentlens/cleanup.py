"""Store-wide usage and explicit, revalidated release of local checkpoint data."""

import fcntl
import hashlib
import json
import os
import re
import stat
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .activity import record
from .storage import BUDGET, RELEASE_SCHEMA, database, prepare_data
from .workspace import DIR_FLAGS, MAX_BYTES, Refused, read_file, stamp


@dataclass(frozen=True)
class Plan:
    session: int | None
    summary: dict
    fingerprint: bytes
    deadline: float


@contextmanager
def locked(data, *, write=False):
    data = Path(data).expanduser().resolve()
    prepare_data(data, create=False)
    filename = data / "history.sqlite3"
    if filename.is_symlink() or not filename.is_file() or not filename.stat().st_size:
        raise Refused("No local history database. Check the data directory.")
    lock = os.open(data, DIR_FLAGS)
    try:
        # Same directory lock as open_store. A scan writes blobs before committing its manifest.
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Refused("Storage is busy. Retry when the current operation finishes.") from exc
        directory = os.open("blobs", DIR_FLAGS, dir_fd=lock)
        try:
            with database(data) as db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db, directory
        finally:
            os.close(directory)
    finally:
        os.close(lock)


def has_releases(db):
    # Older stores remain readable without a schema update during a preview.
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='released_checkpoints'").fetchone()


def usage(data):
    with locked(data) as (db, directory):
        entries = os.listdir(directory)
        used = sum(os.stat(name, dir_fd=directory, follow_symlinks=False).st_size for name in entries)
        points = db.execute("SELECT COUNT(*) FROM checkpoints").fetchone()[0]
        released = db.execute("SELECT COUNT(*) FROM released_checkpoints").fetchone()[0] if has_releases(db) else 0
        active = db.execute("SELECT COUNT(*) FROM sessions WHERE ended IS NULL").fetchone()[0]
        return {"used_bytes": used, "budget_bytes": BUDGET, "entries": len(entries),
                "database_bytes": db.execute("PRAGMA page_count").fetchone()[0]
                * db.execute("PRAGMA page_size").fetchone()[0],
                "checkpoints": points - released, "released": released, "active": active}


def selection(db, session):
    if session is None:
        return None, set()
    row = db.execute("SELECT root,workspace FROM sessions WHERE id=? AND ended IS NOT NULL",
                     (session,)).fetchone()
    if not row:
        raise Refused("Choose a completed session")
    # Only the publishing session owns these checkpoints. Keep manual snapshots and
    # both sides of every recovery, including interrupted and unattempted operations.
    ids = db.execute("""
        SELECT after_id FROM events JOIN checkpoints ON checkpoints.id=after_id
        WHERE session_id=? AND kind IN ('baseline','observed','final')
            AND workspace=? AND manifest!='null'
        EXCEPT SELECT prior_id FROM recoveries
        EXCEPT SELECT target_id FROM recoveries
        EXCEPT SELECT before_id FROM events WHERE session_id!=?
        EXCEPT SELECT after_id FROM events WHERE session_id!=?
        EXCEPT SELECT baseline FROM sessions WHERE id!=?
        EXCEPT SELECT latest FROM sessions WHERE id!=?
        EXCEPT SELECT final FROM sessions WHERE id!=?
    """, (session, row[1], session, session, session, session, session))
    return row[0], {item[0] for item in ids}


def unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Duplicate manifest field")
    return fields


def inspect(db, directory, session):
    if db.execute("SELECT 1 FROM sessions WHERE ended IS NULL LIMIT 1").fetchone():
        raise Refused("Finish all active or unverified sessions before cleanup")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise Refused("Broken history references. Check the store before cleanup.")
    root, selected = selection(db, session)
    fingerprint = hashlib.sha256()
    info = os.fstat(directory)
    fingerprint.update(repr((info.st_dev, info.st_ino, root)).encode())
    retained, sizes = set(), {}
    released = set()
    if has_releases(db):
        released = {r[0] for r in db.execute("SELECT checkpoint_id FROM released_checkpoints")}
    for number, raw in db.execute("SELECT id,manifest FROM checkpoints ORDER BY id"):
        if number in released and raw == "null":
            continue
        if number in selected:
            fingerprint.update(f"{number}:{raw}".encode())
        try:
            files = json.loads(raw, object_pairs_hook=unique_fields)
            if not isinstance(files, dict) or number in released:
                raise ValueError
            for version in files.values():
                name, size, mode = version["digest"], version["size"], version["mode"]
                if (len(version) != 3 or type(mode) is not int or not 0 <= mode <= 0o777
                        or not re.fullmatch("[0-9a-f]{64}", name) or type(size) is not int
                        or not 0 <= size <= MAX_BYTES or sizes.setdefault(name, size) != size):
                    raise ValueError
                if number not in selected:
                    retained.add(name)
        except (ValueError, KeyError, TypeError) as exc:
            raise Refused(f"Invalid manifest at checkpoint {number}. Cleanup cancelled.") from exc

    targets = {}
    ignored = total = 0
    for name in sorted(os.listdir(directory)):
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        valid = (re.fullmatch("[0-9a-f]{64}", name) and stat.S_ISREG(info.st_mode)
                 and info.st_nlink == 1 and info.st_size <= MAX_BYTES)
        size = sizes.pop(name, None)
        if size is not None and (not valid or info.st_size != size):
            raise Refused("A referenced file is unsafe or has the wrong size. Check the store.")
        if not valid:
            ignored += 1
        elif name not in retained and (session is None or size is not None):
            targets[name] = stamp(info)
            total += info.st_size
            fingerprint.update(repr((name, targets[name])).encode())
    if sizes:
        raise Refused("Missing referenced content. Check the store before cleanup.")
    summary = {"session_id": session, "root": root, "checkpoints": sorted(selected),
               "blobs": len(targets), "bytes": total, "ignored": ignored}
    return summary, fingerprint.digest(), targets


def preview(data, session=None):
    with locked(data) as (db, directory):
        summary, fingerprint, _ = inspect(db, directory, session)
        return Plan(session, summary, fingerprint, time.monotonic() + 120)


def execute(data, plan):
    with locked(data, write=True) as (db, directory):
        if time.monotonic() >= plan.deadline:
            raise Refused("Cleanup preview expired. Preview again.")
        summary, fingerprint, targets = inspect(db, directory, plan.session)
        if fingerprint != plan.fingerprint or summary != plan.summary:
            raise Refused("Storage changed. Preview cleanup again.")
        for name, expected in targets.items():
            version, _, current = read_file(directory, name)
            if current != expected or version.digest != name:
                raise Refused("Content changed or failed verification. Cleanup cancelled.")
        points = summary["checkpoints"]
        if points:
            # Keep stable IDs and file events. A released manifest must never read as
            # an empty workspace, even in an older installation.
            db.execute(RELEASE_SCHEMA)
            db.executemany("INSERT INTO released_checkpoints(checkpoint_id) VALUES(?)",
                           [(number,) for number in points])
            db.executemany("UPDATE checkpoints SET manifest='null' WHERE id=?",
                           [(number,) for number in points])
            record(db, plan.session, "released", detail=f"{len(points)} checkpoints released")
        # Commit before unlink. After interruption only unreferenced blobs can remain.
        db.commit()
        try:
            for name, expected in targets.items():
                if stamp(os.stat(name, dir_fd=directory, follow_symlinks=False)) != expected:
                    raise Refused("Content changed")
                os.unlink(name, dir_fd=directory)
            if targets:
                os.fsync(directory)
        except (OSError, Refused) as exc:
            raise Refused("Cleanup incomplete after commit. Preview unused content again.") from exc
        return summary
