"""Optional end-to-end check with Playwright, Chromium and a built dashboard."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def exercise(page, cli, tmp):
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    link = subprocess.check_output([*cli, "dashboard"], text=True).strip()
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
    page.goto(link)
    page.get_by_role("button", name="External processes").click()
    page.get_by_text("Read only", exact=True).wait_for()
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
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert page.locator("nav").evaluate("node => node.scrollWidth <= node.clientWidth")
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
        for name in ("codex", "gemini"):
            stub = Path(tmp) / name
            stub.write_text("#!/bin/sh\nprintf '%s' \"$2\" > report.txt\n"
                            "echo '<b>report</b>'\necho 'sample warning' >&2\n")
            stub.chmod(0o700)
        server = subprocess.Popen([*cli, "serve", "--allow-workspace", first,
                                   "--allow-workspace", second],
                                  env={**os.environ, "TMPDIR": tmp, "PATH": tmp})
        try:
            for _ in range(150):
                if server.poll() is not None:
                    raise RuntimeError("Service exited during startup")
                try:
                    with socket.create_connection(("127.0.0.1", int(port)), timeout=1):
                        break
                except ConnectionRefusedError:
                    time.sleep(.05)
            exercise(browser.new_page(), cli, Path(tmp))
            print("Dashboard smoke test passed")
        finally:
            browser.close()
            server.terminate()
            server.wait(timeout=10)


if __name__ == "__main__":
    main()
