"""Tests for the unified Web Studio REST API, terminal CLI launcher, and zero-Tkinter guarantee."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from chess_stats_app.cli import (
    _cleanup_windows_console_icons,
    _resolve_icon_path,
    _set_windows_console_icon,
    build_parser,
    format_banner,
    handle_terminal_command,
)
from chess_stats_app.config import AccountConfig, AppConfig, DisplayConfig, GoalConfig, load_config
from chess_stats_app.paths import get_base_dir, get_custom_presets_dir, get_docs_dir, get_prefs_path
from chess_stats_app.presets import PresetRegistry
from chess_stats_app.server import OverlayServer
from chess_stats_app.tracker import TrackerService


class TestWebStudioApi(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.old_env = os.environ.get("CHESS_STATS_DIR")
        os.environ["CHESS_STATS_DIR"] = self.tmp.name

        self.opened_folders: list[str] = []
        self.shutdown_event = threading.Event()

        self.cfg = AppConfig(
            accounts=[AccountConfig("hikaru_fan", "Main", True)],
            start_datetime="2026-12-01 10:00",
            goal=GoalConfig(enabled=True, title="Road to 1900", start_rating=1750, target_rating=1900),
            session_baselines={"hikaru_fan:blitz": 1805},
        )
        self.tracker = TrackerService(self.cfg)
        self.registry = PresetRegistry()
        self.server = OverlayServer(
            self.tracker,
            registry=self.registry,
            port=0,
            on_shutdown=self.shutdown_event.set,
            folder_opener=self.opened_folders.append,
        )
        self.server.start()

    def tearDown(self) -> None:
        self.server.stop()
        self.tracker.stop()
        if self.old_env is None:
            os.environ.pop("CHESS_STATS_DIR", None)
        else:
            os.environ["CHESS_STATS_DIR"] = self.old_env
        self.tmp.cleanup()

    def _request(self, path: str, method: str = "GET", body: dict | None = None) -> tuple[int, bytes, dict]:
        data = None
        headers: dict[str, str] = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif method == "POST":
            data = b""
            headers["Content-Length"] = "0"
        req = Request(self.server.base_url() + path, data=data, headers=headers, method=method)
        with urlopen(req, timeout=5) as resp:
            return resp.status, resp.read(), dict(resp.headers)

    def test_studio_routes_and_state_payload(self) -> None:
        for route in ("/", "/app", "/dashboard", "/gallery", "/preview"):
            st, raw, headers = self._request(route)
            self.assertEqual(st, 200, route)
            self.assertIn("text/html", headers.get("Content-Type", ""))
            html = raw.decode("utf-8")
            self.assertIn("ChessStatsOBS", html)
            if route == "/":
                self.assertNotIn("brand-version", html)
                self.assertNotIn("set-legacy-url", html)
                self.assertNotIn("Legacy Overlay", html)
                self.assertIn('id="tos-details"', html)
                self.assertIn('data-display-key="show_flash"', html)

        st_ico, raw_ico, _ = self._request("/favicon.ico")
        self.assertIn(st_ico, (200, 204))
        if st_ico == 200:
            self.assertGreater(len(raw_ico), 0)

        st_state, raw_state, _ = self._request("/api/state")
        self.assertEqual(st_state, 200)
        state = json.loads(raw_state.decode("utf-8"))
        self.assertIn("version", state)
        self.assertIn("app_version", state)
        self.assertIn("server_time", state)
        self.assertEqual(state["server"]["port"], self.server.port)
        self.assertEqual(state["server"]["configured_port"], 8001)
        self.assertIn("ChessStatsOBS/", state["server"]["user_agent"])
        self.assertTrue(state["server"]["can_shutdown"])
        self.assertIn("snapshot", state)
        self.assertIn("health", state)
        self.assertEqual(state["config"]["accounts"][0]["username"], "hikaru_fan")

        st_cfg, raw_cfg, _ = self._request("/api/config")
        self.assertEqual(st_cfg, 200)
        cfg_data = json.loads(raw_cfg.decode("utf-8"))
        self.assertEqual(cfg_data["config"]["goal"]["start_rating"], 1750)

    def test_post_config_partial_full_validation_and_persistence(self) -> None:
        initial_ver = self.tracker.get_version()

        # Partial display update
        st, raw, _ = self._request(
            "/api/config",
            method="POST",
            body={"display": {"scale": 1.85, "show_form": False, "show_flash": False}},
        )
        self.assertEqual(st, 200)
        res = json.loads(raw.decode("utf-8"))
        self.assertTrue(res["ok"])
        self.assertGreater(res["version"], initial_ver)
        self.assertEqual(res["config"]["display"]["scale"], 1.85)
        self.assertFalse(res["config"]["display"]["show_form"])
        self.assertFalse(res["config"]["display"]["show_flash"])
        self.assertTrue(res["port_restart_required"])  # 8001 != ephemeral port 0

        # Verify persisted to user_prefs.json
        on_disk = load_config(get_prefs_path())
        self.assertEqual(on_disk.display.scale, 1.85)
        self.assertFalse(on_disk.display.show_form)
        self.assertFalse(on_disk.display.show_flash)

        # Invalid start_datetime returns 400
        with self.assertRaises(HTTPError) as err_ctx:
            self._request("/api/config", method="POST", body={"start_datetime": "not-a-valid-date"})
        self.assertEqual(err_ctx.exception.code, 400)

        # Clear goal.start_rating and change start_datetime -> clears session_baselines on disk
        st2, raw2, _ = self._request(
            "/api/config",
            method="POST",
            body={
                "accounts": [{"username": "Hikaru", "label": "GM", "enabled": True}],
                "start_datetime": "2026-12-15T18:45",
                "filters": {"time_controls": ["blitz"], "tracking_mode": "single", "single_tc": "blitz"},
                "goal": {"start_rating": None, "target_rating": 2500},
                "port": 8010,
                "auto_open_browser": True,
            },
        )
        self.assertEqual(st2, 200)
        res2 = json.loads(raw2.decode("utf-8"))
        self.assertEqual(res2["config"]["accounts"][0]["username"], "Hikaru")
        self.assertEqual(res2["config"]["start_datetime"], "2026-12-15 18:45")
        self.assertIsNone(res2["config"]["goal"]["start_rating"])
        self.assertEqual(res2["config"]["goal"]["target_rating"], 2500)
        self.assertEqual(res2["config"]["port"], 8010)
        self.assertTrue(res2["config"]["auto_open_browser"])
        self.assertEqual(res2["config"]["session_baselines"], {})

        disk_after = load_config(get_prefs_path())
        self.assertEqual(disk_after.session_baselines, {})
        self.assertIsNone(disk_after.goal.start_rating)

    def test_post_preset_persists_to_disk(self) -> None:
        st, raw, _ = self._request("/api/preset", method="POST", body={"preset": "cyberpunk_neon_edgy"})
        self.assertEqual(st, 200)
        res = json.loads(raw.decode("utf-8"))
        self.assertEqual(res["preset"], "cyberpunk_neon_edgy")
        self.assertEqual(load_config(get_prefs_path()).display.preset, "cyberpunk_neon_edgy")

    def test_refresh_cache_clear_and_config_reset(self) -> None:
        st_ref, raw_ref, _ = self._request("/api/refresh", method="POST")
        self.assertEqual(st_ref, 200)
        self.assertTrue(json.loads(raw_ref.decode("utf-8"))["ok"])

        st_clr, raw_clr, _ = self._request("/api/cache/clear", method="POST")
        self.assertEqual(st_clr, 200)
        self.assertIn("removed", json.loads(raw_clr.decode("utf-8")))

        # Persist first so user_prefs.json exists before reset
        self._request("/api/config", method="POST", body={"port": 8022})
        self.assertTrue(os.path.exists(get_prefs_path()))

        st_rst, raw_rst, _ = self._request("/api/config/reset", method="POST")
        self.assertEqual(st_rst, 200)
        rst_data = json.loads(raw_rst.decode("utf-8"))
        self.assertTrue(rst_data["ok"])
        self.assertEqual(rst_data["config"]["accounts"], [])
        self.assertEqual(rst_data["config"]["port"], 8001)
        self.assertFalse(os.path.exists(get_prefs_path()))

    def test_open_folder_whitelist_and_shutdown(self) -> None:
        st1, raw1, _ = self._request("/api/open-folder", method="POST", body={"target": "data"})
        self.assertEqual(st1, 200)
        d1 = json.loads(raw1.decode("utf-8"))
        self.assertTrue(d1["opened"])
        self.assertEqual(d1["path"], get_docs_dir())

        st2, raw2, _ = self._request("/api/open-folder", method="POST", body={"target": "custom_presets"})
        self.assertEqual(st2, 200)
        d2 = json.loads(raw2.decode("utf-8"))
        self.assertTrue(d2["opened"])
        self.assertEqual(d2["path"], get_custom_presets_dir())
        self.assertEqual(self.opened_folders, [get_docs_dir(), get_custom_presets_dir()])

        with self.assertRaises(HTTPError) as err_ctx:
            self._request("/api/open-folder", method="POST", body={"target": "../"})
        self.assertEqual(err_ctx.exception.code, 400)

        st_sd, raw_sd, _ = self._request("/api/shutdown", method="POST")
        self.assertEqual(st_sd, 200)
        self.assertTrue(json.loads(raw_sd.decode("utf-8"))["ok"])
        self.assertTrue(self.shutdown_event.wait(timeout=2.0))

    def test_shutdown_returns_501_without_callback(self) -> None:
        no_sd_server = OverlayServer(self.tracker, registry=self.registry, port=0, on_shutdown=None)
        no_sd_server.start()
        try:
            req = Request(
                no_sd_server.base_url() + "/api/shutdown",
                data=b"",
                headers={"Content-Length": "0"},
                method="POST",
            )
            with self.assertRaises(HTTPError) as err_ctx:
                urlopen(req, timeout=5)
            self.assertEqual(err_ctx.exception.code, 501)
        finally:
            no_sd_server.stop()


class TestCliAndNoTkinter(unittest.TestCase):
    def test_cli_parser_flags(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["--port", "8055", "--open", "--headless"])
        self.assertEqual(args.port, 8055)
        self.assertTrue(args.open)
        self.assertFalse(args.no_open)
        self.assertTrue(args.headless)

        args2 = parser.parse_args(["--no-open"])
        self.assertTrue(args2.no_open)
        self.assertFalse(args2.open)

    def test_format_banner_and_terminal_commands(self) -> None:
        banner = format_banner("http://127.0.0.1:8001", interactive=True, port_fallback_note="Port 8001 busy")
        self.assertIn("http://127.0.0.1:8001", banner)
        self.assertIn("http://127.0.0.1:8001/overlay", banner)
        self.assertIn("http://127.0.0.1:8001/gallery", banner)
        self.assertIn("[Enter / O]", banner)
        self.assertIn("Port 8001 busy", banner)

        headless_banner = format_banner("http://127.0.0.1:8001", interactive=False)
        self.assertNotIn("[Enter / O]", headless_banner)

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        old_env = os.environ.get("CHESS_STATS_DIR")
        os.environ["CHESS_STATS_DIR"] = tmp.name
        try:
            tracker = TrackerService(AppConfig())
            opened: list[str] = []

            for key, expected_url in (
                ("o", "http://127.0.0.1:8001"),
                ("\r", "http://127.0.0.1:8001"),
                ("v", "http://127.0.0.1:8001/overlay"),
                ("g", "http://127.0.0.1:8001/gallery"),
            ):
                quit_flag, msg = handle_terminal_command(
                    key,
                    base_url="http://127.0.0.1:8001",
                    tracker=tracker,
                    open_url=opened.append,
                )
                self.assertFalse(quit_flag)
                self.assertIsNotNone(msg)
                self.assertEqual(opened[-1], expected_url)

            quit_r, msg_r = handle_terminal_command(
                "r",
                base_url="http://127.0.0.1:8001",
                tracker=tracker,
                open_url=opened.append,
            )
            self.assertFalse(quit_r)
            self.assertIn("sync", (msg_r or "").lower())

            quit_q, msg_q = handle_terminal_command(
                "q",
                base_url="http://127.0.0.1:8001",
                tracker=tracker,
                open_url=opened.append,
            )
            self.assertTrue(quit_q)
            self.assertIn("Stopping", msg_q or "")
        finally:
            if old_env is None:
                os.environ.pop("CHESS_STATS_DIR", None)
            else:
                os.environ["CHESS_STATS_DIR"] = old_env

    def test_zero_tkinter_imports_in_app_and_launcher(self) -> None:
        base = get_base_dir()
        py_files = [os.path.join(base, "chess_stats.py")]
        app_dir = os.path.join(base, "chess_stats_app")
        for root_dir, _dirs, files in os.walk(app_dir):
            if "__pycache__" in root_dir:
                continue
            for fname in files:
                if fname.endswith(".py"):
                    py_files.append(os.path.join(root_dir, fname))

        for path in py_files:
            with open(path, "r", encoding="utf-8") as handle:
                content = handle.read()
            self.assertNotIn("tkinter", content.lower(), f"Found tkinter reference in {path}")

    def test_terminal_icon_and_display_defaults(self) -> None:
        self.assertFalse(DisplayConfig().show_tc_breakdown)
        icon_path = _resolve_icon_path()
        self.assertIsNotNone(icon_path)
        self.assertTrue(os.path.isfile(icon_path or ""))
        try:
            res = _set_windows_console_icon(icon_path)
            self.assertIsInstance(res, bool)
        finally:
            _cleanup_windows_console_icons()


if __name__ == "__main__":
    unittest.main()
