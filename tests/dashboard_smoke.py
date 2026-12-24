"""Optional end-to-end check with Playwright, Chromium and a built dashboard."""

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
                window.feed = this
            }
        }
    """)
    page.goto(link)
    page.locator(".intro button").click()
    page.get_by_text("Live feed", exact=True).wait_for()
    assert not page.evaluate("location.hash")
    page.evaluate("window.feed.close()")
    page.get_by_text("Reconnecting", exact=True).wait_for()
    page.get_by_text("Live feed", exact=True).wait_for()
    page.get_by_text("Completed", exact=True).wait_for()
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
    page.get_by_text("File changes", exact=True).click()
    page.get_by_text("src/pricing.py", exact=True).wait_for()
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    assert not errors, errors


def main():
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        cli = [os.getenv("AGENTLENS_PYTHON", sys.executable), "-m", "agentlens", "--port", port,
               "--data-dir", str(Path(tmp) / "history")]
        browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH"))
        server = subprocess.Popen([*cli, "serve"], env={**os.environ, "TMPDIR": tmp})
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
