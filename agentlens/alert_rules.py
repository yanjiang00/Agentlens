"""Local alert preferences and the immutable settings used by each session."""

import json
from dataclasses import asdict, dataclass

from .workspace import Refused


@dataclass(frozen=True)
class Rule:
    threshold: int
    seconds: int
    enabled: bool = True


@dataclass(frozen=True)
class Rules:
    file_burst: Rule = Rule(50, 10)
    repeated_failure: Rule = Rule(3, 60)
    possible_loop: Rule = Rule(10, 30)
    high_cpu: Rule = Rule(90, 30)
    high_memory: Rule = Rule(2048, 30)
    cooldown: int = 60


LIMITS = {
    "file_burst": (2, 10_000),
    "repeated_failure": (2, 100),
    "possible_loop": (4, 100),
    "high_cpu": (1, 100_000),
    "high_memory": (1, 1_048_576),
    "seconds": (1, 3600),
    "cooldown": (0, 3600),
}


def bounded(name, value):
    low, high = LIMITS[name]
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return value


def parse(settings):
    # Reject partial replacements, including misspelled keys and JSON booleans as numbers.
    if not isinstance(settings, dict) or settings.keys() != asdict(Rules()).keys():
        raise ValueError("Supply all five alert rules and the cooldown")
    rules = {}
    for key, raw in settings.items():
        if key == "cooldown":
            continue
        if (not isinstance(raw, dict) or raw.keys() != {"threshold", "seconds", "enabled"}
                or type(raw["enabled"]) is not bool):
            raise ValueError(f"Invalid fields for {key}")
        rules[key] = Rule(bounded(key, raw["threshold"]), bounded("seconds", raw["seconds"]), raw["enabled"])
    return Rules(**rules, cooldown=bounded("cooldown", settings["cooldown"]))


def decode(raw):
    try:
        return parse(json.loads(raw))
    except (ValueError, TypeError) as exc:
        raise Refused("Stored alert settings are invalid. Check the history database.") from exc


def current(db):
    row = db.execute("SELECT revision,settings FROM alert_settings WHERE id=1").fetchone()
    return (row[0], decode(row[1])) if row else (0, Rules())


def capture(db, number):
    """Called in the same transaction that creates the session."""
    revision, rules = current(db)
    db.execute("INSERT INTO session_alert_settings(session_id,revision,settings) VALUES(?,?,?)",
               (number, revision, json.dumps(asdict(rules))))
    return rules


def update(db, revision, rules):
    db.execute("BEGIN IMMEDIATE")
    latest, previous = current(db)
    if revision != latest:
        raise Refused("Alert rules changed in another client. Reload before saving.")
    if previous != rules:
        db.execute("INSERT INTO alert_settings(id,revision,settings) VALUES(1,?,?) "
                   "ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,settings=excluded.settings",
                   (latest + 1, json.dumps(asdict(rules))))


def report(db, number=None):
    revision, rules = current(db)
    snapshot = None
    if number is not None:
        row = db.execute("SELECT revision,settings FROM session_alert_settings WHERE session_id=?",
                         (number,)).fetchone()
        if row:
            snapshot = {"revision": row[0], "settings": asdict(decode(row[1]))}
    return {"revision": revision, "settings": asdict(rules), "defaults": asdict(Rules()),
            "limits": LIMITS, "session": snapshot}
