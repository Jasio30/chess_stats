"""Multi-threaded local HTTP server for OBS browser sources and Style Gallery."""

from __future__ import annotations

import json
import mimetypes
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Optional
from urllib.parse import parse_qs, unquote, urlparse

from chess_stats_app.paths import (
    atomic_write_text,
    get_docs_dir,
    get_legacy_html_path,
    get_static_dir,
)
from chess_stats_app.presets import PresetRegistry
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

        if path == "/":
            target = "/overlay" + (f"?{parsed.query}" if parsed.query else "")
            self.send_response(302)
            self.send_header("Location", target)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return

        if path in ("/overlay", "/stats.html"):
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

        if path in ("/gallery", "/preview"):
            gallery_path = os.path.join(get_static_dir(), "gallery.html")
            if os.path.isfile(gallery_path):
                self._send_file(gallery_path)
            else:
                self._send_json(404, {"error": "Gallery not found"})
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

        if path in ("/api/version", "/version.json"):
            self._send_json(200, {"version": app_srv.tracker.get_version()})
            return

        if path == "/summary_stats.json":
            summary = app_srv.tracker.get_legacy_summary(
                account=q1("account"),
                tc=q1("tc"),
            )
            self._send_json(200, summary)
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
        if parsed.path != "/api/preset":
            self._send_json(404, {"error": "Not found"})
            return

        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(400, {"error": "Invalid Content-Length"})
            return

        if length <= 0 or length > 65536:
            self._send_json(400, {"error": "Invalid request body size"})
            return

        try:
            body = self.rfile.read(length)
            payload = json.loads(body.decode("utf-8"))
        except Exception:
            self._send_json(400, {"error": "Invalid JSON body"})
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


class OverlayServer:
    """Lifecycle wrapper around local multi-threaded HTTP overlay server."""

    def __init__(
        self,
        tracker: TrackerService,
        registry: Optional[PresetRegistry] = None,
        port: int = 8001,
        host: str = "127.0.0.1",
        on_preset_selected: Optional[Callable[[str], None]] = None,
    ) -> None:
        self.tracker = tracker
        self.registry = registry or PresetRegistry()
        self.host = host
        self._requested_port = int(port)
        self._on_preset_selected = on_preset_selected

        self._httpd = _BoundThreadingHTTPServer(
            (self.host, self._requested_port),
            _OverlayRequestHandler,
            self,
        )
        self._thread: Optional[threading.Thread] = None
        self.sync_legacy_html()

    @property
    def port(self) -> int:
        return int(self._httpd.server_address[1])

    def base_url(self) -> str:
        return f"http://{self.host}:{self.port}"

    def sync_legacy_html(self, slug: Optional[str] = None) -> None:
        target_slug = slug or self.tracker.get_config().display.preset
        html = self.registry.read_preset_html(target_slug)
        try:
            atomic_write_text(get_legacy_html_path(), html, encoding="utf-8")
        except OSError:
            pass

    def apply_preset_selection(self, slug: str) -> None:
        cfg = self.tracker.get_config()
        cfg.display.preset = slug
        self.tracker.update_config(cfg, bump_version=True)
        self.sync_legacy_html(slug)
        if self._on_preset_selected is not None:
            try:
                self._on_preset_selected(slug)
            except Exception:
                pass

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
