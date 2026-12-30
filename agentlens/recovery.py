"""Inspect changes and undo selected files after local confirmation."""

import difflib
import os
import sqlite3
import time
from dataclasses import dataclass, replace
from functools import lru_cache

from . import workspace
from .platforms import within
from .activity import record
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
    action: str


def _check_path(path, exclusions):
    if any(workspace.excluded(part, exclusions) for part in validate(path)):
        raise Refused(f"Currently excluded by local rule: {path!r}")


def prepare_undo(root, store, before_id, after_id, path):
    return prepare_selection(root, store, [(before_id, after_id, path)])[0]


def inspect_undo(root, before, after, path, exclusions):
    """Compare the live file with the recorded change without issuing a recovery plan."""
    _check_path(path, exclusions)
    target = before.version(path)
    expected = after.version(path)
    if target == expected:
        raise Refused(f"No change to undo at {path!r}")

    with parent(root, path) as (directory, name):
        current, _, original_stamp = read_file(directory, name)
    if current != expected:
        raise Refused(f"Conflict at {path!r}. Current file differs from checkpoint {after.id}")
    return target, expected, original_stamp


def _preview(root, store, before, after, path, exclusions):
    target, expected, original_stamp = inspect_undo(root, before, after, path, exclusions)
    action = "delete" if target is None else "restore" if expected is None else "overwrite"
    preview = changes(store, after, before, path)
    deadline = time.monotonic() + PREVIEW_SECONDS
    return Plan(store.workspace, before.id, after.id, path, original_stamp, deadline, preview, action)


def _check_file(directory, name, plan, expected):
    current, data, stamp = read_file(directory, name)
    if current != expected or stamp != plan.original_stamp:
        raise Refused(f"File changed after preview at {plan.path!r}. Review the change again")
    return data


def apply_selection(root, store, plans, *, session=None):
    """Revalidate all pairs before writing, then verify and journal each file in order."""
    if not plans or len({p.path for p in plans}) != len(plans):
        raise Refused("Select one or more distinct paths")
    if time.monotonic() >= min(p.deadline for p in plans):
        raise Refused("Preview expired. Review the change again")
    if any(store.workspace != p.workspace for p in plans):
        raise Refused("Workspace directory changed")
    store.require_idle()
    store.check_root(root)
    checkpoint = lru_cache(maxsize=2)(store.checkpoint)
    versions = []

    # Check every selected file and verify both sets of blobs before the first write.
    exclusions = store.exclusions()
    for plan in plans:
        _check_path(plan.path, exclusions)
        target = checkpoint(plan.before_id).version(plan.path)
        expected = checkpoint(plan.after_id).version(plan.path)
        with parent(root, plan.path) as (directory, name):
            data = _check_file(directory, name, plan, expected)
        if expected is not None:
            store.save(expected, data)
        store.load(target)
        versions.append((expected, target))

    numbers = store.reserve_selection((p.path, p.after_id, p.before_id) for p in plans)
    for index, (plan, number, (expected, target)) in enumerate(zip(plans, numbers, versions, strict=True)):
        try:
            store.begin_recovery(number)
            store.check_root(root)
            with parent(root, plan.path) as (directory, name):
                _check_file(directory, name, plan, expected)
                workspace.replace(directory, name, plan.original_stamp, target, store.load(target))
                if read_file(directory, name)[0] != target:
                    raise Refused(f"Recovery could not be verified at {plan.path!r}")
                if session is not None:
                    # The verified journal status and its timeline entry commit together.
                    record(store.db, session, "restored", path=plan.path,
                           before=plan.after_id, after=plan.before_id)
                store.finish(number, "verified")
        except (OSError, sqlite3.Error, Refused) as exc:
            if session is None or len(plans) == 1:
                raise
            raise Refused(f"Verified {index} of {len(plans)} files. Stopped at {plan.path!r}. "
                          "Check this file and recovery history. Earlier changes remain in place. "
                          "Later files were not attempted.") from exc
    return True


def apply_undo(root, store, plan):
    return apply_selection(root, store, [plan])


def prepare_selection(root, store, entries):
    """Each distinct file can come from its own checkpoint pair."""
    paths = [path for _, _, path in entries]
    if not paths or len(paths) != len(set(paths)):
        raise Refused("Select one or more distinct paths")
    store.require_idle()
    checkpoint = lru_cache(maxsize=2)(store.checkpoint)
    plans = []
    total = 0
    exclusions = store.exclusions()
    for before_id, after_id, path in entries:
        if before_id >= after_id:
            raise Refused("Expected an earlier checkpoint followed by a later one")
        before, after = checkpoint(before_id), checkpoint(after_id)
        plan = _preview(root, store, before, after, path, exclusions)
        total += len(plan.preview.encode())
        if total > 2 * 1024**2:
            raise Refused("Combined preview exceeds 2 MiB. Select fewer files")
        plans.append(plan)
    return plans


def undo_many(root, store, before_id, after_id, paths, confirm):
    """Review one selection, then stop on the first failure without replaying later items."""
    plans = prepare_selection(root, store, [(before_id, after_id, path) for path in paths])
    preview = "".join(plan.preview for plan in plans)
    if not confirm(preview):
        return False
    return apply_selection(root, store, plans)


def undo(root, store, before_id, after_id, path, confirm):
    """Offer one expiring preview. No plan survives this interaction."""
    return undo_many(root, store, before_id, after_id, [path], confirm)


def export_file(store, checkpoint_id, path, destination):
    """Write a private copy without replacing any existing path."""
    validate(path)
    version = store.checkpoint(checkpoint_id).version(path)
    if version is None:
        raise Refused(f"File absent at checkpoint {checkpoint_id}")
    directory = destination.parent.resolve(strict=True)
    if within(directory, store.root_path) or within(directory, store.blobs.parent):
        raise Refused("Export outside the workspace and history directory")
    fd = os.open(directory, workspace.DIR_FLAGS)
    try:
        try:
            os.stat(destination.name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            raise Refused("Export destination already exists")
        workspace.replace(fd, destination.name, None, replace(version, mode=0o600),
                          store.load(version))
    finally:
        os.close(fd)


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
