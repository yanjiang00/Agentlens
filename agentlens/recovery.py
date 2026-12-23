"""Inspect changes and undo one file after local confirmation."""

import difflib
import time
from dataclasses import dataclass

from . import workspace
from .workspace import Refused, parent, read_file, validate

PREVIEW_SECONDS = 120
MAX_DIFF_BYTES = 128 * 1024


def describe(version):
    if version is None:
        return "absent"
    return f"{version.size} bytes, mode {version.mode:04o}, sha256 {version.digest}"


def changes(store, first, second, path):
    before = first.version(path)
    after = second.version(path)
    if before == after:
        return ""
    action = "CREATE" if before is None else "DELETE" if after is None else "REPLACE"
    header = (f"{action} {path!r} (checkpoint {first.id} -> {second.id})\n"
              f"  from {describe(before)}\n  to   {describe(after)}\n")
    if any(v and v.size > MAX_DIFF_BYTES for v in (before, after)):
        return header + "  Large file. Content preview omitted.\n"
    old, new = (store.load(v) or b"" for v in (before, after))
    if old == new:
        return header
    try:
        # Keep terminal control sequences from affecting the confirmation prompt.
        texts = [data.decode("utf-8") for data in (old, new)]
    except UnicodeDecodeError:
        return header + "  Binary file. Content preview omitted.\n"
    if any(not c.isprintable() and c not in "\t\r\n" for t in texts for c in t):
        return header + "  Non-printable content. Preview omitted.\n"
    lines = [text.splitlines(keepends=True) for text in texts]
    diff = difflib.unified_diff(*lines, fromfile=str(first.id), tofile=str(second.id))
    output = [header]
    for line in diff:
        output.append(line.replace("\r", r"\r"))
        if not line.endswith("\n"):
            output.append("\n\\ No newline at end of file\n")
    return "".join(output)


@dataclass(frozen=True)
class Plan:
    workspace: str
    before_id: int
    after_id: int
    path: str
    original_stamp: tuple | None
    deadline: float
    preview: str


def prepare_undo(root, store, before_id, after_id, path):
    store.require_idle()
    validate(path)
    if before_id >= after_id:
        raise Refused("Expected an earlier checkpoint followed by a later one")
    before = store.checkpoint(before_id)
    after = store.checkpoint(after_id)
    target = before.version(path)
    expected = after.version(path)
    if target == expected:
        raise Refused(f"No change to undo at {path!r}")

    with parent(root, path) as (directory, name):
        current, _, original_stamp = read_file(directory, name)
    if current != expected:
        raise Refused(f"Conflict at {path!r}. Current file differs from checkpoint {after_id}")

    preview = changes(store, after, before, path)
    deadline = time.monotonic() + PREVIEW_SECONDS
    return Plan(store.workspace, before_id, after_id, path, original_stamp, deadline, preview)


def apply_undo(root, store, plan):
    if time.monotonic() >= plan.deadline:
        raise Refused("Preview expired. Review the change again")

    if store.workspace != plan.workspace:
        raise Refused("Workspace directory changed")
    store.require_idle()
    store.check_root(root)
    path = plan.path
    target = store.checkpoint(plan.before_id).version(path)
    expected = store.checkpoint(plan.after_id).version(path)
    with parent(root, path) as (directory, name):
        current, data, stamp = read_file(directory, name)
        if current != expected or stamp != plan.original_stamp:
            raise Refused("File changed after preview. Review the change again")
        # Save or verify the exact bytes that are about to be replaced.
        if current is not None:
            store.save(current, data)
        restored = store.load(target)
        number = store.begin_recovery(path, plan.after_id, plan.before_id)
        workspace.replace(directory, name, stamp, target, restored)
        if read_file(directory, name)[0] != target:
            raise Refused("Recovery could not be verified")
        store.finish(number, "verified")
    return True


def undo(root, store, before_id, after_id, path, confirm):
    """Offer one expiring preview. No plan survives this interaction."""
    plan = prepare_undo(root, store, before_id, after_id, path)
    return bool(confirm(plan.preview)) and apply_undo(root, store, plan)


def reconcile(root, store):
    """Classify interrupted writes by observed state. Never retry a write."""
    for number, path, prior_id, target_id, status in list(store.recoveries()):
        if status != "pending":
            continue
        try:
            with parent(root, path) as (directory, name):
                current = read_file(directory, name)[0]
            if current == store.checkpoint(target_id).version(path):
                result = "target present"
            elif current == store.checkpoint(prior_id).version(path):
                result = "prior state present"
            else:
                result = "conflict"
        except (OSError, Refused):
            result = "conflict"
        store.finish(number, "interrupted - " + result)
        yield f"Recovery {number} for {path!r} was interrupted - {result}"
