"""Immutable file contents and SQLite checkpoint metadata."""

import fcntl
import json
import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from .workspace import DIR_FLAGS, Refused, Version, digest, scan

BUDGET = 1024**3

SCHEMA = """
CREATE TABLE IF NOT EXISTS checkpoints (
    id INTEGER PRIMARY KEY,
    workspace TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    manifest TEXT NOT NULL,
    skipped TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recoveries (
    id INTEGER PRIMARY KEY,
    workspace TEXT NOT NULL,
    path TEXT NOT NULL,
    prior_id INTEGER NOT NULL REFERENCES checkpoints(id),
    target_id INTEGER NOT NULL REFERENCES checkpoints(id),
    status TEXT NOT NULL DEFAULT 'pending',
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


class OutsideCoverage(Refused):
    """A skipped path is unknown, even when absent from the file manifest."""


@dataclass
class Checkpoint:
    id: int
    files: dict[str, Version]
    skipped: dict[str, str]

    def version(self, path):
        parts = path.split("/")
        for i in range(1, len(parts) + 1):
            if "/".join(parts[:i]) in self.skipped:
                raise OutsideCoverage(f"{path!r} was outside checkpoint {self.id} coverage")
        return self.files.get(path)


class Store:
    def __init__(self, db, blobs, root_path, root):
        self.db = db
        self.blobs = blobs
        self.root_path = root_path
        info = os.fstat(root)
        self.workspace = json.dumps([str(root_path), info.st_dev, info.st_ino])
        self.used = sum(p.lstat().st_size for p in blobs.iterdir())

    def check_root(self, root):
        if not os.path.samestat(self.root_path.lstat(), os.fstat(root)):
            raise Refused("Workspace directory changed")

    def load(self, version):
        if version is None:
            return None
        path = self.blobs / version.digest
        if len(version.digest) != 64 or not all(c in "0123456789abcdef" for c in version.digest):
            raise Refused("Invalid content identifier")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            data = stream.read(version.size + 1)
        if len(data) != version.size or digest(data) != version.digest:
            raise Refused(f"Failed integrity check for {version.digest}")
        return data

    def save(self, version, data):
        path = self.blobs / version.digest
        if path.exists():
            self.load(version)
            return
        if self.used + version.size > BUDGET:
            raise Refused("Content storage budget exceeded")
        fd, tmp = tempfile.mkstemp(dir=self.blobs)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(fd)
            os.replace(tmp, path)
            directory = os.open(self.blobs, DIR_FLAGS)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
            self.used += version.size
        finally:
            Path(tmp).unlink(missing_ok=True)

    def capture(self, root):
        files, skipped = scan(root, self.save)
        self.check_root(root)
        manifest = json.dumps({path: asdict(v) for path, v in files.items()})
        with self.db:
            row = self.db.execute(
                "INSERT INTO checkpoints(workspace, manifest, skipped) VALUES (?, ?, ?)",
                (self.workspace, manifest, json.dumps(skipped)),
            )
        return Checkpoint(row.lastrowid, files, skipped)

    def checkpoint(self, number):
        row = self.db.execute(
            "SELECT manifest, skipped FROM checkpoints WHERE workspace=? AND id=?",
            (self.workspace, number),
        ).fetchone()
        if row is None:
            raise Refused(f"No checkpoint {number} for this workspace")
        files = {path: Version(**v) for path, v in json.loads(row[0]).items()}
        return Checkpoint(number, files, json.loads(row[1]))

    def history(self):
        return self.db.execute(
            "SELECT id, created FROM checkpoints WHERE workspace=? ORDER BY id",
            (self.workspace,),
        )

    def begin_recovery(self, path, prior, target):
        # The verified prior checkpoint holds the pre-recovery bytes or absence.
        with self.db:
            row = self.db.execute(
                "INSERT INTO recoveries(workspace, path, prior_id, target_id) VALUES (?, ?, ?, ?)",
                (self.workspace, path, prior, target),
            )
        return row.lastrowid

    def finish(self, number, status):
        with self.db:
            self.db.execute(
                "UPDATE recoveries SET status=? WHERE id=? AND workspace=?",
                (status, number, self.workspace),
            )

    def recoveries(self):
        return self.db.execute(
            "SELECT id, path, prior_id, target_id, status FROM recoveries "
            "WHERE workspace=? ORDER BY id", (self.workspace,),
        )


@contextmanager
def open_store(workspace, data_dir):
    root_path = Path(workspace).resolve(strict=True)
    data = Path(data_dir).expanduser().resolve()
    if root_path in (Path("/"), Path.home().resolve()):
        raise Refused("Select a project directory below the filesystem root or home")
    if data.is_relative_to(root_path) or root_path.is_relative_to(data):
        raise Refused("The data directory and workspace must be separate")
    root = os.open(root_path, DIR_FLAGS)
    try:
        data.mkdir(parents=True, mode=0o700, exist_ok=True)
        for directory in (data, data / "blobs"):
            directory.mkdir(mode=0o700, exist_ok=True)
            meta = directory.lstat()
            if directory.is_symlink() or meta.st_uid != os.getuid() or meta.st_mode & 0o077:
                raise Refused(f"Use a private data directory (mode 0700) at {directory}")
        lock = os.open(data, DIR_FLAGS)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with closing(sqlite3.connect(data / "history.sqlite3")) as db:
                db.execute("PRAGMA foreign_keys=ON")
                db.executescript(SCHEMA)
                yield root, Store(db, data / "blobs", root_path, root)
        finally:
            os.close(lock)
    finally:
        os.close(root)
