"""Optional end-to-end check with Playwright, Chromium and a built dashboard."""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def exercise(page, cli, tmp, external):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    link = subprocess.check_output([*cli, "start", "--no-browser"], text=True, timeout=15).strip()
    origin = link.split("#", 1)[0]

    def local_only(route):
        if route.request.url.startswith(origin):
            route.continue_()
        else:
            errors.append("Unexpected non-local request")
            route.abort()

    page.route("**/*", local_only)
    page.add_init_script("""
        window.WebSocket = class extends WebSocket {
            constructor(...args) {
                super(...args)
                if (this.url.endsWith("/output")) window.outputFeed = this
                else window.feed = this
            }
        }
    """)
    page.goto(origin)
    port = origin.split(":")[-1].strip("/")
    page.get_by_text(f"agentlens-rewind --port {port} start", exact=True).wait_for()
    page.goto(link)
    page.get_by_role("button", name="Alert rules").click()
    rules = page.get_by_role("dialog", name="Alert rules")
    threshold = rules.get_by_label("Many files changed threshold")
    threshold.fill("0")
    rules.get_by_role("button", name="Save rules").click()
    assert threshold.get_attribute("aria-invalid") == "true"
    threshold.fill("8")
    rules.get_by_role("button", name="Save rules").click()
    rules.get_by_text("Saved for new sessions.").wait_for()
    rules.locator("header button").click()
    page.get_by_role("button", name="External processes").click()
    page.get_by_text("Read only", exact=True).wait_for()
    row = page.locator(".process").filter(has_text=f"PID {external.pid} · Node script match")
    row.get_by_text("Gemini CLI", exact=True).wait_for()
    assert not row.locator("button").count()
    page.get_by_text("Node script matching is on", exact=True).click()
    assert "PRIVATE_NODE_TASK" not in page.locator("dialog").inner_text()
    page.set_viewport_size({"width": 360, "height": 820})
    assert page.locator("dialog section").evaluate("node => node.scrollWidth <= node.clientWidth")
    page.set_viewport_size({"width": 1280, "height": 800})
    external.terminate()
    external.wait(timeout=5)
    row.wait_for(state="detached")
    page.locator("dialog header button").click()
    page.get_by_role("button", name="Gemini CLI").click()
    assert page.locator("dialog button[aria-pressed=true]").inner_text().startswith("Gemini CLI")
    page.get_by_role("button", name="Cancel").click()
    page.locator(".intro button").click()
    page.get_by_text("Live feed", exact=True).wait_for()
    assert not page.evaluate("location.hash")
    page.get_by_role("button", name="Output").click()
    pane = page.get_by_label("Session output")
    pane.filter(has_text="Inspecting checkout files").wait_for()
    page.get_by_text("Streaming", exact=True).wait_for()
    page.get_by_role("button", name="Pause", exact=True).click()
    page.locator("h1 .badge.paused").wait_for()
    page.get_by_role("button", name="Resume", exact=True).click()
    page.locator("h1 .badge.running").wait_for()
    page.evaluate("window.feed.close()")
    page.evaluate("window.outputFeed.close()")
    page.get_by_text("Reconnecting", exact=True).wait_for()
    page.get_by_text("Reconnecting…", exact=True).wait_for()
    page.get_by_text("Live feed", exact=True).wait_for()
    page.get_by_text("Completed", exact=True).wait_for()
    page.get_by_text("Stream ended", exact=True).wait_for()
    assert pane.inner_text().count("Inspecting checkout files") == 1
    assert "Finished the demo edits." in pane.inner_text()
    page.reload()

    page.get_by_text("src/pricing.py", exact=True).click()
    page.get_by_text("Preview undo", exact=True).click()
    page.get_by_text("Overwrite file", exact=True).wait_for()
    note, = tmp.glob("agentlens-demo-*/src/pricing.py")
    note.write_text("manual edit")
    page.get_by_text("Overwrite file", exact=True).click()
    page.get_by_role("alert").wait_for()
    assert note.read_text() == "manual edit"
    with page.expect_download() as download:
        page.get_by_role("button", name="Download checkpoint", exact=False).click()
    copy = tmp / "pricing.backup"
    download.value.save_as(copy)
    assert copy.read_bytes() == b"def total(price, quantity):\n    return price * quantity\n"
    assert note.read_text() == "manual edit"
    page.locator("dialog header button").click()

    page.get_by_text("draft.txt", exact=True).click()
    page.get_by_text("Preview undo", exact=True).click()
    page.get_by_text("Restore file", exact=True).click()
    page.get_by_text("Undo verified for draft.txt").wait_for()
    assert (note.parents[1] / "draft.txt").read_text().startswith("Add a discount")
    page.get_by_text("Activity", exact=True).click()
    page.locator(".row").filter(has_text="Undo verified").wait_for()
    page.get_by_text("Exclusions", exact=False).first.click()
    page.get_by_text(".env.example", exact=True).wait_for()
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("button", name="Output").click()
    pane.filter(has_text="Finished the demo edits.").wait_for()
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    page.get_by_text("File changes", exact=True).click()
    page.get_by_text("src/pricing.py", exact=True).wait_for()
    assert page.evaluate("document.body.scrollWidth <= innerWidth")

    # Undo distinct changes from different checkpoint pairs. A late edit to
    # the last file must leave the first one intact.
    config = note.parents[1] / "config.json"
    added = note.parents[1] / "tests/test_pricing.py"
    edited = config.read_bytes()
    page.get_by_role("checkbox", name="Select tests/test_pricing.py").check()
    page.get_by_role("checkbox", name="Select config.json").check()
    page.get_by_role("button", name="Review undo").click()
    dialog = page.get_by_role("dialog")
    dialog.locator(".patch").filter(has_text="-def test_discount").wait_for()
    dialog.get_by_role("button", name="Overwrite config.json").click()
    dialog.locator(".patch").filter(has_text='+  "currency": "USD"').wait_for()
    assert dialog.locator("section").evaluate("node => node.scrollWidth <= node.clientWidth")
    dialog.get_by_role("button", name="Back to selection").click()
    assert config.read_bytes() == edited and added.exists()
    page.get_by_role("button", name="Review undo").click()
    dialog.get_by_role("button", name="Undo 2 files").wait_for()
    config.write_text("manual edit")
    dialog.get_by_role("button", name="Undo 2 files").click()
    dialog.get_by_role("alert").filter(has_text="config.json").wait_for()
    assert config.read_text() == "manual edit" and added.exists()
    dialog.get_by_role("button", name="Back to selection").click()
    config.write_bytes(edited)
    page.get_by_role("button", name="Review undo").click()
    dialog.get_by_role("button", name="Undo 2 files").click()
    page.get_by_text("Undo verified for 2 files").wait_for()
    assert not added.exists() and json.loads(config.read_text()) == {"currency": "USD"}
    assert note.read_text() == "manual edit"
    assert not page.locator(".pick-row input:checked").count()

    page.get_by_role("button", name="New session").click()
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Gemini CLI").click()
    assert dialog.get_by_role("button", name="Claude Code").is_disabled()
    project = tmp / "second project"
    dialog.get_by_label("Workspace").select_option(str(project))
    dialog.get_by_label("Task").fill("Create a report")
    capture = dialog.get_by_label("Show live output")
    assert not capture.is_checked()
    capture.check()
    dialog.get_by_role("button", name="Review launch").click()
    dialog.get_by_text(str(project), exact=True).wait_for()
    dialog.get_by_text("Output shared with all connected dashboards.").wait_for()
    assert dialog.evaluate("node => node.scrollWidth <= node.clientWidth")
    dialog.get_by_role("button", name="Back").click()
    assert dialog.get_by_label("Task").input_value() == "Create a report"
    assert capture.is_checked()
    assert not list(project.iterdir())
    page.set_viewport_size({"width": 1280, "height": 800})
    dialog.get_by_role("button", name="Review launch").click()
    dialog.get_by_role("button", name="Start session").click()
    page.locator("h1").filter(has_text="Gemini CLI").wait_for()
    page.get_by_text("Exited", exact=True).first.wait_for()
    page.get_by_role("button", name="Output").click()
    page.get_by_text("Stream ended", exact=True).wait_for()
    assert pane.locator(".stdout").inner_text().strip() == "<b>report</b>"
    assert not pane.locator("b").count()
    assert pane.locator(".stderr").inner_text().strip() == "sample warning"
    page.get_by_role("button", name="File changes").click()
    page.get_by_text("report.txt", exact=True).click()
    page.get_by_text("Preview undo", exact=True).wait_for()
    assert (project / "report.txt").read_text() == "Create a report"
    assert not list((tmp / "first").iterdir())
    page.locator("dialog header button").click()
    page.get_by_role("button", name="Local storage").click()
    dialog.get_by_role("button", name="Review unused content").click()
    dialog.get_by_text("Nothing eligible for cleanup.").wait_for()
    dialog.get_by_role("button", name="Cancel").click()
    dialog.get_by_role("button", name="Review session #").click()
    dialog.get_by_text(str(project), exact=True).wait_for()
    dialog.get_by_role("button", name="Cancel").click()
    dialog.get_by_role("button", name="Review session #").click()
    page.set_viewport_size({"width": 360, "height": 820})
    dialog.get_by_text(str(project), exact=True).wait_for()
    assert dialog.locator("section").evaluate("node => node.scrollWidth <= node.clientWidth")
    dialog.get_by_role("button", name="Release checkpoints").click()
    dialog.get_by_text("Cleanup complete.", exact=False).wait_for()
    dialog.get_by_role("button", name="Close").click()
    page.get_by_text("Released", exact=True).wait_for()
    assert not page.get_by_role("button", name="report.txt").count()
    assert (project / "report.txt").read_text() == "Create a report"
    page.set_viewport_size({"width": 1280, "height": 800})
    page.get_by_role("button", name="New session").click()
    assert not capture.is_checked()
    dialog.get_by_label("Task").fill("Test the default output setting")
    dialog.get_by_role("button", name="Review launch").click()
    dialog.get_by_text("Terminal output will be discarded.").wait_for()
    dialog.get_by_role("button", name="Start session").click()
    page.locator("h1").filter(has_text="Codex").wait_for()
    page.get_by_role("button", name="Output").click()
    page.get_by_text("No output available", exact=True).wait_for()
    assert not pane.count()
    page.get_by_role("button", name="Tool calls").click()
    page.get_by_text("No MCP proxy recorded", exact=False).wait_for()

    demo = Path(__file__).resolve().parents[1] / "scripts" / "demo_proxy.py"
    project = tmp / "MCP sample"
    project.mkdir()
    session = json.loads(subprocess.check_output([
        *cli, "--workspace", project, "run", "--", os.path.abspath(cli[0]),
        "-I", demo, "--data-dir", tmp / "history",
    ]))
    page.locator(".sessions button").filter(has_text="MCP sample").click()
    page.get_by_role("button", name="Tool calls").click()
    page.locator("nav b").filter(has_text="2").wait_for()
    page.locator(".row.tool").filter(has_text="get_session_history").wait_for()
    assert page.locator(".row.tool:not(.headings)").count() == 2
    assert page.locator(".row.tool .badge.created").count() == 2
    assert "list_agents" in page.locator(".panel").inner_text()
    page.reload()
    page.get_by_role("button", name="Tool calls").click()
    page.locator(".row.tool").filter(has_text="local-history").first.wait_for()
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert page.locator("nav").evaluate("node => node.scrollWidth <= node.clientWidth")
    assert session["id"] == int(page.evaluate("sessionStorage.selection"))
    page.get_by_role("button", name="Alerts", exact=True).click()
    page.get_by_text("No alerts recorded for this session.").wait_for()
    page.set_viewport_size({"width": 1280, "height": 800})
    sample = tmp / "Alert sample"
    sample.mkdir()
    subprocess.check_output([
        *cli, "--workspace", sample, "run", "--", os.path.abspath(cli[0]),
        "-I", demo, "--data-dir", tmp / "history", "--alerts",
    ])
    page.locator(".sessions button").filter(has_text="Alert sample").click()
    page.get_by_text("2 alerts in this session").wait_for()
    page.locator(".alert-bar button").click()
    page.get_by_text("Possible tool loop", exact=True).wait_for()
    page.locator("nav").get_by_role("button", name="Alerts").click()
    failure = page.locator(".alert-row").filter(has_text="Repeated tool failures")
    source = failure.get_by_role("button").inner_text().split("#")[-1].strip()
    failure.get_by_role("button").click()
    page.locator(".row.tool .badge.interrupted").first.wait_for()
    assert page.locator(".row.tool .muted").first.inner_text() == "#" + source
    page.get_by_role("button", name="Latest").click()
    page.locator(".row.tool .badge.created").first.wait_for()
    assert page.locator(".row.tool .muted").first.inner_text() != "#" + source
    page.reload()
    page.locator("nav").get_by_role("button", name="Alerts").click()
    page.get_by_text("Repeated tool failures", exact=True).wait_for()
    page.set_viewport_size({"width": 360, "height": 820})
    page.get_by_role("button", name="Session rules").click()
    threshold.wait_for()
    assert threshold.input_value() == "8" and threshold.is_disabled()
    rules.get_by_role("button", name="New sessions").click()
    assert rules.locator("section").evaluate("node => node.scrollWidth <= node.clientWidth")
    rules.get_by_label("Possible tool loop", exact=True).uncheck()
    rules.get_by_role("button", name="Discard").click()
    page.get_by_role("button", name="Session rules").click()
    rules.get_by_role("button", name="New sessions").click()
    assert rules.get_by_label("Possible tool loop", exact=True).is_checked()
    rules.locator("header button").click()
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert page.locator("nav").evaluate("node => node.scrollWidth <= node.clientWidth")
    page.set_viewport_size({"width": 1280, "height": 800})
    bulk = tmp / "Paged changes"
    bulk.mkdir()
    subprocess.check_output([
        *cli, "--workspace", bulk, "run", "--", os.path.abspath(cli[0]), "-I", "-c",
        "from pathlib import Path; [Path(f'item-{i:02}').touch() for i in range(12)]",
    ])
    page.locator(".sessions button").filter(has_text="Paged changes").click()
    page.get_by_text("1 alert in this session").wait_for()
    page.get_by_role("button", name="Alert rules").click()
    rules.get_by_role("button", name="Defaults").click()
    assert threshold.input_value() == "50"
    rules.get_by_role("button", name="Save rules").click()
    rules.get_by_text("Saved for new sessions.").wait_for()
    rules.get_by_role("button", name="Session #").click()
    assert threshold.input_value() == "8" and threshold.is_disabled()
    rules.locator("header button").click()
    page.get_by_role("button", name="Select page").click()
    page.get_by_text("10 of 50 selected").wait_for()
    page.locator(".panel .pager").get_by_role("button", name="Older").click()
    page.get_by_role("checkbox", name="Select item-00").check()
    page.get_by_text("11 of 50 selected").wait_for()
    page.get_by_role("button", name="Review undo").click()
    dialog.get_by_role("button", name="Undo 11 files").click()
    page.get_by_text("Undo verified for 11 files").wait_for()
    assert [item.name for item in bulk.iterdir()] == ["item-01"]

    # Exercise the Mac capability response in Chromium on the Linux runner.
    def mac_catalog(route):
        response = route.fetch()
        catalog = response.json()
        catalog["capabilities"] = {"pause": False, "discovery": False}
        route.fulfill(response=response, json=catalog)

    page.route(origin + "api/agents", mac_catalog)
    page.reload()
    page.get_by_text("macOS preview", exact=False).wait_for()
    assert not page.get_by_role("button", name="External processes").count()
    page.get_by_role("button", name="Run demo").click()
    page.get_by_role("button", name="Stop", exact=True).wait_for()
    assert not page.get_by_role("button", name="Pause", exact=True).count()
    page.locator("h1 .badge.exited").wait_for()
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        cli = [os.getenv("AGENTLENS_PYTHON", sys.executable), "-m", "agentlens", "--port", port,
               "--data-dir", str(Path(tmp) / "history")]
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        first, second = Path(tmp) / "first", Path(tmp) / "second project"
        first.mkdir()
        second.mkdir()
        stub = Path(tmp) / "codex"
        stub.write_text("#!/bin/sh\necho '<b>report</b>'\necho 'sample warning' >&2\n")
        stub.chmod(0o700)
        shutil.copy(shutil.which("node"), Path(tmp) / "node")
        script = Path(tmp) / "entry.cjs"
        script.write_text("""#!/usr/bin/env node
if (process.argv[2] === '-p') {
  require('node:fs').writeFileSync('report.txt', process.argv[3])
  console.log('<b>report</b>')
  console.error('sample warning')
} else {
  setTimeout(() => {}, 60000)
}
""")
        script.chmod(0o700)
        gemini = Path(tmp) / "gemini"
        gemini.symlink_to(script)
        env = {**os.environ, "TMPDIR": tmp, "PATH": tmp}
        server = subprocess.Popen([*cli, "serve", "--allow-workspace", first,
                                   "--allow-workspace", second, "--match-node-scripts"], env=env)
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError("Service exited during startup")
                try:
                    with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(.05)
            with subprocess.Popen([gemini, "PRIVATE_NODE_TASK"], cwd=tmp, env=env) as external:
                try:
                    exercise(browser.new_page(), cli, Path(tmp), external)
                finally:
                    if external.poll() is None:
                        external.terminate()
            print("Dashboard smoke test passed")
        finally:
            browser.close()
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
