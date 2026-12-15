"""Per-rollout local Chromium + static HTTP server helper.

Spawns an ephemeral local HTTP server + headless Chromium instance for a single
rollout and tears both down in __exit__. Used by Step 02 (--with-browser) to
give the agent real DOM/console/layout feedback — and to illustrate why managing
per-rollout browser setup & teardown locally gets painful at scale (-> Harbor).
"""

import base64
import json
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from playwright.sync_api import sync_playwright

MACOS_CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return


class RolloutBrowser:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._pw = None
        self._browser = None
        self._shot_count = 0

    def __enter__(self) -> "RolloutBrowser":
        handler = partial(_QuietHandler, directory=str(self.workspace))
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self._port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

        self._pw = sync_playwright().start()
        launch_kwargs: dict[str, Any] = {"headless": True}
        if MACOS_CHROME.exists():
            launch_kwargs["executable_path"] = str(MACOS_CHROME)
        self._browser = self._pw.chromium.launch(**launch_kwargs)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()
        if self._server:
            self._server.shutdown()
            self._server.server_close()

    def capture_screenshot(self, out_path: Path, viewport: str = "desktop") -> None:
        width, height = (390, 844) if viewport == "mobile" else (1280, 800)
        context = self._browser.new_context(viewport={"width": width, "height": height})
        page = context.new_page()
        try:
            page.goto(f"http://127.0.0.1:{self._port}/index.html", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(300)
            page.screenshot(path=str(out_path), full_page=False)
        finally:
            context.close()

    def inspect_page(self, viewport: str = "desktop") -> tuple[str, str | None, str | None]:
        index_path = self.workspace / "index.html"
        if not index_path.exists():
            return "Error: index.html does not exist yet.", None, None

        width, height = (390, 844) if viewport == "mobile" else (1280, 800)
        console_errors: list[str] = []
        page_errors: list[str] = []

        context = self._browser.new_context(viewport={"width": width, "height": height})
        page = context.new_page()
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        try:
            page.goto(f"http://127.0.0.1:{self._port}/index.html", wait_until="networkidle", timeout=15000)
            page.wait_for_timeout(300)

            self._shot_count += 1
            shot_name = f"browser_{viewport}_{self._shot_count}.png"
            shot_path = self.workspace / shot_name
            page.screenshot(path=str(shot_path), full_page=False)
            b64_png = base64.b64encode(shot_path.read_bytes()).decode("ascii")

            metrics = page.evaluate(
                """() => {
                const bodyStyle = getComputedStyle(document.body);
                const h1 = document.querySelector("h1");
                const h1Style = h1 ? getComputedStyle(h1) : null;
                const h1Rect = h1 ? h1.getBoundingClientRect() : null;
                const navLinks = Array.from(document.querySelectorAll("nav a, header a, nav button"));
                const navOverflow = navLinks.some(el => el.getBoundingClientRect().right > window.innerWidth - 4);
                return {
                    title: document.title,
                    inner_width: window.innerWidth,
                    scroll_width: document.documentElement.scrollWidth,
                    has_horizontal_overflow: document.documentElement.scrollWidth > window.innerWidth + 1,
                    body_font: bodyStyle.fontFamily,
                    body_bg: bodyStyle.backgroundColor,
                    h1_text: h1 ? h1.textContent.trim() : null,
                    h1_font: h1Style ? h1Style.fontFamily : null,
                    h1_lines_approx: h1Rect && h1Style ? Math.round(h1Rect.height / (parseFloat(h1Style.lineHeight) || parseFloat(h1Style.fontSize) * 1.2)) : 0,
                    nav_right_overflow: navOverflow,
                    button_count: document.querySelectorAll("button").length,
                    svg_count: document.querySelectorAll("svg").length,
                    has_main_landmark: Boolean(document.querySelector("main")),
                };
            }"""
            )

            report = {
                "viewport": f"{viewport} ({width}x{height})",
                "screenshot": shot_name,
                "console_errors": console_errors,
                "page_errors": page_errors,
                "metrics": metrics,
            }
            return json.dumps(report, indent=2), shot_name, b64_png
        finally:
            context.close()
