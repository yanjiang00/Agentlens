"""Session metadata and an ordered, durable activity feed."""

import json
import sqlite3

from .storage import OutsideCoverage, database


def record(db, number, kind, *, detail=None, before=None, after=None, path=None):
    db.execute(
        "INSERT INTO events(session_id,kind,detail,before_id,after_id,path) VALUES(?,?,?,?,?,?)",
        (number, kind, detail, before, after, path),
    )


def update(db, number, **fields):
    # Column names come only from internal keyword arguments.
    columns = ", ".join(f"{key}=?" for key in fields)
    db.execute(f"UPDATE sessions SET {columns} WHERE id=?", (*fields.values(), number))


def publish(db, number, previous, current, stage):
    """Called inside the checkpoint transaction, before readers can see it."""
    update(db, number, latest=current.id)
    if stage == "baseline":
        update(db, number, baseline=current.id)
    if stage == "final":
        update(db, number, final=current.id)
    record(db, number, stage, after=current.id,
           detail=f"{len(current.files)} files, {len(current.skipped)} skipped paths")
    if previous is None:
        return
    for path in sorted(previous.files.keys() | current.files.keys()):
        try:
            old, new = previous.version(path), current.version(path)
        except OutsideCoverage:
            kind = "coverage_changed"
        else:
            if old == new:
                continue
            kind = "created" if old is None else "deleted" if new is None else "modified"
        record(db, number, kind, path=path, before=previous.id, after=current.id)


def session_rows(data, number=None, *, active=False, after=0, limit=100, before=None):
    with database(data) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT sessions.*, (SELECT COUNT(*) FROM events WHERE session_id=sessions.id "
            "AND kind='alert') AS alert_count FROM sessions WHERE id>? AND (? IS NULL OR id=?) "
            "AND (?=0 OR ended IS NULL) AND (? IS NULL OR id<?) ORDER BY id "
            + ("DESC" if before is not None else "ASC") + " LIMIT ?",
            (after, number, number, active, before, before, limit),
        )
        return [{key: row[key] for key in row.keys() if key != "workspace"} for row in rows]


def event_rows(data, number, after, limit, before=None, files=False, tools=False, alerts=False):
    with database(data) as db:
        db.row_factory = sqlite3.Row
        rows = db.execute(
            "SELECT events.*, EXISTS(SELECT 1 FROM released_checkpoints "
            "WHERE checkpoint_id IN (events.before_id, events.after_id)) AS released "
            "FROM events WHERE id>? AND (? IS NULL OR session_id=?) "
            "AND (? IS NULL OR id<?) AND (?=0 OR kind IN ('created','modified','deleted')) "
            "AND (?=0 OR kind='mcp_call') "
            "AND (?=0 OR kind='alert') "
            "ORDER BY id " + ("DESC" if before is not None else "ASC") + " LIMIT ?",
            (after, number, number, before, before, files, tools, alerts, limit),
        )
        events = [dict(row) for row in rows]
        for event in events:
            if event["kind"] in ("mcp_call", "alert"):
                field = "tool_call" if event["kind"] == "mcp_call" else "alert"
                event[field] = json.loads(event["detail"])
                event["detail"] = None
        return events
