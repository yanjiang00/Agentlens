"""Shared CLI for the installed command and python -m agentlens."""

import argparse
import http.client
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

from . import __version__, platforms
from .recovery import changes, export_file, reconcile, undo, undo_many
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


def parser(prog):
    cli = argparse.ArgumentParser(prog=prog, description="Inspect local file checkpoints on Linux and macOS.")
    cli.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    cli.add_argument("--workspace", type=Path, default=Path.cwd(), help="project directory")
    cli.add_argument("--data-dir", type=Path, default=Path.home() / ".local/share/agentlens",
                     help="private storage outside the workspace")
    cli.add_argument("--port", type=int, default=8765, help="local service port (default 8765)")
    commands = cli.add_subparsers(dest="command", required=True)
    service = argparse.ArgumentParser(add_help=False)
    service.add_argument("--match-node-scripts", action="store_true",
                         help="opt in to checking Node command prefixes for registered CLI scripts (Linux only)")
    service.add_argument("--allow-workspace", action="append", type=Path, default=[],
                         help="allow dashboard agent launches in this trusted directory (repeatable)")
    service.add_argument("--agent-path", action="append", default=[], metavar="NAME=PATH",
                         help="set an absolute executable for codex, claude or gemini (repeatable)")
    commands.add_parser("serve", parents=[service], help="run the local session service")
    start = commands.add_parser("start", parents=[service], help="start or reuse the service and open the dashboard")
    start.add_argument("--no-browser", action="store_true", help="print a private one-time link instead of opening it")
    proxy = commands.add_parser("proxy", help="relay a local MCP stdio server and observe tool calls")
    proxy.add_argument("--label", default="stdio", help="public server label in history")
    proxy.add_argument("--timeout", type=int, default=300, help="observation deadline in seconds")
    proxy.add_argument("argv", nargs=argparse.REMAINDER, help="-- PROGRAM [ARG ...]")
    mcp = commands.add_parser("mcp", help="run a read-only MCP server for this workspace on stdio")
    mcp.add_argument("--include-diffs", action="store_true",
                     help="allow file contents in reverse diffs sent to the MCP client")
    commands.add_parser("dashboard", help="print a single-use link for this browser session")
    run = commands.add_parser("run", help="launch a batch command through the service")
    run.add_argument("--show-output", action="store_true",
                     help="share recent stdout and stderr with all connected dashboards in memory")
    run.add_argument("argv", nargs=argparse.REMAINDER, help="-- PROGRAM [ARG ...]")
    listing = commands.add_parser("sessions", help="list controlled sessions as JSON")
    commands.add_parser("processes", help="list external CLI process matches (read-only, Linux only)")
    for action in ("pause", "resume"):
        control = commands.add_parser(action, help=f"{action} a controlled session (Linux only)")
        control.add_argument("id", type=int)
    events = commands.add_parser("events", help="read session activity as JSON")
    events.add_argument("id", type=int)
    events.add_argument("--alerts", action="store_true", help="only show rule-based session alerts")
    rules = commands.add_parser("alert-rules", help="inspect or change alert rules for future sessions")
    mode = rules.add_mutually_exclusive_group()
    mode.add_argument("--session", type=int, help="also show settings used by this session")
    mode.add_argument("--reset", action="store_true", help="restore the default rules")
    mode.add_argument("--rule", choices=["file_burst", "repeated_failure", "possible_loop", "high_cpu", "high_memory"])
    mode.add_argument("--cooldown", type=int, help="minimum seconds between alerts for each rule")
    rules.add_argument("--threshold", type=int, help="new threshold for --rule")
    rules.add_argument("--seconds", type=int, help="new time window or duration for --rule")
    toggle = rules.add_mutually_exclusive_group()
    toggle.add_argument("--enable", dest="enabled", action="store_true", default=None)
    toggle.add_argument("--disable", dest="enabled", action="store_false")
    for sub in (listing, events):
        sub.add_argument("--after", type=int, default=0, help="last ID already seen")
        sub.add_argument("--limit", type=int, default=100, help="page size (1-500)")
    stop = commands.add_parser("stop", help="request termination of a controlled session")
    stop.add_argument("id", type=int)
    stop.add_argument("--force", action="store_true", help="force stop after a graceful timeout")
    commands.add_parser("demo", help="run a mock agent in a disposable workspace")
    commands.add_parser("snapshot", help="capture the workspace")
    commands.add_parser("history", help="list checkpoints and recovery results")
    commands.add_parser("storage", help="show local content and database usage as JSON")
    cleanup = commands.add_parser("cleanup", help="preview unused content across the store")
    cleanup.add_argument("--session", type=int, help="instead release eligible checkpoints of one ended session")
    cleanup.add_argument("--apply", action="store_true", help="ask for confirmation after the preview")
    diff = commands.add_parser("diff", help="compare two checkpoints")
    restore = commands.add_parser("undo", help="preview and confirm undo for selected files")
    for command in (diff, restore):
        command.add_argument("before", type=int)
        command.add_argument("after", type=int)
    diff.add_argument("path", nargs="?", help="workspace-relative file")
    restore.add_argument("paths", nargs="+", help="workspace-relative files in recovery order")
    export = commands.add_parser("export", help="copy a historical file outside the workspace")
    export.add_argument("checkpoint", type=int)
    export.add_argument("path", help="workspace-relative file")
    export.add_argument("destination", type=Path, help="new file outside the workspace and store")
    return cli


def rule_update(args, report):
    edits = {key: getattr(args, key) for key in ("threshold", "seconds", "enabled") if getattr(args, key) is not None}
    if bool(edits) != bool(args.rule):
        raise Refused("Use --rule with --threshold, --seconds, --enable or --disable")
    settings = report["settings"]
    if args.reset:
        settings = report["defaults"]
    elif args.cooldown is not None:
        settings["cooldown"] = args.cooldown
    elif args.rule:
        settings[args.rule].update(edits)
    else:
        return None
    return {"revision": report["revision"], "settings": settings}


def show_dashboard(port, ticket, *, no_browser):
    url = f"http://127.0.0.1:{port}/#{ticket}"
    if not no_browser and (platforms.MACOS or any(
            os.environ.get(key) for key in ("DISPLAY", "WAYLAND_DISPLAY", "BROWSER"))):
        import webbrowser

        try:
            if webbrowser.open_new_tab(url):
                print("Dashboard sent to your browser. If it does not open, repeat the command with --no-browser.",
                      file=sys.stderr)
                return
        except (OSError, ValueError, webbrowser.Error):
            pass
    print("Open this private link once within 60 seconds.", file=sys.stderr)
    print(url, flush=True)


def request(args, prog):
    data = args.data_dir.expanduser()
    token_file = data / "service.token"
    endpoint = data / "service.port"
    if endpoint.is_file():
        active = endpoint.read_text()
        if active != str(args.port):
            hint = f"Use --port {active} before the command." if active.isdecimal() else "Check --port and --data-dir."
            raise Refused(f"This data directory is served on another port. {hint}")
    elif args.command == "start":
        raise Refused("The existing service is not ready. Retry start or use dashboard with a running older version.")
    if not token_file.is_file():
        raise Refused(f"Start the local service with '{prog} serve' first")
    headers = {"Authorization": "Bearer " + token_file.read_text()}
    method, body = "GET", None
    if args.command in {"dashboard", "start"}:
        method, path = "POST", "/api/dashboard/link"
    elif args.command == "run":
        argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
        if not argv:
            raise Refused("Expected run -- PROGRAM [ARG ...]")
        method, path = "POST", "/api/sessions"
        body = json.dumps({"workspace": str(args.workspace.resolve()), "argv": argv,
                           "capture_output": args.show_output})
        headers["Content-Type"] = "application/json"
    elif args.command == "processes":
        path = "/api/processes"
    elif args.command == "alert-rules":
        path = "/api/alert-rules"
        if args.session is not None:
            path += f"?session_id={args.session}"
    elif args.command in {"pause", "resume"}:
        method, path = "POST", f"/api/sessions/{args.id}/{args.command}"
    elif args.command == "stop":
        method, path = "POST", f"/api/sessions/{args.id}/stop?force={int(args.force)}"
    else:
        path = f"/api/{args.command}?after={args.after}&limit={args.limit}"
        if args.command == "events":
            path += f"&session_id={args.id}"
            if args.alerts:
                path += "&alerts=true"
    connection = http.client.HTTPConnection("127.0.0.1", args.port, timeout=5 if args.command == "start" else None)

    def exchange(method, body):
        connection.request(method, path, body, headers)
        response = connection.getresponse()
        payload = json.loads(response.read())
        if response.status >= 400:
            raise Refused(str(payload["detail"]))
        return payload

    try:
        payload = exchange(method, body)
        if args.command == "alert-rules" and (update := rule_update(args, payload)):
            headers["Content-Type"] = "application/json"
            payload = exchange("POST", json.dumps(update))
        if args.command == "start":
            show_dashboard(args.port, payload["ticket"], no_browser=args.no_browser)
        elif args.command == "dashboard":
            print(f"http://127.0.0.1:{args.port}/#{payload['ticket']}")
        else:
            print(json.dumps(payload, indent=2))
    finally:
        connection.close()


def dispatch(args, prog):
    if args.command == "proxy":
        from .mcp_proxy import run_proxy
        argv = args.argv[1:] if args.argv[:1] == ["--"] else args.argv
        sys.exit(run_proxy(args.data_dir, args.label, args.timeout, argv))
    if args.command == "mcp":
        try:
            from .mcp_server import serve_stdio
        except ModuleNotFoundError as exc:
            raise Refused("Install the MCP dependencies from requirements.txt") from exc
        serve_stdio(args.workspace, args.data_dir, args.include_diffs)
        return
    if args.command in {"serve", "start"}:
        try:
            from .api import serve
            from .supervisor import ServiceRunning
        except ModuleNotFoundError as exc:
            raise Refused("Install the service dependencies from requirements.txt") from exc

        def ready(ticket):
            from threading import Thread

            print("Keep this terminal open. Press Ctrl+C to stop the service.", file=sys.stderr)
            # Some browser launchers block until the window closes.
            Thread(target=show_dashboard, args=(args.port, ticket),
                   kwargs={"no_browser": args.no_browser}, daemon=True).start()

        try:
            serve(args.data_dir, args.port, args.allow_workspace, args.agent_path,
                  match_node_scripts=args.match_node_scripts,
                  on_ready=ready if args.command == "start" else None)
        except ServiceRunning:
            if args.command != "start":
                raise
            if args.allow_workspace or args.agent_path or args.match_node_scripts:
                raise Refused("Service already running. Restart it before changing launch settings.") from None
            request(args, prog)
        except KeyboardInterrupt:
            return
        return
    if args.command in {"run", "sessions", "events", "stop", "pause", "resume", "processes", "dashboard", "alert-rules"}:
        request(args, prog)
        return
    if args.command == "demo":
        demo()
        return
    if args.command in {"storage", "cleanup"}:
        from . import cleanup
        if args.command == "storage":
            print(json.dumps(cleanup.usage(args.data_dir), indent=2))
            return
        plan = cleanup.preview(args.data_dir, args.session)
        print(json.dumps(plan.summary, indent=2))
        if not (plan.summary["blobs"] or plan.summary["checkpoints"]):
            print("Nothing eligible for cleanup.")
        elif not args.apply:
            print("Preview only. Add --apply to review and confirm.")
        else:
            print(f"Store {str(args.data_dir.expanduser().resolve())!r}")
            warning = ("Permanently release the listed checkpoints. Their diffs, exports and undo "
                       "will be unavailable.\n" if args.session is not None else
                       "Permanently delete unreferenced content across all workspaces.\n")
            if confirm(warning):
                result = cleanup.execute(args.data_dir, plan)
                print(f"Cleanup complete. Removed {result['blobs']} files ({result['bytes']} bytes).")
            else:
                print("Cancelled. Storage unchanged.")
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
        elif args.command == "export":
            export_file(store, args.checkpoint, args.path, args.destination)
            print(f"Exported {args.path!r} to {str(args.destination)!r}")
        elif args.command == "undo":
            print(f"Workspace {str(args.workspace.resolve())!r}")
            if len(args.paths) > 1:
                print("Files are applied in order. A failure stops the batch and leaves earlier "
                      "changes in place. Check history for per-file results.")
            if undo_many(root, store, args.before, args.after, args.paths, confirm):
                for path in args.paths:
                    print(f"Verified recovery of {path!r}")
            else:
                print("Cancelled. No recovery applied.")


def main(prog="agentlens-rewind"):
    try:
        dispatch(parser(prog).parse_args(), prog)
    except (Refused, OSError, sqlite3.Error, subprocess.CalledProcessError, OverflowError,
            http.client.HTTPException, json.JSONDecodeError) as exc:
        sys.exit(f"AgentLens error - {exc}")
    except (EOFError, KeyboardInterrupt):
        sys.exit("Interrupted. Run history to check any pending recovery.")


if __name__ == "__main__":
    main("python3 -m agentlens")
