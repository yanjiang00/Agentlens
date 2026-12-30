"""Immutable file contents and SQLite checkpoint metadata."""

import fcntl
import json
import os
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path

from .platforms import within
from .workspace import DIR_FLAGS, Refused, Version, digest, read_file, scan

BUDGET = 1024**3

RELEASE_SCHEMA = """
CREATE TABLE IF NOT EXISTS released_checkpoints (
    checkpoint_id INTEGER PRIMARY KEY REFERENCES checkpoints(id),
    released TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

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
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    workspace TEXT NOT NULL,
    root TEXT NOT NULL,
    name TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'preparing',
    protection TEXT NOT NULL DEFAULT 'healthy',
    detail TEXT,
    pid INTEGER, birth REAL, exit_code INTEGER,
    baseline INTEGER REFERENCES checkpoints(id),
    latest INTEGER REFERENCES checkpoints(id),
    final INTEGER REFERENCES checkpoints(id),
    cpu_percent REAL, rss_bytes INTEGER, children INTEGER, sample_error TEXT,
    started TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    ended TEXT
);
CREATE TABLE IF NOT EXISTS alert_settings (
    id INTEGER PRIMARY KEY CHECK(id=1),
    revision INTEGER NOT NULL,
    settings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS session_alert_settings (
    session_id INTEGER PRIMARY KEY REFERENCES sessions(id),
    revision INTEGER NOT NULL,
    settings TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS process_identities (
    session_id INTEGER PRIMARY KEY REFERENCES sessions(id),
    boot_id TEXT NOT NULL,
    start_ticks INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    kind TEXT NOT NULL,
    path TEXT,
    before_id INTEGER REFERENCES checkpoints(id),
    after_id INTEGER REFERENCES checkpoints(id),
    detail TEXT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS session_events ON events(session_id, id);
CREATE INDEX IF NOT EXISTS session_alerts ON events(session_id, id) WHERE kind='alert';
""" + RELEASE_SCHEMA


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


class History:
    """Read committed snapshots even if their original workspace is gone."""

    def __init__(self, db, blobs, workspace):
        self.db = db
        self.blobs = blobs
        self.workspace = workspace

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

    def checkpoint(self, number):
        row = self.db.execute(
            "SELECT manifest, skipped FROM checkpoints WHERE workspace=? AND id=?",
            (self.workspace, number),
        ).fetchone()
        if row is None:
            raise Refused(f"No checkpoint {number} for this workspace")
        if row[0] == "null":
            raise Refused(f"Checkpoint {number} was released during storage cleanup")
        files = {path: Version(**v) for path, v in json.loads(row[0]).items()}
        return Checkpoint(number, files, json.loads(row[1]))


class WorkspaceHistory(History):
    """Read snapshots and compare them with one open workspace."""

    def __init__(self, db, blobs, root_path, root):
        self.root_path = root_path
        info = os.fstat(root)
        super().__init__(db, blobs, json.dumps([str(root_path), info.st_dev, info.st_ino]))

    def check_root(self, root):
        if not os.path.samestat(self.root_path.lstat(), os.fstat(root)):
            raise Refused("Workspace directory changed")

    def require_idle(self):
        for path, key in self.db.execute("SELECT root, workspace FROM sessions WHERE ended IS NULL"):
            other = Path(path)
            if (within(self.root_path, other) or within(other, self.root_path)
                    or json.loads(key)[1:] == json.loads(self.workspace)[1:]):
                raise Refused(f"Workspace overlaps an active or unverified session at {path!r}")

    def exclusions(self):
        directory = os.open(self.blobs.parent, DIR_FLAGS)
        try:
            _, raw, _ = read_file(directory, "exclude.txt")
        finally:
            os.close(directory)
        try:
            patterns = (raw or b"").decode("utf-8").splitlines()
        except UnicodeDecodeError as exc:
            raise Refused("Expected UTF-8 in exclude.txt") from exc
        if any("/" in pattern or "\0" in pattern for pattern in patterns):
            raise Refused("Use filename patterns without directory separators in exclude.txt")
        return [pattern for pattern in patterns if pattern]


class Store(WorkspaceHistory):
    def __init__(self, db, blobs, root_path, root):
        super().__init__(db, blobs, root_path, root)
        self.used = sum(p.lstat().st_size for p in blobs.iterdir())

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

    def capture(self, root, *, previous=None, publish=None):
        files, skipped = scan(root, self.save, self.exclusions())
        self.check_root(root)
        if previous and files == previous.files and skipped == previous.skipped:
            return previous
        manifest = json.dumps({path: asdict(v) for path, v in files.items()})
        with self.db:
            row = self.db.execute(
                "INSERT INTO checkpoints(workspace, manifest, skipped) VALUES (?, ?, ?)",
                (self.workspace, manifest, json.dumps(skipped)),
            )
            checkpoint = Checkpoint(row.lastrowid, files, skipped)
            if publish:
                publish(self.db, checkpoint)
        return checkpoint

    def history(self):
        return self.db.execute(
            "SELECT id, created FROM checkpoints WHERE workspace=? "
            "AND id NOT IN (SELECT checkpoint_id FROM released_checkpoints) ORDER BY id",
            (self.workspace,),
        )

    def reserve_recoveries(self, paths, prior, target):
        return self.reserve_selection((path, prior, target) for path in paths)

    def reserve_selection(self, entries):
        """Publish the complete selection before any file can be changed."""
        with self.db:
            return [self.db.execute(
                "INSERT INTO recoveries(workspace,path,prior_id,target_id,status) "
                "VALUES (?,?,?,?, 'unattempted')", (self.workspace, path, prior, target),
            ).lastrowid for path, prior, target in entries]

    def begin_recovery(self, number):
        with self.db:
            row = self.db.execute(
                "UPDATE recoveries SET status='pending' "
                "WHERE id=? AND workspace=? AND status='unattempted'", (number, self.workspace),
            )
            if row.rowcount != 1:
                raise Refused("Missing or previously attempted recovery")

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


def prepare_data(data, *, create=True):
    for directory in (data, data / "blobs"):
        if create:
            directory.mkdir(parents=True, mode=0o700, exist_ok=True)
        meta = directory.lstat()
        if directory.is_symlink() or meta.st_uid != os.getuid() or meta.st_mode & 0o077:
            raise Refused(f"Use a private data directory (mode 0700) at {directory}")


@contextmanager
def database(data, *, initialize=False):
    with closing(sqlite3.connect(data / "history.sqlite3")) as db:
        db.execute("PRAGMA foreign_keys=ON")
        if initialize:
            db.executescript(SCHEMA)
        with db:
            yield db


def store_paths(workspace, data_dir):
    root_path = Path(workspace).resolve(strict=True)
    data = Path(data_dir).expanduser().resolve()
    if root_path == Path("/") or root_path.samefile(Path.home()):
        raise Refused("Select a project directory below the filesystem root or home")
    if within(data, root_path) or within(root_path, data):
        raise Refused("The data directory and workspace must be separate")
    return root_path, data


@contextmanager
def open_store(workspace, data_dir, *, wait=False):
    root_path, data = store_paths(workspace, data_dir)
    root = os.open(root_path, DIR_FLAGS)
    try:
        prepare_data(data)
        lock = os.open(data, DIR_FLAGS)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if wait else fcntl.LOCK_EX | fcntl.LOCK_NB)
            with database(data, initialize=True) as db:
                yield root, Store(db, data / "blobs", root_path, root)
        finally:
            os.close(lock)
    finally:
        os.close(root)
