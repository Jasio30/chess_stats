"""Multi-threaded local HTTP server for Web Studio, Style Gallery, and OBS browser sources."""

from __future__ import annotations

import json
import mimetypes
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, unquote, urlparse

from chess_stats_app import __version__
from chess_stats_app.api_client import build_user_agent
from chess_stats_app.config import (
    AppConfig,
    parse_start_datetime,
    save_config,
)
from chess_stats_app.paths import (
    get_base_dir,
    get_custom_presets_dir,
    get_docs_dir,
    get_prefs_path,
    get_static_dir,
)
from chess_stats_app.presets import CATEGORIES, PresetRegistry
from chess_stats_app.stats_engine import (
    build_mock_snapshot,
    filter_snapshot,
    sanitize_snapshot_for_client,
)
from chess_stats_app.tracker import TrackerService

_EXTRA_MIME = {
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".ico": "image/x-icon",
    ".png": "image/png",
    ".svg": "image/svg+xml",
}


class _BoundThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_cls: type[BaseHTTPRequestHandler],
        overlay_server: "OverlayServer",
    ) -> None:
        self.overlay_server = overlay_server
        super().__init__(server_address, handler_cls)


class _OverlayRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Keep console clean during 2-second OBS polling
        return

    def handle(self) -> None:
        try:
            super().handle()
        except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            pass

    def _send_bytes(
        self,
        status: int,
        payload: bytes,
        content_type: str,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def _send_json(self, status: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, raw, "application/json; charset=utf-8")

    def _send_file(self, filepath: str) -> None:
        ext = os.path.splitext(filepath)[1].lower()
        ctype = _EXTRA_MIME.get(ext) or mimetypes.guess_type(filepath)[0] or "application/octet-stream"
        with open(filepath, "rb") as handle:
            data = handle.read()
        self._send_bytes(200, data, ctype)

    def _read_json_body(self, allow_empty: bool = False) -> Optional[dict[str, Any]]:
        raw_len = self.headers.get("Content-Length")
        if raw_len is None or not raw_len.strip():
            if allow_empty:
                return {}
            self._send_json(400, {"error": "Invalid request body size"})
            return None
        try:
            length = int(raw_len)
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return None

        if length == 0 and allow_empty:
            return {}
        if length <= 0 or length > 65536:
            self._send_json(400, {"error": "Invalid request body size"})
            return None

        try:
            body = self.rfile.read(length)
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Invalid JSON body"})
            return None

        if not isinstance(payload, dict):
            self._send_json(400, {"error": "JSON body must be an object"})
            return None
        return payload

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        app_srv: OverlayServer = self.server.overlay_server  # type: ignore[attr-defined]
        parsed = urlparse(self.path)
        path = parsed.path or "/"
        qs = parse_qs(parsed.query)

        def q1(key: str) -> Optional[str]:
            vals = qs.get(key)
            return vals[0] if vals else None

        if path in ("/", "/app", "/dashboard", "/gallery", "/preview"):
            dashboard_path = os.path.join(get_static_dir(), "dashboard.html")
            if os.path.isfile(dashboard_path):
                self._send_file(dashboard_path)
            else:
                self._send_json(404, {"error": "Web Studio not found"})
            return

        if path == "/favicon.ico":
            icon_path = os.path.join(get_base_dir(), "icon.ico")
            if os.path.isfile(icon_path):
                self._send_file(icon_path)
            else:
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.send_header("Cache-Control", "no-cache, no-store, must-revalidate")
                self.end_headers()
            return

        if path == "/overlay":
            requested_style = q1("style")
            active_slug = app_srv.tracker.get_config().display.preset
            preset = None
            if requested_style:
                all_presets = app_srv.registry.list_presets()
                by_slug = {p.slug: p for p in all_presets}
                preset = by_slug.get(requested_style.strip().lower())
                if preset is None:
                    preset = app_srv.registry.get_preset(active_slug)
            else:
                preset = app_srv.registry.get_preset(active_slug)

            html = app_srv.registry.read_preset_html(preset.slug if preset else active_slug)
            self._send_bytes(200, html.encode("utf-8"), "text/html; charset=utf-8")
            return

        if path.startswith("/static/"):
            rel = unquote(path[len("/static/"):]).lstrip("/")
            static_root = os.path.abspath(get_static_dir())
            candidate = os.path.abspath(os.path.join(static_root, rel))
            if (
                rel
                and os.path.commonpath([static_root, candidate]) == static_root
                and os.path.isfile(candidate)
            ):
                self._send_file(candidate)
            else:
                self._send_json(404, {"error": "Static asset not found"})
            return

        if path == "/api/state":
            self._send_json(200, app_srv.build_state_payload())
            return

        if path == "/api/config":
            self._send_json(
                200,
                {
                    "config": app_srv.tracker.get_config().to_dict(),
                    "version": app_srv.tracker.get_version(),
                },
            )
            return

        if path == "/api/stats":
            account = q1("account")
            tc = q1("tc")
            mode = q1("mode")
            if q1("mock") == "1":
                snap = build_mock_snapshot(app_srv.tracker.get_config())
                if account or tc or mode:
                    snap = filter_snapshot(snap, account=account, tc=tc, mode=mode)
                self._send_json(200, sanitize_snapshot_for_client(snap))
            else:
                snap = app_srv.tracker.get_snapshot(account=account, tc=tc, mode=mode)
                self._send_json(200, snap)
            return

        if path == "/api/presets":
            cfg = app_srv.tracker.get_config()
            presets = [p.to_dict() for p in app_srv.registry.list_presets()]
            self._send_json(
                200,
                {
                    "active_preset": app_srv.registry.resolve_slug(cfg.display.preset),
                    "categories": list(CATEGORIES),
                    "presets": presets,
                    "accounts": [
                        {
                            "username": a.username,
                            "label": a.label,
                            "enabled": a.enabled,
                        }
                        for a in cfg.accounts
                        if a.enabled
                    ],
                    "time_controls": list(cfg.filters.time_controls),
                },
            )
            return

        if path == "/api/version":
            self._send_json(200, {"version": app_srv.tracker.get_version()})
            return

        # Safe fallback inside Documents/ChessStats (blocks traversal, api_cache, user_prefs)
        docs_root = os.path.abspath(get_docs_dir())
        rel_doc = unquote(path).lstrip("/")
        if rel_doc:
            first_seg = rel_doc.split("/", 1)[0].lower()
            if first_seg not in ("api_cache", "user_prefs.json"):
                candidate = os.path.abspath(os.path.join(docs_root, rel_doc))
                if (
                    os.path.commonpath([docs_root, candidate]) == docs_root
                    and os.path.isfile(candidate)
                ):
                    self._send_file(candidate)
                    return

        self._send_json(404, {"error": "Not found"})

    def do_POST(self) -> None:
        app_srv: OverlayServer = self.server.overlay_server  # type: ignore[attr-defined]
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/preset":
            payload = self._read_json_body(allow_empty=False)
            if payload is None:
                return
            requested = str(payload.get("preset") or "").strip()
            if not requested:
                self._send_json(400, {"error": "Preset slug is required"})
                return

            available = {p.slug: p for p in app_srv.registry.list_presets()}
            target = available.get(requested.lower())
            if target is None:
                self._send_json(400, {"error": f"Unknown preset '{requested}'"})
                return

            app_srv.apply_preset_selection(target.slug)
            self._send_json(
                200,
                {
                    "ok": True,
                    "preset": target.slug,
                    "version": app_srv.tracker.get_version(),
                },
            )
            return

        if path == "/api/config":
            payload = self._read_json_body(allow_empty=False)
            if payload is None:
                return
            try:
                cfg, restart_needed = app_srv.apply_config_update(payload)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(
                200,
                {
                    "ok": True,
                    "config": cfg.to_dict(),
                    "version": app_srv.tracker.get_version(),
                    "port_restart_required": restart_needed,
                },
            )
            return

        if path == "/api/config/reset":
            fresh = app_srv.reset_config()
            self._send_json(
                200,
                {
                    "ok": True,
                    "config": fresh.to_dict(),
                    "version": app_srv.tracker.get_version(),
                },
            )
            return

        if path == "/api/refresh":
            app_srv.tracker.trigger_refresh()
            self._send_json(200, {"ok": True})
            return

        if path == "/api/cache/clear":
            removed = app_srv.tracker.clear_cache()
            self._send_json(200, {"ok": True, "removed": removed})
            return

        if path == "/api/open-folder":
            payload = self._read_json_body(allow_empty=True)
            if payload is None:
                return
            target = str(payload.get("target") or "data").strip().lower()
            try:
                folder_path, opened = app_srv.open_local_folder(target)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            self._send_json(200, {"ok": True, "path": folder_path, "opened": opened})
            return

        if path == "/api/shutdown":
            ok = app_srv.request_shutdown()
            if not ok:
                self._send_json(501, {"ok": False, "error": "Shutdown not available"})
                return
            self._send_json(200, {"ok": True})
            return

        self._send_json(404, {"error": "Not found"})


class OverlayServer:
    """Lifecycle wrapper around local multi-threaded HTTP overlay & Web Studio server."""

    def __init__(
        self,
        tracker: TrackerService,
        registry: Optional[PresetRegistry] = None,
        port: int = 8001,
        host: str = "127.0.0.1",
        on_preset_selected: Optional[Callable[[str], None]] = None,
        on_config_persist: Optional[Callable[[AppConfig], None]] = save_config,
        on_shutdown: Optional[Callable[[], None]] = None,
        folder_opener: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.tracker = tracker
        self.registry = registry or PresetRegistry()
        self.host = host
        self._requested_port = int(port)
        self._on_preset_selected = on_preset_selected
        self._on_config_persist = on_config_persist
        self._on_shutdown = on_shutdown
        self._folder_opener = folder_opener

        self._httpd = _BoundThreadingHTTPServer(
            (self.host, self._requested_port),
            _OverlayRequestHandler,
            self,
        )
        self._thread: Optional[threading.Thread] = None

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def _persist_config(self, cfg: AppConfig) -> None:
        if self._on_config_persist is not None:
            try:
                self._on_config_persist(cfg)
            except Exception:
                pass

    def apply_preset_selection(self, slug: str) -> None:
        cfg = self.tracker.get_config()
        cfg.display.preset = slug
        self.tracker.update_config(cfg, bump_version=True)
        self._persist_config(self.tracker.get_config())
        if self._on_preset_selected is not None:
            try:
                self._on_preset_selected(slug)
            except Exception:
                pass

    def apply_config_update(self, payload: dict[str, Any]) -> tuple[AppConfig, bool]:
        """Merge partial or full Web Studio configuration update, apply, and persist."""
        existing = self.tracker.get_config()
        merged = existing.to_dict()

        if "accounts" in payload:
            raw_accounts = payload["accounts"]
            if not isinstance(raw_accounts, list) or not all(isinstance(a, dict) for a in raw_accounts):
                raise ValueError("'accounts' must be a list of account objects.")
            merged["accounts"] = list(raw_accounts)

        if "start_datetime" in payload:
            raw_start = str(payload.get("start_datetime") or "").strip()
            if not raw_start:
                raise ValueError("Invalid start_datetime. Use YYYY-MM-DD HH:MM or YYYY-MM-DD.")
            try:
                parse_start_datetime(raw_start)
            except Exception as exc:
                raise ValueError("Invalid start_datetime. Use YYYY-MM-DD HH:MM or YYYY-MM-DD.") from exc
            merged["start_datetime"] = raw_start

        for section in ("filters", "goal", "display", "api"):
            if section in payload:
                sec_val = payload[section]
                if not isinstance(sec_val, dict):
                    raise ValueError(f"'{section}' must be an object.")
                base_sec = dict(merged.get(section) or {})
                base_sec.update(sec_val)
                merged[section] = base_sec

        if "display" in payload and isinstance(merged.get("display"), dict) and "preset" in payload["display"]:
            merged["display"]["preset"] = self.registry.resolve_slug(
                str(merged["display"].get("preset") or "")
            )

        if "port" in payload:
            merged["port"] = payload["port"]
        if "auto_open_browser" in payload:
            merged["auto_open_browser"] = bool(payload["auto_open_browser"])

        merged["session_baselines"] = dict(existing.session_baselines)

        new_cfg = AppConfig.from_dict(merged).normalized()
        self.tracker.update_config(new_cfg, bump_version=True)
        persisted = self.tracker.get_config()
        self._persist_config(persisted)

        if payload.get("trigger_sync") and any(a.enabled for a in persisted.accounts):
            self.tracker.trigger_refresh()

        return persisted, persisted.port != self.port

    def reset_config(self) -> AppConfig:
        """Delete user_prefs.json and reset active tracker config to defaults."""
        prefs_path = get_prefs_path()
        if os.path.exists(prefs_path):
            try:
                os.remove(prefs_path)
            except OSError:
                pass
        fresh = AppConfig().normalized()
        self.tracker.update_config(fresh, bump_version=True)
        return fresh

    def open_local_folder(self, target: str) -> tuple[str, bool]:
        """Open a whitelisted local application folder in the OS file explorer."""
        clean_target = (target or "data").strip().lower()
        target_map = {
            "data": get_docs_dir,
            "custom_presets": get_custom_presets_dir,
        }
        if clean_target not in target_map:
            raise ValueError(f"Unsupported folder target '{target}'.")
        folder_path = target_map[clean_target]()
        try:
            if self._folder_opener is not None:
                self._folder_opener(folder_path)
            elif sys.platform == "win32":
                os.startfile(folder_path)  # type: ignore[attr-defined]
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder_path])
            else:
                subprocess.Popen(["xdg-open", folder_path])
            return folder_path, True
        except Exception:
            return folder_path, False

    def request_shutdown(self) -> bool:
        """Schedule graceful shutdown so the HTTP response can flush first."""
        if self._on_shutdown is None:
            return False
        timer = threading.Timer(0.15, self._on_shutdown)
        timer.daemon = True
        timer.start()
        return True

    def build_state_payload(self) -> dict[str, Any]:
        """Return unified Web Studio state snapshot."""
        cfg = self.tracker.get_config()
        return {
            "version": self.tracker.get_version(),
            "app_version": __version__,
            "server_time": time.time(),
            "server": {
                "host": self.host,
                "port": self.port,
                "configured_port": cfg.port,
                "base_url": self.base_url(),
                "overlay_url": f"{self.base_url()}/overlay",
                "gallery_url": f"{self.base_url()}/gallery",
                "data_dir": get_docs_dir(),
                "custom_presets_dir": get_custom_presets_dir(),
                "user_agent": build_user_agent(cfg.api.contact),
                "can_shutdown": self._on_shutdown is not None,
            },
            "config": cfg.to_dict(),
            "snapshot": self.tracker.get_snapshot(),
            "health": self.tracker.get_live_health(),
        }

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            name="ChessStatsHTTPServer",
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        try:
            self._httpd.shutdown()
        except Exception:
            pass
        try:
            self._httpd.server_close()
        except Exception:
            pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)
