"""
Muse Control Room — Local Desktop App & HTTP Server.
Works both as a standalone Windows .exe (via PyInstaller + PyWebView/Edge --app)
and directly via `python src/app.py`.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import urllib.request
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

if getattr(sys, "frozen", False):
    BUNDLE_ROOT = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    DATA_ROOT = Path(sys.executable).resolve().parent / "data"
else:
    BUNDLE_ROOT = Path(__file__).resolve().parent.parent
    DATA_ROOT = BUNDLE_ROOT / "data"

SRC_ROOT = BUNDLE_ROOT / "src"
UI_FILE = BUNDLE_ROOT / "ui" / "index.html"
sys.path.insert(0, str(SRC_ROOT))

from researcher import run_research
from synthesizer import synthesize_briefing

HOST = "127.0.0.1"
PORT = 8787
RUN_LOCK = threading.Lock()


def ensure_data_files() -> None:
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    for name in ("pages.json", "config.example.json"):
        target = DATA_ROOT / name
        bundled = BUNDLE_ROOT / "data" / name
        if not target.exists() and bundled.exists():
            shutil.copy2(bundled, target)
    cfg = DATA_ROOT / "config.json"
    if not cfg.exists():
        ex = DATA_ROOT / "config.example.json"
        if ex.exists():
            shutil.copy2(ex, cfg)


def read_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class ControlHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        return

    def _send_json(self, code: int, payload: Any) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        if self.path in ("/", "/index.html"):
            html = UI_FILE.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)
            return

        if self.path == "/api/state":
            pages_doc = read_json(DATA_ROOT / "pages.json", {"global_rules": [], "pages": []})
            config = read_json(DATA_ROOT / "config.json", {})
            briefing = read_json(DATA_ROOT / "latest_briefing.json", None)
            self._send_json(200, {
                "pages_doc": pages_doc,
                "config": config,
                "briefing": briefing,
            })
            return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        try:
            body = self._read_body()
        except Exception as exc:
            self._send_json(400, {"error": f"Invalid JSON: {exc}"})
            return

        if self.path == "/api/config":
            write_json(DATA_ROOT / "config.json", body)
            self._send_json(200, {"ok": True})
            return

        if self.path == "/api/pages":
            write_json(DATA_ROOT / "pages.json", body)
            self._send_json(200, {"ok": True})
            return

        if self.path == "/api/sync":
            config = read_json(DATA_ROOT / "config.json", {})
            sync_url = (body.get("url") or config.get("github_briefing_url") or "").strip()
            gh_token = (body.get("github_token") or config.get("github_token") or "").strip()
            if not sync_url:
                self._send_json(400, {"error": "No GitHub briefing URL configured in Settings."})
                return
            try:
                headers = {"User-Agent": "Researcher/1.0"}
                if gh_token:
                    headers["Authorization"] = f"Bearer {gh_token}"
                req = urllib.request.Request(sync_url, headers=headers)
                with urllib.request.urlopen(req, timeout=15) as resp:
                    briefing = json.loads(resp.read().decode("utf-8"))
                write_json(DATA_ROOT / "latest_briefing.json", briefing)
                self._send_json(200, {"ok": True, "briefing": briefing})
            except Exception as exc:
                self._send_json(502, {"error": f"Sync failed: {exc}"})
            return

        if self.path == "/api/run":
            if not RUN_LOCK.acquire(blocking=False):
                self._send_json(409, {"error": "A research run is already in progress."})
                return
            try:
                pages_doc = read_json(DATA_ROOT / "pages.json", {"global_rules": [], "pages": []})
                config = read_json(DATA_ROOT / "config.json", {})
                only_page_id = body.get("page_id") or None

                all_pages = pages_doc.get("pages", [])
                research_pages = [p for p in all_pages if not only_page_id or p["id"] == only_page_id]
                research = run_research(research_pages, config)
                new_briefing = synthesize_briefing(
                    all_pages,
                    pages_doc.get("global_rules", []),
                    research,
                    config,
                    only_page_id=only_page_id,
                )

                # If running for a single page, merge into existing briefing
                if only_page_id:
                    existing = read_json(DATA_ROOT / "latest_briefing.json", None)
                    if existing and existing.get("pages"):
                        merged = [p for p in existing["pages"] if p["page_id"] != only_page_id]
                        merged.extend(new_briefing["pages"])
                        new_briefing["pages"] = merged

                write_json(DATA_ROOT / "latest_briefing.json", new_briefing)
                self._send_json(200, {"ok": True, "briefing": new_briefing})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})
            finally:
                RUN_LOCK.release()
            return

        self._send_json(404, {"error": "Not found"})


def _open_app_window(url: str) -> None:
    try:
        import webview  # type: ignore

        webview.create_window("Researcher", url, width=1360, height=860, background_color="#070b12")
        webview.start()
        return
    except Exception:
        pass

    # Fallback: launch Edge or Chrome in native --app= window mode
    candidates = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    ]
    for exe in candidates:
        if os.path.exists(exe):
            subprocess.Popen([exe, f"--app={url}", "--window-size=1360,860"])
            return
    webbrowser.open(url)


def main() -> None:
    ensure_data_files()
    server = ThreadingHTTPServer((HOST, PORT), ControlHandler)
    url = f"http://{HOST}:{PORT}"
    print(f"Researcher running at {url}")

    if "--headless" in sys.argv:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            server.shutdown()
        return

    threading.Thread(target=server.serve_forever, daemon=True).start()
    _open_app_window(url)

    # If webview closed, exit cleanly; if Edge --app= launched asynchronously, keep server alive until Ctrl+C
    try:
        import webview  # noqa: F401
    except Exception:
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
    server.shutdown()


if __name__ == "__main__":
    main()
