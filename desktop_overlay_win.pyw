#!/usr/bin/env python3
"""
NebulaFocus — Windows Desktop Frameless Transparent Overlay (`desktop_overlay_win.pyw`).

Capabilities:
  1. Primary Engine: `pywebview` (WebView2 hardware-accelerated transparent frameless window).
  2. Fallback Engine: Microsoft Edge / Chrome `--app` frameless launcher when `pywebview` is absent.
  3. Global Win32 Hotkeys (via `ctypes.WinDLL("user32")`, zero extra pip packages required):
     - `Ctrl + Alt + T`    : Toggle mouse click-through (`WS_EX_LAYERED | WS_EX_TRANSPARENT`)
     - `Ctrl + Alt + O`    : Toggle Always-on-Top (`HWND_TOPMOST` vs Desktop-pinned `HWND_BOTTOM`)
     - `Ctrl + Alt + Up`   : Increase overlay opacity (+10%, up to 100%)
     - `Ctrl + Alt + Down` : Decrease overlay opacity (-10%, down to 35%)
     - `Ctrl + Alt + Q`    : Quit overlay cleanly
"""

from __future__ import annotations

import argparse
import json
import ctypes
from ctypes import wintypes
import importlib
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
from urllib.error import URLError
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from urllib.request import Request, urlopen

BASE_DIR = Path(__file__).resolve().parent
LOG_PATH = BASE_DIR / "overlay.log"
DEFAULT_SERVER_URL = "http://127.0.0.1:8765/?transparent=1"
DEFAULT_LOCAL_HTML = BASE_DIR / "nebula_focus.local.html"  # your data (written by server.py, git-ignored)
SAMPLE_LOCAL_HTML = BASE_DIR / "nebula_focus.html"  # shipped sample build

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(LOG_PATH, encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
LOG = logging.getLogger("nebula_overlay")

# Win32 constants
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
LWA_ALPHA = 0x00000002

HWND_TOPMOST = -1
HWND_BOTTOM = 1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOACTIVATE = 0x0010

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312

VK_T = 0x54
VK_O = 0x4F
VK_Q = 0x51
VK_UP = 0x26
VK_DOWN = 0x28

HOTKEY_CLICK_THROUGH = 101
HOTKEY_TOPMOST = 102
HOTKEY_OPACITY_UP = 103
HOTKEY_OPACITY_DOWN = 104
HOTKEY_QUIT = 105


def resolve_target_url(preferred_url: str, local_html: Path, wait_sec: float = 8.0) -> str:
    """Prefer live local `server.py` (:8765) with startup retry wait; fallback to standalone `nebula_focus.html`."""
    deadline = time.time() + max(0.5, wait_sec)
    last_exc: Exception | None = None
    while time.time() < deadline:
        try:
            with urlopen("http://127.0.0.1:8765/healthz", timeout=1.0) as resp:
                if resp.status == 200:
                    LOG.info("Connected to live local server.py at %s", preferred_url)
                    return preferred_url
        except (URLError, OSError, ValueError) as exc:
            last_exc = exc
        time.sleep(0.4)

    LOG.warning("Local server.py not reachable after %.1fs (%s); falling back to standalone HTML.", wait_sec, last_exc)
    for candidate in (local_html, SAMPLE_LOCAL_HTML):
        if candidate.is_file():
            uri = candidate.resolve().as_uri()
            LOG.info("Using local self-contained HUD: %s", uri)
            return uri

    return preferred_url


class Win32WindowController:
    """Manages Win32 click-through, opacity, z-order, and global hotkeys (64-bit safe)."""

    def __init__(self, window_title: str, initial_opacity: int = 235) -> None:
        self.window_title = window_title
        self.opacity = max(90, min(255, initial_opacity))
        self.click_through = False
        self.always_on_top = True
        self.hwnd: int = 0
        self.on_quit_callback = None
        self.notify_callback = None  # shows a short on-screen message in the HUD

    def notify(self, text: str) -> None:
        if callable(self.notify_callback):
            try:
                self.notify_callback(text)
            except Exception as exc:  # never let UI feedback break the hotkey loop
                LOG.debug("notify failed: %s", exc)

    def _user32(self):
        u = ctypes.WinDLL("user32", use_last_error=True)
        u.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        u.FindWindowW.restype = wintypes.HWND
        u.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        u.GetWindowLongW.restype = ctypes.c_long
        u.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
        u.SetWindowLongW.restype = ctypes.c_long
        u.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
        u.SetLayeredWindowAttributes.restype = wintypes.BOOL
        u.SetWindowPos.argtypes = [
            wintypes.HWND,
            wintypes.HWND,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
        ]
        u.SetWindowPos.restype = wintypes.BOOL
        u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        u.RegisterHotKey.restype = wintypes.BOOL
        u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        u.UnregisterHotKey.restype = wintypes.BOOL
        u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        u.GetMessageW.restype = wintypes.BOOL
        return u

    def bind_hwnd(self, timeout_sec: float = 8.0) -> bool:
        if sys.platform != "win32":
            return False
        user32 = self._user32()
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            hwnd = user32.FindWindowW(None, self.window_title)
            if hwnd:
                self.hwnd = int(hwnd)
                self.apply_styles()
                LOG.info("Bound Win32 HWND=0x%X for '%s'", self.hwnd, self.window_title)
                return True
            time.sleep(0.2)
        LOG.warning("Timed out waiting for HWND with title '%s'", self.window_title)
        return False

    def apply_styles(self) -> None:
        if sys.platform != "win32" or not self.hwnd:
            return
        user32 = self._user32()
        ex_style = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        ex_style |= WS_EX_LAYERED | WS_EX_TOOLWINDOW
        if self.click_through:
            ex_style |= WS_EX_TRANSPARENT
        else:
            ex_style &= ~WS_EX_TRANSPARENT
        user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, ex_style)
        user32.SetLayeredWindowAttributes(self.hwnd, 0, self.opacity, LWA_ALPHA)

        z_flag = wintypes.HWND(HWND_TOPMOST if self.always_on_top else HWND_BOTTOM)
        user32.SetWindowPos(
            self.hwnd,
            z_flag,
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
        )

    def toggle_click_through(self) -> None:
        self.click_through = not self.click_through
        self.apply_styles()
        LOG.info("Click-through toggled -> %s", self.click_through)
        self.notify("鼠标穿透：开（再按 Ctrl+Alt+T 恢复）" if self.click_through else "鼠标穿透：关")

    def toggle_topmost(self) -> None:
        self.always_on_top = not self.always_on_top
        self.apply_styles()
        LOG.info("Always-on-top toggled -> %s (False = pinned to desktop bottom)", self.always_on_top)
        self.notify("窗口置顶" if self.always_on_top else "已贴到桌面底层")

    def adjust_opacity(self, delta: int) -> None:
        self.opacity = max(90, min(255, self.opacity + delta))
        self.apply_styles()
        pct = round((self.opacity / 255.0) * 100)
        LOG.info("Overlay opacity -> %d%%", pct)
        self.notify(f"不透明度 {pct}%")

    def run_hotkey_loop(self) -> None:
        if sys.platform != "win32":
            return
        user32 = self._user32()
        MOD_SHIFT = 0x0004
        mods_primary = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
        mods_fallback = MOD_CONTROL | MOD_ALT | MOD_SHIFT | MOD_NOREPEAT
        bindings = [
            (HOTKEY_CLICK_THROUGH, VK_T, "Ctrl+Alt+T", "Click-Through"),
            (HOTKEY_TOPMOST, VK_O, "Ctrl+Alt+O", "TopMost/Desktop"),
            (HOTKEY_OPACITY_UP, VK_UP, "Ctrl+Alt+Up", "Opacity+"),
            (HOTKEY_OPACITY_DOWN, VK_DOWN, "Ctrl+Alt+Down", "Opacity-"),
            (HOTKEY_QUIT, VK_Q, "Ctrl+Alt+Q", "Quit"),
        ]
        registered_ids: list[int] = []
        for hk_id, vk, combo, desc in bindings:
            if user32.RegisterHotKey(None, hk_id, mods_primary, vk):
                registered_ids.append(hk_id)
                LOG.info("Registered hotkey: %s (%s)", combo, desc)
            elif user32.RegisterHotKey(None, hk_id, mods_fallback, vk):
                registered_ids.append(hk_id)
                LOG.info("Primary %s occupied; registered fallback Ctrl+Shift+Alt+%s (%s)", combo, combo.split("+")[-1], desc)
            else:
                err = ctypes.get_last_error()
                LOG.warning("Could not register hotkey %s or fallback (Win32 err=%d)", combo, err)

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    hk = int(msg.wParam)
                    if hk == HOTKEY_CLICK_THROUGH:
                        self.toggle_click_through()
                    elif hk == HOTKEY_TOPMOST:
                        self.toggle_topmost()
                    elif hk == HOTKEY_OPACITY_UP:
                        self.adjust_opacity(25)
                    elif hk == HOTKEY_OPACITY_DOWN:
                        self.adjust_opacity(-25)
                    elif hk == HOTKEY_QUIT:
                        LOG.info("Quit hotkey pressed.")
                        if callable(self.on_quit_callback):
                            self.on_quit_callback()
                        break
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for hk_id in registered_ids:
                user32.UnregisterHotKey(None, hk_id)


def find_chromium_browser() -> str | None:
    """Locate Microsoft Edge or Google Chrome executable for `--app` fallback mode."""
    candidates = [
        shutil.which("msedge"),
        shutil.which("microsoft-edge"),
        shutil.which("chrome"),
        shutil.which("google-chrome"),
    ]
    if sys.platform == "win32":
        prog_files = [
            os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
            os.environ.get("ProgramFiles", r"C:\Program Files"),
            os.environ.get("LOCALAPPDATA", ""),
        ]
        for root in prog_files:
            if not root:
                continue
            candidates.append(str(Path(root) / "Microsoft" / "Edge" / "Application" / "msedge.exe"))
            candidates.append(str(Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"))

    for c in candidates:
        if c and Path(c).is_file():
            return c
    return None


def with_query_param(url: str, key: str, value: str) -> str:
    parsed = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != key]
    query.append((key, value))
    return urlunparse(parsed._replace(query=urlencode(query)))


def launch_edge_app_fallback(target_url: str, width: int, height: int) -> int:
    browser = find_chromium_browser()
    if not browser:
        LOG.error("Neither `pywebview` nor Edge/Chrome was found. Install `pip install pywebview`.")
        return 2
    # Tell the page it runs without global hotkeys so it can say so on screen.
    target_url = with_query_param(target_url, "mode", "edge-app")
    cmd = [
        browser,
        f"--app={target_url}",
        f"--window-size={width},{height}",
        "--disable-extensions",
    ]
    LOG.info("Launching Edge/Chrome --app fallback: %s", " ".join(cmd))
    try:
        subprocess.Popen(cmd)
    except OSError as exc:
        LOG.error("Failed launching browser fallback: %s", exc)
        return 1
    return 0


class OverlayJsApi:
    """
    Direct JS -> Python window resize & drag bridge for pywebview.
    All non-bridged attributes start with `_` so pywebview never inspects native objects.
    """

    def __init__(self) -> None:
        self._win = None
        self._ctrl: Win32WindowController | None = None

    def _resolve_hwnd(self) -> int:
        if self._win is not None:
            native = getattr(self._win, "native", None)
            handle = getattr(native, "Handle", None) if native is not None else None
            if handle is not None:
                if hasattr(handle, "ToInt64"):
                    return int(handle.ToInt64())
                if hasattr(handle, "ToInt32"):
                    return int(handle.ToInt32())
        if self._ctrl and self._ctrl.hwnd:
            return int(self._ctrl.hwnd)
        return 0

    def resize_window(self, w: int, h: int) -> dict[str, int | bool]:
        tw = max(360, int(w))
        th = max(320, int(h))
        if self._win is not None:
            self._win.resize(tw, th)
        if sys.platform == "win32":
            hwnd = self._resolve_hwnd()
            if hwnd:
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
                    user32.ShowWindow(hwnd, 9)
                rc = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rc))
                user32.SetWindowPos(hwnd, None, int(rc.left), int(rc.top), tw, th, 0x0014)
        return {"ok": True, "w": tw, "h": th}

    def start_track(self, mode: str = "drag") -> dict[str, bool | str]:
        if sys.platform != "win32":
            return {"ok": False}
        hwnd = self._resolve_hwnd()
        if not hwnd:
            return {"ok": False}

        def _worker() -> None:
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

        threading.Thread(target=_worker, name=f"pywv-track-{mode}", daemon=True).start()
        return {"ok": True, "mode": mode}


def launch_pywebview_overlay(
    target_url: str, width: int, height: int, click_through: bool, stop_server_on_exit: bool = False
) -> int:
    try:
        webview = importlib.import_module("webview")
    except ModuleNotFoundError:
        LOG.info("`pywebview` not installed; switching to Edge WebView `--app` fallback mode.")
        return launch_edge_app_fallback(target_url, width, height)

    title = "NEBULA-FOCUS Overlay"
    api = OverlayJsApi()
    win = webview.create_window(
        title=title,
        url=target_url,
        width=width,
        height=height,
        frameless=True,
        resizable=True,
        easy_drag=False,
        on_top=True,
        transparent=True,
        background_color="#000000",
        js_api=api,
    )
    api._win = win

    if sys.platform == "win32":
        ctrl = Win32WindowController(window_title=title)
        ctrl.click_through = click_through
        ctrl.on_quit_callback = win.destroy
        ctrl.notify_callback = lambda text: win.evaluate_js(
            f"window.nebulaNotify && window.nebulaNotify({json.dumps(text, ensure_ascii=False)})"
        )
        api._ctrl = ctrl

        def _setup_win32() -> None:
            deadline = time.time() + 8.0
            while time.time() < deadline and not ctrl.hwnd:
                h = api._resolve_hwnd()
                if h:
                    ctrl.hwnd = h
                    ctrl.apply_styles()
                    break
                time.sleep(0.15)
            if not ctrl.hwnd:
                ctrl.bind_hwnd(timeout_sec=3.0)
            if ctrl.hwnd:
                ctrl.run_hotkey_loop()

        threading.Thread(target=_setup_win32, name="win32-hotkeys", daemon=True).start()

    webview.start(gui="edgechromium" if sys.platform == "win32" else None, debug=False)
    # Only reached after the overlay window has really closed (Ctrl+Alt+Q or window close).
    # The Edge `--app` fallback above returns immediately, so it never stops the server.
    if stop_server_on_exit and target_url.startswith(("http://127.0.0.1:", "http://localhost:")):
        stop_local_server(target_url)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="NebulaFocus Windows Transparent Desktop Overlay")
    parser.add_argument("--url", default=DEFAULT_SERVER_URL, help="Target HUD URL")
    parser.add_argument("--html", type=Path, default=DEFAULT_LOCAL_HTML, help="Fallback standalone HTML path")
    parser.add_argument("--width", type=int, default=1100, help="Overlay window width")
    parser.add_argument("--height", type=int, default=680, help="Overlay window height")
    parser.add_argument("--click-through", action="store_true", help="Start with mouse click-through enabled")
    parser.add_argument("--edge-fallback", action="store_true", help="Force Edge --app fallback mode")
    parser.add_argument("--dry-run", action="store_true", help="Verify URL resolution and exit cleanly")
    parser.add_argument(
        "--stop-server-on-exit",
        action="store_true",
        help="When the overlay closes (e.g. Ctrl+Alt+Q), also stop the local server.py it was showing",
    )
    args = parser.parse_args(argv)

    target_url = resolve_target_url(args.url, args.html)
    if args.dry_run:
        LOG.info("Dry-run OK | resolved target_url=%s", target_url)
        return 0

    if args.edge_fallback:
        return launch_edge_app_fallback(target_url, args.width, args.height)

    return launch_pywebview_overlay(
        target_url, args.width, args.height, args.click_through, stop_server_on_exit=args.stop_server_on_exit
    )


def stop_local_server(target_url: str) -> bool:
    """Ask the local server.py behind `target_url` to shut down. Never raises."""
    parsed = urlparse(target_url)
    shutdown_url = f"{parsed.scheme}://{parsed.netloc}/api/shutdown"
    try:
        req = Request(shutdown_url, data=b"{}", method="POST", headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=2.0) as resp:
            ok = resp.status == 200
        LOG.info("Requested local server shutdown at %s -> %s", shutdown_url, "ok" if ok else resp.status)
        return ok
    except (URLError, OSError, ValueError) as exc:
        LOG.info("Local server already stopped or unreachable (%s)", exc)
        return False


if __name__ == "__main__":
    raise SystemExit(main())
