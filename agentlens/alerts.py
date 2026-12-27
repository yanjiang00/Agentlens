"""Advisory rules for one controlled session. No file contents or command output."""

import json
import time
from collections import OrderedDict, deque

from .activity import record
from .alert_rules import Rules


MAX_SAMPLE_GAP = 2


class Detector:
    def __init__(self, number, rules=Rules()):
        self.number = number
        self.rules = rules
        self.cursor = 0
        self.paths = OrderedDict()
        self.calls = deque(maxlen=rules.possible_loop.threshold)
        self.failures = deque(maxlen=rules.repeated_failure.threshold)
        self.since = {}
        self.last_sample = None
        self.active = set()
        self.last_alert = {}
        self.pending = []

    def signal(self, rule, condition, now, title, message, source=None):
        if not condition:
            self.active.discard(rule)
            return
        if rule in self.active or now - self.last_alert.get(rule, float("-inf")) < self.rules.cooldown:
            return
        self.active.add(rule)
        self.last_alert[rule] = now
        self.pending.append({"rule": rule, "title": title, "message": message, "source_id": source})

    def file(self, path, at, event):
        # A file change breaks the tool pattern even when file alerts are off.
        self.calls.clear()
        self.active.discard("possible_loop")
        rule = self.rules.file_burst
        if not rule.enabled:
            return
        while self.paths and at - next(iter(self.paths.values())) > rule.seconds:
            self.paths.popitem(last=False)
        if len(self.paths) < rule.threshold:
            self.active.discard("file_burst")
        self.paths[path] = at
        self.paths.move_to_end(path)
        if len(self.paths) > rule.threshold:
            self.paths.popitem(last=False)
        self.signal("file_burst", len(self.paths) == rule.threshold, at, "Many files changed",
                    f"Checkpoints recorded at least {rule.threshold} distinct paths changing within "
                    f"{rule.seconds} s. Review the file list for unexpected changes.", event)

    def tool(self, detail, at, event):
        call = json.loads(detail)
        name = (call["server"], call["tool"])
        # Redacted names can represent unrelated tools and must break both streaks.
        status = call["status"] if name[1] != "[unrecognized]" else None
        failed = status in ("tool_error", "rpc_error")
        if not failed or (self.failures and self.failures[-1][1] != name):
            self.failures.clear()
            self.active.discard("repeated_failure")
        failure = self.rules.repeated_failure
        if failed and failure.enabled:
            self.failures.append((at, name))
            self.signal("repeated_failure", len(self.failures) == failure.threshold
                        and at - self.failures[0][0] <= failure.seconds, at, "Repeated tool failures",
                        f"{name[0]} / {name[1]} failed {failure.threshold} times in a row within "
                        f"{failure.seconds} s. Check the tool and its permissions.", event)

        loop = self.rules.possible_loop
        if not loop.enabled:
            return
        if not failed and status != "success":
            self.calls.clear()
            self.active.discard("possible_loop")
            return
        self.calls.append((at, name))
        names = [entry[1] for entry in self.calls]
        repeating = (len(names) == loop.threshold and at - self.calls[0][0] <= loop.seconds
                     and names[2:] == names[:-2])
        self.signal("possible_loop", repeating, at, "Possible tool loop",
                    f"{loop.threshold} calls repeated a one- or two-tool pattern within {loop.seconds} s "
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
        cpu_rule, memory_rule = self.rules.high_cpu, self.rules.high_memory
        for rule, config, high, title, threshold in (
            ("high_cpu", cpu_rule, cpu is not None and cpu >= cpu_rule.threshold,
             "Sustained CPU usage", f"{cpu_rule.threshold}% of one CPU core"),
            ("high_memory", memory_rule, rss is not None and rss >= memory_rule.threshold * 1024**2,
             "Sustained memory usage", f"{memory_rule.threshold:,} MiB of summed RSS"),
        ):
            if not config.enabled or not high:
                self.since.pop(rule, None)
                self.active.discard(rule)
                continue
            start = self.since.setdefault(rule, now)
            if now - start >= config.seconds:
                self.signal(rule, True, now, title,
                            f"Session processes used at least {threshold} for {config.seconds} s. "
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
