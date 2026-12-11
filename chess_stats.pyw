"""Thin launcher for ChessStatsOBS v4.0 (GUI or headless OBS server mode)."""

from __future__ import annotations

import argparse
import signal
import sys
import time

from chess_stats_app.config import load_config
from chess_stats_app.presets import PresetRegistry
from chess_stats_app.server import OverlayServer
from chess_stats_app.tracker import TrackerService


def _set_windows_app_id() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("chess_stats.live_stats.4.0")
    except Exception:
        pass


def run_headless(port_override: int | None = None) -> int:
    cfg = load_config()
    if port_override is not None:
        cfg.port = port_override
        cfg = cfg.normalized()

    tracker = TrackerService(cfg)
    registry = PresetRegistry()
    server = OverlayServer(tracker, registry=registry, port=cfg.port)

    tracker.start()
    server.start()
    print(f"ChessStatsOBS v4.0 headless running at {server.base_url()}/overlay")
    print(f"Style Gallery available at {server.base_url()}/gallery")

    stop = False

    def _handle_sig(_sig, _frame) -> None:
        nonlocal stop
        stop = True

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    try:
        while not stop:
            time.sleep(0.5)
    finally:
        tracker.stop()
        server.stop()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chess.com Live Stats OBS Overlay v4.0")
    parser.add_argument("--headless", action="store_true", help="Run background tracker and HTTP server without Tkinter GUI.")
    parser.add_argument("--port", type=int, default=None, help="Override HTTP overlay port.")
    args = parser.parse_args(argv)

    _set_windows_app_id()

    if args.headless:
        return run_headless(port_override=args.port)

    import tkinter as tk
    from chess_stats_app.gui import StatsApp

    if args.port is not None:
        from chess_stats_app.config import save_config
        cfg = load_config()
        cfg.port = args.port
        save_config(cfg)

    root = tk.Tk()
    app = StatsApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_stop)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
