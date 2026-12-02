#!/usr/bin/env python3
"""
NebulaFocus — Zero-Dependency Local HTTP Server (`server.py`).

Serves the 3D Nebula Attention Widget and persists all changes to local `projects.json`.
Endpoints:
  - GET  /                    : Serves `ui_template.html` hydrated with current `projects.json`
  - GET  /api/snapshot        : Returns scored snapshot JSON
  - POST /api/refresh         : Reloads `projects.json` from disk
  - POST /api/override        : Updates tier / blocker / note on an existing item
  - POST /api/project         : Creates or updates an item in `projects.json`
  - POST /api/project/delete  : Deletes an item by `id` from `projects.json`
  - POST /api/import          : Replaces `projects.json` with uploaded JSON
  - GET  /api/export          : Downloads raw `projects.json`
  - POST /api/reset           : Restores the 15 default sample items
  - GET  /api/resize|move|track : Win32 native overlay window controls
  - GET  /healthz             : Health telemetry
"""

from __future__ import annotations

import argparse
import ctypes
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import sys
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlparse

import local_store

LOG = logging.getLogger("nebula_focus.server")


def _find_hud_hwnd_win32() -> int:
    if sys.platform != "win32":
        return 0
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int

    matched: list[int] = []

    def _enum_cb(hwnd: int, _lparam: int) -> bool:
        if not hwnd or not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value
        if "NEBULA-FOCUS Overlay" in title or "NEBULA · FOCUS" in title:
            matched.append(int(hwnd))
            return False
        return True

    cb = WNDENUMPROC(_enum_cb)
    user32.EnumWindows(cb, 0)
    return matched[0] if matched else 0


def win32_adjust_hud_window(
    width: int | None = None,
    height: int | None = None,
    dx: int = 0,
    dy: int = 0,
) -> dict[str, Any]:
    """64-bit safe Win32 window resize/move."""
    if sys.platform != "win32":
        return {"ok": False, "reason": "not_win32"}
    from ctypes import wintypes

    hwnd = _find_hud_hwnd_win32()
    if not hwnd:
        return {"ok": False, "reason": "hwnd_not_found"}

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsZoomed.argtypes = [wintypes.HWND]
    user32.IsZoomed.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowRect.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL

    if user32.IsZoomed(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE

    rect = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(rect))
    cur_w = max(360, int(rect.right - rect.left))
    cur_h = max(320, int(rect.bottom - rect.top))
    new_x = int(rect.left) + int(dx)
    new_y = int(rect.top) + int(dy)
    new_w = max(360, int(width)) if width is not None else cur_w
    new_h = max(320, int(height)) if height is not None else cur_h

    user32.SetWindowPos(hwnd, None, new_x, new_y, new_w, new_h, 0x0014)
    return {"ok": True, "hwnd": hwnd, "x": new_x, "y": new_y, "w": new_w, "h": new_h}


def win32_start_mouse_track(mode: str = "drag") -> dict[str, Any]:
    """Native 100Hz Win32 physical cursor tracker for frameless drag/resize."""
    if sys.platform != "win32":
        return {"ok": False, "reason": "not_win32"}
    from ctypes import wintypes

    hwnd = _find_hud_hwnd_win32()
    if not hwnd:
        return {"ok": False, "reason": "hwnd_not_found"}

    def _track() -> None:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.IsZoomed.argtypes = [wintypes.HWND]
        user32.IsZoomed.restype = wintypes.BOOL
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        user32.GetWindowRect.restype = wintypes.BOOL
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
        user32.GetCursorPos.restype = wintypes.BOOL
        user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        user32.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

        if user32.IsZoomed(hwnd):
            user32.ShowWindow(hwnd, 9)

        rc0 = wintypes.RECT()
        pt0 = wintypes.POINT()
        user32.GetWindowRect(hwnd, ctypes.byref(rc0))
        user32.GetCursorPos(ctypes.byref(pt0))

        x0, y0 = int(rc0.left), int(rc0.top)
        w0, h0 = max(360, int(rc0.right - rc0.left)), max(320, int(rc0.bottom - rc0.top))
        bx, by = int(pt0.x), int(pt0.y)

        deadline = time.time() + 30.0
        while time.time() < deadline:
            if (user32.GetAsyncKeyState(0x01) & 0x8000) == 0:
                break
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            dx = int(pt.x) - bx
            dy = int(pt.y) - by

            nx, ny, nw, nh = x0, y0, w0, h0
            if mode == "drag":
                nx = x0 + dx
                ny = y0 + dy
            else:
                if "e" in mode:
                    nw = max(380, w0 + dx)
                if "s" in mode:
                    nh = max(340, h0 + dy)
                if "w" in mode:
                    nw = max(380, w0 - dx)
                    nx = x0 + (w0 - nw)
                if "n" in mode:
                    nh = max(340, h0 - dy)
                    ny = y0 + (h0 - nh)

            user32.SetWindowPos(hwnd, None, nx, ny, nw, nh, 0x0014)
            time.sleep(0.01)

    threading.Thread(target=_track, name=f"win32-track-{mode}", daemon=True).start()
    return {"ok": True, "hwnd": hwnd, "mode": mode}


class LocalStateStore:
    """Thread-safe local JSON state manager."""

    def __init__(
        self,
        projects_path: Path = local_store.DEFAULT_PROJECTS_PATH,
        template_path: Path = local_store.DEFAULT_TEMPLATE_PATH,
        hud_html_path: Path = local_store.DEFAULT_LOCAL_HUD_HTML_PATH,
    ) -> None:
        self.projects_path = projects_path
        self.template_path = template_path
        self.hud_html_path = hud_html_path
        self._lock = threading.RLock()
        self._snapshot: dict[str, Any] | None = None

    def _sync_standalone_html(self, snap: dict[str, Any]) -> None:
        if self.template_path.is_file():
            local_store.render_standalone_html(
                snap,
                template_path=self.template_path,
                output_path=self.hud_html_path,
            )

    def reload_now(self) -> dict[str, Any]:
        with self._lock:
            snap = local_store.load_snapshot(self.projects_path)
            self._snapshot = snap
            self._sync_standalone_html(snap)
            return snap

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            if self._snapshot is not None:
                return self._snapshot
        return self.reload_now()

    def apply_override(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            snap = local_store.apply_override(payload, path=self.projects_path)
            self._snapshot = snap
            self._sync_standalone_html(snap)
            return snap

    def upsert_project(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            snap = local_store.upsert_project(payload, path=self.projects_path)
            self._snapshot = snap
            self._sync_standalone_html(snap)
            return snap

    def delete_project(self, project_id: str) -> dict[str, Any]:
        with self._lock:
            snap = local_store.delete_project(project_id, path=self.projects_path)
            self._snapshot = snap
            self._sync_standalone_html(snap)
            return snap

    def import_data(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            snap = local_store.import_data(payload, path=self.projects_path)
            self._snapshot = snap
            self._sync_standalone_html(snap)
            return snap

    def export_raw(self) -> dict[str, Any]:
        with self._lock:
            return local_store.load_raw_data(self.projects_path)

    def reset_sample(self) -> dict[str, Any]:
        with self._lock:
            snap = local_store.reset_sample_data(self.projects_path)
            self._snapshot = snap
            self._sync_standalone_html(snap)
            return snap

    def render_index_html(self) -> str:
        snap = self.get_snapshot()
        return local_store.render_standalone_html(snap, template_path=self.template_path, output_path=None)


def make_handler_class(store: LocalStateStore) -> type[BaseHTTPRequestHandler]:
    class NebulaHTTPHandler(BaseHTTPRequestHandler):
        def _send_json(self, data: Any, status: int = HTTPStatus.OK) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _send_html(self, html_text: str, status: int = HTTPStatus.OK) -> None:
            raw = html_text.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(raw)

        def _read_json_body(self, max_bytes: int = 524288) -> dict[str, Any]:
            content_len = int(self.headers.get("Content-Length") or 0)
            if content_len <= 0 or content_len > max_bytes:
                raise ValueError("Invalid request body size")
            body = self.rfile.read(content_len)
            parsed = json.loads(body.decode("utf-8"))
            if not isinstance(parsed, dict):
                raise ValueError("JSON body must be an object")
            return parsed

        def _allowed_hosts(self) -> set[str]:
            port = self.server.server_address[1]
            return {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}

        def _request_allowed(self, write: bool) -> bool:
            """Only this machine's own UI may use the API.

            - Host must be the loopback address (blocks DNS-rebinding attacks).
            - Writes must not come from another website (blocks cross-site requests
              that could wipe or replace your tasks). Local tools that send no
              Origin header (e.g. the desktop overlay) are allowed.
            """
            if (self.headers.get("Host") or "").lower() not in self._allowed_hosts():
                return False
            if write:
                origin = (self.headers.get("Origin") or "").lower()
                if origin and origin not in {f"http://{h}" for h in self._allowed_hosts()}:
                    return False
                fetch_site = (self.headers.get("Sec-Fetch-Site") or "").lower()
                if fetch_site and fetch_site not in ("same-origin", "none"):
                    return False
            return True

        def _reject(self) -> None:
            self._send_json({"error": "Forbidden: NebulaFocus only accepts requests from its own local UI"}, status=HTTPStatus.FORBIDDEN)

        def do_OPTIONS(self) -> None:  # noqa: N802
            # Same-origin UI never needs CORS preflight; grant nothing to other sites.
            self.send_response(HTTPStatus.FORBIDDEN)
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:  # noqa: N802
            if not self._request_allowed(write=False):
                self._reject()
                return
            parsed = urlparse(self.path)
            route = parsed.path

            if route in ("/", "/index.html", "/nebula_focus.html"):
                try:
                    html = store.render_index_html()
                except OSError as exc:
                    self._send_json({"error": f"Template error: {exc}"}, status=HTTPStatus.INTERNAL_SERVER_ERROR)
                    return
                self._send_html(html)
                return

            if route == "/api/snapshot":
                self._send_json(store.get_snapshot())
                return

            if route == "/api/refresh":
                self._send_json(store.reload_now())
                return

            if route == "/api/export":
                self._send_json(store.export_raw())
                return

            if route == "/api/resize":
                qs = parse_qs(parsed.query)
                w = int((qs.get("w") or ["1100"])[0])
                h = int((qs.get("h") or ["680"])[0])
                self._send_json(win32_adjust_hud_window(width=w, height=h))
                return

            if route == "/api/move":
                qs = parse_qs(parsed.query)
                dx = int((qs.get("dx") or ["0"])[0])
                dy = int((qs.get("dy") or ["0"])[0])
                self._send_json(win32_adjust_hud_window(dx=dx, dy=dy))
                return

            if route == "/api/track":
                qs = parse_qs(parsed.query)
                mode = (qs.get("mode") or ["drag"])[0]
                self._send_json(win32_start_mouse_track(mode=mode))
                return

            if route == "/healthz":
                snap = store.get_snapshot()
                self._send_json(
                    {
                        "status": "ok",
                        "mode": "local_json",
                        "generated_at_utc": snap.get("generated_at_utc"),
                        "total_projects": snap.get("meta", {}).get("total_projects", 0),
                    }
                )
                return

            self._send_json({"error": f"Not found: {route}"}, status=HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:  # noqa: N802
            if not self._request_allowed(write=True):
                self._reject()
                return
            parsed = urlparse(self.path)
            route = parsed.path

            if route == "/api/shutdown":
                # Used by the desktop overlay so Ctrl+Alt+Q also stops this background server.
                self._send_json({"ok": True})
                threading.Thread(target=self.server.shutdown, name="nebula-shutdown", daemon=True).start()
                return

            if route == "/api/refresh":
                self._send_json(store.reload_now())
                return

            if route == "/api/reset":
                self._send_json(store.reset_sample())
                return

            try:
                if route == "/api/override":
                    payload = self._read_json_body()
                    self._send_json(store.apply_override(payload))
                    return

                if route == "/api/project":
                    payload = self._read_json_body()
                    self._send_json(store.upsert_project(payload))
                    return

                if route == "/api/project/delete":
                    payload = self._read_json_body()
                    self._send_json(store.delete_project(str(payload.get("id") or "")))
                    return

                if route == "/api/import":
                    payload = self._read_json_body(max_bytes=2 * 1024 * 1024)
                    self._send_json(store.import_data(payload))
                    return
            except (json.JSONDecodeError, ValueError) as exc:
                self._send_json({"error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
                return

            self._send_json({"error": f"Not found: {route}"}, status=HTTPStatus.NOT_FOUND)

        def log_message(self, fmt: str, *args: Any) -> None:
            LOG.info("%s - %s", self.address_string(), fmt % args)

    return NebulaHTTPHandler


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NebulaFocus Local HTTP Server")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8765")), help="Port (default: 8765)")
    parser.add_argument("--data", type=Path, default=local_store.DEFAULT_PROJECTS_PATH, help="Path to projects.json")
    parser.add_argument("--log-file", default=str(local_store.BASE_DIR / "server.log"), help="Log file path")
    args = parser.parse_args(argv)

    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if args.log_file:
        handlers.append(logging.FileHandler(args.log_file, encoding="utf-8"))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )

    store = LocalStateStore(projects_path=args.data)
    store.reload_now()

    server = ThreadingHTTPServer((args.host, args.port), make_handler_class(store))
    LOG.info("NebulaFocus serving on http://%s:%d (data=%s)", args.host, args.port, args.data)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        LOG.info("Shutting down server...")
    finally:
        server.server_close()
    LOG.info("NebulaFocus server stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
