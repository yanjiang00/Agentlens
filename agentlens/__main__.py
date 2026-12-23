"""Run with python -m agentlens from the repository root."""

import argparse
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from .recovery import changes, reconcile, undo
from .storage import OutsideCoverage, open_store
from .workspace import Refused, validate


def confirm(preview):
    print(preview, end="")
    return input("Type yes to apply this change (default no) > ").strip() == "yes"


def show_snapshot(checkpoint):
    print(f"Checkpoint {checkpoint.id} saved ({len(checkpoint.files)} files, "
          f"{len(checkpoint.skipped)} excluded paths)")
    for path, reason in checkpoint.skipped.items():
        print(f"  Skipped {path!r} ({reason})")


def show_diff(store, first, second, path=None):
    if path is not None:
        validate(path)
    paths = [path] if path else sorted(first.files.keys() | second.files.keys())
    for name in paths:
        try:
            print(changes(store, first, second, name), end="")
        except OutsideCoverage as exc:
            if path:
                raise
            print(f"Unavailable {name!r} ({exc})")


def demo():
    with tempfile.TemporaryDirectory(prefix="agentlens-") as tmp:
        project = Path(tmp) / "project"
        project.mkdir()
        (project / "main.py").write_text('print("original")\n')
        (project / "notes.txt").write_text("keep this note\n")
        print("Temporary workspace. The demo removes all files and history on exit.")
        with open_store(project, Path(tmp) / "data") as (root, store):
            baseline = store.capture(root)
            show_snapshot(baseline)
            subprocess.run(
                [sys.executable, "-I", "-S", "-c",
                 """from pathlib import Path
Path("main.py").write_text('print("mock edit")\\n')
Path("created.txt").write_text("new file\\n")
Path("notes.txt").unlink()
"""],
                cwd=project, check=True,
            )
            final = store.capture(root)
            show_snapshot(final)
            print("\nChanges observed during the mock run")
            show_diff(store, baseline, final)
            print("\nUndo preview for main.py only")
            if undo(root, store, baseline.id, final.id, "main.py", confirm):
                print("Verified recovery of main.py")
            else:
                print("Cancelled. No recovery applied.")


def parser():
    cli = argparse.ArgumentParser(prog="python3 -m agentlens",
                                  description="Inspect local file checkpoints on Linux.")
    cli.add_argument("--workspace", type=Path, default=Path.cwd(), help="project directory")
    cli.add_argument("--data-dir", type=Path, default=Path.home() / ".local/share/agentlens",
                     help="private storage outside the workspace")
    commands = cli.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="run a mock agent in a disposable workspace")
    commands.add_parser("snapshot", help="capture the workspace")
    commands.add_parser("history", help="list checkpoints and recovery results")
    diff = commands.add_parser("diff", help="compare two checkpoints")
    restore = commands.add_parser("undo", help="preview and confirm undo for one file")
    for command in (diff, restore):
        command.add_argument("before", type=int)
        command.add_argument("after", type=int)
    diff.add_argument("path", nargs="?", help="workspace-relative file")
    restore.add_argument("path", help="workspace-relative file")
    return cli


def main():
    args = parser().parse_args()
    if args.command == "demo":
        demo()
        return
    with open_store(args.workspace, args.data_dir) as (root, store):
        for message in reconcile(root, store):
            print(message, file=sys.stderr)
        if args.command == "snapshot":
            show_snapshot(store.capture(root))
        elif args.command == "history":
            for number, created in store.history():
                print(f"Checkpoint {number}  {created} UTC")
            for number, path, prior, target, status in store.recoveries():
                print(f"Recovery {number}  {path!r}  {prior} -> {target}  {status}")
        elif args.command == "diff":
            show_diff(store, store.checkpoint(args.before),
                      store.checkpoint(args.after), args.path)
        elif args.command == "undo":
            print(f"Workspace {str(args.workspace.resolve())!r}")
            if undo(root, store, args.before, args.after, args.path, confirm):
                print(f"Verified recovery of {args.path!r}")
            else:
                print("Cancelled. No recovery applied.")


if __name__ == "__main__":
    try:
        main()
    except (Refused, OSError, sqlite3.Error, subprocess.CalledProcessError, OverflowError) as exc:
        sys.exit(f"AgentLens error - {exc}")
    except (EOFError, KeyboardInterrupt):
        sys.exit("Interrupted. Run history to check any pending recovery.")
