#!/usr/bin/env python3
"""Automated unit tests & privacy audit for open-source NebulaFocus."""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import unittest
from urllib.request import Request, urlopen

import local_store
import server

OSS_DIR = Path(__file__).resolve().parent


class TestNebulaFocusLocalStore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.TemporaryDirectory()
        self.data_path = Path(self.tmpdir.name) / "projects.json"

    def tearDown(self) -> None:
        self.tmpdir.cleanup()

    def test_auto_init_and_scoring(self) -> None:
        snap = local_store.load_snapshot(self.data_path)
        self.assertTrue(self.data_path.is_file())
        self.assertEqual(snap["meta"]["total_projects"], 15)
        self.assertEqual(snap["meta"]["active_projects"], 13)
        self.assertEqual(snap["meta"]["cluster_count"], 5)
        # Verify sorted descending by attention_score
        scores = [p["attention_score"] for p in snap["projects"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_crud_and_override(self) -> None:
        local_store.load_snapshot(self.data_path)
        snap = local_store.upsert_project(
            {
                "name": "测试新星体",
                "cluster_id": "ai",
                "schedule_tier": "P0",
                "blocker_score": 90,
                "size_score": 80,
                "stage": "联调中",
                "topic": "验证本地 CRUD",
                "blocker_reason": "无",
                "tag": "Python",
            },
            path=self.data_path,
        )
        self.assertEqual(snap["meta"]["total_projects"], 16)
        created = next(p for p in snap["projects"] if p["name"] == "测试新星体")

        snap2 = local_store.apply_override(
            {
                "project": created["id"],
                "schedule_tier": "P2",
                "blocker_override": 25,
                "note": "已解除阻塞",
            },
            path=self.data_path,
        )
        updated = next(p for p in snap2["projects"] if p["id"] == created["id"])
        self.assertEqual(updated["schedule_tier"], "P2")
        self.assertEqual(updated["blocker_score"], 25.0)
        self.assertEqual(updated["note"], "已解除阻塞")

        snap3 = local_store.delete_project(created["id"], path=self.data_path)
        self.assertEqual(snap3["meta"]["total_projects"], 15)

    def test_http_server_endpoints(self) -> None:
        store = server.LocalStateStore(
            projects_path=self.data_path,
            template_path=OSS_DIR / "ui_template.html",
            hud_html_path=Path(self.tmpdir.name) / "nebula_focus.html",
        )
        store.reload_now()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler_class(store))
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/healthz", timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                health = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(health["status"], "ok")
                self.assertEqual(health["total_projects"], 15)

            req = Request(
                f"http://127.0.0.1:{port}/api/project",
                data=json.dumps({"name": "HTTP新建项", "cluster_id": "ideas", "schedule_tier": "P1"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                body = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(body["meta"]["total_projects"], 16)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_standalone_html_and_js_syntax(self) -> None:
        snap = local_store.load_snapshot(self.data_path)
        out_html = Path(self.tmpdir.name) / "nebula_focus.html"
        rendered = local_store.render_standalone_html(
            snap,
            template_path=OSS_DIR / "ui_template.html",
            output_path=out_html,
        )
        self.assertTrue(out_html.is_file())
        self.assertNotIn(local_store.SNAPSHOT_PLACEHOLDER, rendered)

        scripts = re.findall(r"<script>([\s\S]*?)</script>", rendered)
        self.assertGreaterEqual(len(scripts), 2)
        js_file = Path(self.tmpdir.name) / "check.js"
        js_file.write_text("\n".join(scripts), encoding="utf-8")
        proc = subprocess.run(["node", "--check", str(js_file)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0, msg=f"JS syntax error:\n{proc.stderr}")

    def _start_server(self):
        store = server.LocalStateStore(
            projects_path=self.data_path,
            template_path=OSS_DIR / "ui_template.html",
            hud_html_path=Path(self.tmpdir.name) / "nebula_focus.local.html",
        )
        store.reload_now()
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.make_handler_class(store))
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        return httpd, t

    def _post(self, url: str, body: bytes, headers: dict[str, str]) -> int:
        from urllib.error import HTTPError
        try:
            with urlopen(Request(url, data=body, headers=headers, method="POST"), timeout=3) as resp:
                return resp.status
        except HTTPError as exc:
            return exc.code

    def test_other_websites_cannot_touch_your_data(self) -> None:
        """A page on another site must not be able to wipe, replace or read your tasks."""
        from urllib.error import HTTPError
        httpd, _ = self._start_server()
        port = httpd.server_address[1]
        base = f"http://127.0.0.1:{port}"
        try:
            evil = {"Origin": "https://evil.example", "Content-Type": "text/plain"}
            self.assertEqual(self._post(f"{base}/api/reset", b"{}", evil), 403)
            self.assertEqual(self._post(f"{base}/api/import", b'{"clusters":[],"projects":[]}', evil), 403)
            self.assertEqual(self._post(f"{base}/api/project", b"{}", {"Sec-Fetch-Site": "cross-site"}), 403)
            self.assertEqual(len(json.loads(self.data_path.read_text(encoding="utf-8"))["projects"]), 15)
            # DNS-rebinding: request reaches loopback but carries a foreign Host header
            with self.assertRaises(HTTPError) as ctx:
                urlopen(Request(f"{base}/api/export", headers={"Host": f"attacker.example:{port}"}), timeout=3)
            self.assertEqual(ctx.exception.code, 403)
            # No wildcard CORS grant, so other origins cannot read responses
            with urlopen(f"{base}/api/snapshot", timeout=3) as resp:
                self.assertIsNone(resp.headers.get("Access-Control-Allow-Origin"))
            # The app's own UI (same origin) still works
            own = {"Origin": base, "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin"}
            self.assertEqual(self._post(f"{base}/api/refresh", b"", own), 200)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_shutdown_endpoint_stops_server(self) -> None:
        """Ctrl+Alt+Q in the overlay calls /api/shutdown so no server is left running."""
        httpd, t = self._start_server()
        port = httpd.server_address[1]
        try:
            self.assertEqual(self._post(f"http://127.0.0.1:{port}/api/shutdown", b"{}", {"Content-Type": "application/json"}), 200)
            t.join(timeout=5)
            self.assertFalse(t.is_alive(), "server thread should stop after /api/shutdown")
        finally:
            httpd.server_close()

    def test_fallback_modes_and_hotkey_feedback_are_wired(self) -> None:
        """Fallback windows say they have no hotkeys; the overlay can show hotkey feedback."""
        import importlib.machinery
        import importlib.util

        for html_name in ("ui_template.html", "nebula_focus.html"):
            html = (OSS_DIR / html_name).read_text(encoding="utf-8")
            self.assertIn('id="mode-banner"', html, html_name)
            self.assertIn("window.nebulaNotify", html, html_name)
            self.assertIn('"fallback"', html, html_name)
            self.assertIn('"edge-app"', html, html_name)
        ps1 = (OSS_DIR / "launch_hud.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("--app=http://127.0.0.1:8765/?mode=fallback", ps1)

        loader = importlib.machinery.SourceFileLoader("overlay_mod", str(OSS_DIR / "desktop_overlay_win.pyw"))
        spec = importlib.util.spec_from_loader("overlay_mod", loader)
        overlay = importlib.util.module_from_spec(spec)
        loader.exec_module(overlay)
        self.assertEqual(
            overlay.with_query_param("http://127.0.0.1:8765/?transparent=1", "mode", "edge-app"),
            "http://127.0.0.1:8765/?transparent=1&mode=edge-app",
        )
        messages: list[str] = []
        ctrl = overlay.Win32WindowController(window_title="x")
        ctrl.notify_callback = messages.append
        ctrl.toggle_click_through()
        ctrl.toggle_click_through()
        ctrl.toggle_topmost()
        ctrl.adjust_opacity(-25)
        self.assertEqual(messages[0], "鼠标穿透：开（再按 Ctrl+Alt+T 恢复）")
        self.assertEqual(messages[1], "鼠标穿透：关")
        self.assertEqual(messages[2], "已贴到桌面底层")
        self.assertTrue(messages[3].startswith("不透明度 "))

    def test_fallback_launcher_only_targets_its_own_window(self) -> None:
        """launch_hud.ps1 must not restyle a normal Edge tab, and opens off-screen to avoid a black flash."""
        import re as _re

        ps1 = (OSS_DIR / "launch_hud.ps1").read_text(encoding="utf-8-sig")
        page_title = _re.search(r"<title>(.*?)</title>", (OSS_DIR / "ui_template.html").read_text(encoding="utf-8")).group(1)
        # Window matching is exact and uses the page's real title (keep these two in sync).
        self.assertNotIn('t.Contains("NEBULA', ps1)
        self.assertIn(f't == "{page_title}"', ps1)
        self.assertIn(f'HudTitle = "{page_title}"', ps1)
        # Opens parked off-screen, finds its own window there, fades in only after the page loaded.
        self.assertIn("--window-position=$parkX,$parkX", ps1)
        self.assertIn("FindParkedWindow", ps1)
        self.assertIn("SetLayeredWindowAttributes($hwnd, 0, 0, 2)", ps1)
        self.assertIn("IsWindow($hwnd)", ps1)

    def test_user_data_never_written_to_tracked_files(self) -> None:
        """Runtime writes (your real tasks) must only land in git-ignored files."""
        store = server.LocalStateStore(projects_path=self.data_path)
        self.assertNotEqual(store.hud_html_path.resolve(), local_store.DEFAULT_HUD_HTML_PATH.resolve())
        ignore = (OSS_DIR / ".gitignore").read_text(encoding="utf-8").splitlines()
        for runtime_file in ("projects.json", store.hud_html_path.name, "server.log", "overlay.log"):
            matched = any(
                line.strip() == runtime_file
                or (line.strip().startswith("*") and runtime_file.endswith(line.strip()[1:]))
                for line in ignore
            )
            self.assertTrue(matched, f"{runtime_file} must be listed in .gitignore")

    def test_oss_release_hygiene(self) -> None:
        leak_patterns = [
            re.compile(r"/home/[A-Za-z0-9._-]+"),
            re.compile(r"/Users/[A-Za-z0-9._-]+"),
            re.compile(r"C:\\\\Users\\\\[A-Za-z0-9._-]+", re.IGNORECASE),
            re.compile(r"\b(?:ghp_|gho_|github_pat_|sk-[A-Za-z0-9]{16,}|AIza[0-9A-Za-z\-_]{20,})"),
            re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"),
        ]
        for path in OSS_DIR.iterdir():
            if not path.is_file() or path.name == Path(__file__).name or path.suffix in (".zip", ".log"):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for pattern in leak_patterns:
                match = pattern.search(text)
                if match is not None:
                    self.fail(f"Potential personal path/secret leak {match.group(0)!r} found in {path.name}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
