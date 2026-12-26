"""Advisory rules for one controlled session. No file contents or command output."""

import json
import time
from collections import OrderedDict, deque

from .activity import record


COOLDOWN = 60
FILES = 50
FILE_SECONDS = 10
FAILURES = 3
FAILURE_SECONDS = 60
REPEATS = 10
REPEAT_SECONDS = 30
CPU_PERCENT = 90
RSS_MIB = 2048
RESOURCE_SECONDS = 30
MAX_SAMPLE_GAP = 2


class Detector:
    def __init__(self, number):
        self.number = number
        self.cursor = 0
        self.paths = OrderedDict()
        self.calls = deque(maxlen=REPEATS)
        self.failures = deque(maxlen=FAILURES)
        self.since = {}
        self.last_sample = None
        self.active = set()
        self.last_alert = {}
        self.pending = []

    def signal(self, rule, condition, now, title, message, source=None):
        if not condition:
            self.active.discard(rule)
            return
        if rule in self.active or now - self.last_alert.get(rule, float("-inf")) < COOLDOWN:
            return
        self.active.add(rule)
        self.last_alert[rule] = now
        self.pending.append({"rule": rule, "title": title, "message": message, "source_id": source})

    def file(self, path, at, event):
        # Only the last FILES distinct paths can affect this threshold.
        while self.paths and at - next(iter(self.paths.values())) > FILE_SECONDS:
            self.paths.popitem(last=False)
        if len(self.paths) < FILES:
            self.active.discard("file_burst")
        self.paths[path] = at
        self.paths.move_to_end(path)
        if len(self.paths) > FILES:
            self.paths.popitem(last=False)
        self.signal("file_burst", len(self.paths) == FILES, at, "Many files changed",
                    f"Checkpoints recorded at least {FILES} distinct paths changing within "
                    f"{FILE_SECONDS} seconds. Review the file list for unexpected changes.", event)
        self.calls.clear()
        self.active.discard("possible_loop")

    def tool(self, detail, at, event):
        call = json.loads(detail)
        name = (call["server"], call["tool"])
        # Redacted names can represent unrelated tools and must break both streaks.
        status = call["status"] if name[1] != "[unrecognized]" else None
        failed = status in ("tool_error", "rpc_error")
        if not failed or (self.failures and self.failures[-1][1] != name):
            self.failures.clear()
            self.active.discard("repeated_failure")
        if failed:
            self.failures.append((at, name))
            self.signal("repeated_failure", len(self.failures) == FAILURES
                        and at - self.failures[0][0] <= FAILURE_SECONDS, at, "Repeated tool failures",
                        f"{name[0]} / {name[1]} failed {FAILURES} times in a row within "
                        f"{FAILURE_SECONDS} seconds. Check the tool and its permissions.", event)

        if not failed and status != "success":
            self.calls.clear()
            self.active.discard("possible_loop")
            return
        self.calls.append((at, name))
        names = [entry[1] for entry in self.calls]
        repeating = (len(names) == REPEATS and at - self.calls[0][0] <= REPEAT_SECONDS
                     and names[2:] == names[:-2])
        self.signal("possible_loop", repeating, at, "Possible tool loop",
                    f"{REPEATS} calls repeated a one- or two-tool pattern within {REPEAT_SECONDS} seconds "
                    "without an observed file change. Check whether this batch was intentional.", event)

    def resources(self, sample, now):
        if self.last_sample is not None and now - self.last_sample > MAX_SAMPLE_GAP:
            self.reset_resources()
        self.last_sample = now
        if sample.get("sample_error"):
            self.reset_resources()
            return
        cpu = sample.get("cpu_percent")
        rss = sample.get("rss_bytes")
        for rule, high, title, threshold in (
            ("high_cpu", cpu is not None and cpu >= CPU_PERCENT,
             "Sustained CPU usage", f"{CPU_PERCENT}% of one CPU core"),
            ("high_memory", rss is not None and rss >= RSS_MIB * 1024**2,
             "Sustained memory usage", f"{RSS_MIB:,} MiB of summed RSS"),
        ):
            if not high:
                self.since.pop(rule, None)
                self.active.discard(rule)
                continue
            start = self.since.setdefault(rule, now)
            if now - start >= RESOURCE_SECONDS:
                self.signal(rule, True, now, title,
                            f"Session processes used at least {threshold} for {RESOURCE_SECONDS} seconds. "
                            "Check whether the current task needs these resources.")

    def reset_resources(self):
        self.since.clear()
        self.active.difference_update(("high_cpu", "high_memory"))

    def check(self, db, sample=None):
        """Consume new activity once, including events written by separate MCP proxies."""
        rows = db.execute(
            "SELECT id,kind,path,detail,CAST(strftime('%s',created) AS INTEGER) FROM events "
            "WHERE session_id=? AND id>? ORDER BY id", (self.number, self.cursor),
        )
        for identifier, kind, path, detail, at in rows:
            self.cursor = identifier
            if kind in ("created", "modified", "deleted"):
                self.file(path, at, identifier)
            elif kind == "mcp_call":
                self.tool(detail, at, identifier)
            elif kind in ("paused", "resumed", "pause_interrupted"):
                self.reset_resources()
                self.calls.clear()
                self.failures.clear()
                self.active.difference_update(("possible_loop", "repeated_failure"))
        if sample is not None:
            self.resources(sample, time.monotonic())
        else:
            self.reset_resources()
        for alert in self.pending:
            record(db, self.number, "alert", detail=json.dumps(alert))
        self.pending.clear()
