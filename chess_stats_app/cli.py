"""Clean terminal launcher for ChessStatsOBS Web Studio and OBS overlay server."""

from __future__ import annotations

import argparse
import os
import signal
import sys
import threading
import webbrowser
from typing import Any, Callable, Optional

from chess_stats_app import __version__
from chess_stats_app.config import load_config, save_config
from chess_stats_app.paths import get_base_dir
from chess_stats_app.presets import PresetRegistry
from chess_stats_app.server import OverlayServer
from chess_stats_app.tracker import TrackerService

_CONSOLE_ICON_HANDLES: list[int] = []


def _resolve_icon_path() -> Optional[str]:
    """Return path to icon.ico if present in the application root."""
    path = os.path.join(get_base_dir(), "icon.ico")
    return path if os.path.isfile(path) else None


def _cleanup_windows_console_icons() -> None:
    """Release any Win32 console HICON handles created during startup."""
    if not _CONSOLE_ICON_HANDLES:
        return
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.DestroyIcon.argtypes = [wintypes.HICON]
            user32.DestroyIcon.restype = wintypes.BOOL
            for handle in _CONSOLE_ICON_HANDLES:
                try:
                    user32.DestroyIcon(wintypes.HICON(handle))
                except Exception:
                    pass
        except Exception:
            pass
    _CONSOLE_ICON_HANDLES.clear()


def _set_windows_console_icon(icon_path: Optional[str] = None) -> bool:
    """Apply icon.ico to the active Windows console window using 64-bit-safe Win32 calls."""
    if sys.platform != "win32":
        return False

    path = icon_path or _resolve_icon_path()
    if not path or not os.path.isfile(path):
        return False

    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32 = ctypes.WinDLL("user32", use_last_error=True)

        kernel32.GetConsoleWindow.restype = wintypes.HWND
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.LoadImageW.argtypes = [
            wintypes.HINSTANCE,
            wintypes.LPCWSTR,
            wintypes.UINT,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.UINT,
        ]
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.SendMessageW.argtypes = [
            wintypes.HWND,
            wintypes.UINT,
            wintypes.WPARAM,
            wintypes.LPARAM,
        ]
        user32.SendMessageW.restype = ctypes.c_ssize_t

        hwnd = kernel32.GetConsoleWindow()
        if not hwnd:
            return False

        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        SM_CXICON = 11
        SM_CYICON = 12
        SM_CXSMICON = 49
        SM_CYSMICON = 50

        cx_sm = user32.GetSystemMetrics(SM_CXSMICON) or 16
        cy_sm = user32.GetSystemMetrics(SM_CYSMICON) or 16
        cx_lg = user32.GetSystemMetrics(SM_CXICON) or 32
        cy_lg = user32.GetSystemMetrics(SM_CYICON) or 32

        hicon_small = user32.LoadImageW(None, path, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)
        hicon_big = user32.LoadImageW(None, path, IMAGE_ICON, cx_lg, cy_lg, LR_LOADFROMFILE)
        if not hicon_small and not hicon_big:
            return False

        _cleanup_windows_console_icons()
        if hicon_small:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, int(hicon_small))
            _CONSOLE_ICON_HANDLES.append(int(hicon_small))
        if hicon_big:
            user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, int(hicon_big))
            _CONSOLE_ICON_HANDLES.append(int(hicon_big))
            try:
                kernel32.SetConsoleIcon.argtypes = [wintypes.HANDLE]
                kernel32.SetConsoleIcon.restype = wintypes.BOOL
                kernel32.SetConsoleIcon(hicon_big)
            except Exception:
                pass
        return True
    except Exception:
        return False


def _enable_windows_ansi() -> bool:
    """Enable VT100 ANSI escapes, UTF-8 console output, icon, and title on Windows."""
    if sys.platform != "win32":
        return bool(sys.stdout and sys.stdout.isatty())

    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetConsoleTitleW(f"♟ ChessStatsOBS v{__version__}")
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("chess_stats.live_stats.4.0")
        except Exception:
            pass
        _set_windows_console_icon()
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            # ENABLE_VIRTUAL_TERMINAL_PROCESSING = 0x0004
            if kernel32.SetConsoleMode(handle, mode.value | 0x0004):
                return True
    except Exception:
        pass
    return False


def build_parser() -> argparse.ArgumentParser:
    """Create CLI argument parser for the ChessStatsOBS terminal launcher."""
    parser = argparse.ArgumentParser(
        prog="chess_stats.py",
        description=f"ChessStatsOBS v{__version__} — Local OBS Overlay Server & Web Studio",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="Override HTTP server port for this session (does not overwrite saved config).",
    )
    open_group = parser.add_mutually_exclusive_group()
    open_group.add_argument(
        "--open",
        action="store_true",
        help="Automatically open Web Studio in your default browser on launch.",
    )
    open_group.add_argument(
        "--no-open",
        action="store_true",
        help="Do not auto-open the browser even if enabled in saved settings.",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run without interactive keyboard prompt or auto-opening a browser.",
    )
    return parser


def format_banner(
    base_url: str,
    *,
    interactive: bool,
    port_fallback_note: str = "",
    use_color: bool = False,
) -> str:
    """Render clean terminal startup banner with clickable URLs and shortcuts."""
    c_cyan = "\033[96m" if use_color else ""
    c_green = "\033[92m" if use_color else ""
    c_yellow = "\033[93m" if use_color else ""
    c_dim = "\033[90m" if use_color else ""
    c_bold = "\033[1m" if use_color else ""
    c_reset = "\033[0m" if use_color else ""

    studio_url = base_url.rstrip("/")
    overlay_url = f"{studio_url}/overlay"
    gallery_url = f"{studio_url}/gallery"

    lines = [
        f"{c_cyan}╭──────────────────────────────────────────────────────────────────╮{c_reset}",
        f"{c_cyan}│{c_reset}  {c_bold}{c_green}ChessStatsOBS v{__version__}{c_reset}  ·  Live Chess.com OBS Studio & Server      {c_cyan}│{c_reset}",
        f"{c_cyan}╰──────────────────────────────────────────────────────────────────╯{c_reset}",
    ]

    if port_fallback_note:
        lines.append(f"  {c_yellow}! {port_fallback_note}{c_reset}")

    lines.extend(
        [
            "",
            f"  {c_bold}Click or Ctrl+Click to open in browser:{c_reset}",
            f"    Web Studio    :  {c_green}{studio_url}{c_reset}",
            f"    OBS Overlay   :  {c_cyan}{overlay_url}{c_reset}",
            f"    Style Gallery :  {c_cyan}{gallery_url}{c_reset}",
        ]
    )

    if interactive:
        lines.extend(
            [
                "",
                f"  {c_bold}Keyboard Shortcuts:{c_reset}",
                f"    {c_green}[Enter / O]{c_reset} Open Web Studio      {c_cyan}[V]{c_reset} Open OBS Overlay",
                f"    {c_cyan}[G]{c_reset}         Open Style Gallery   {c_cyan}[R]{c_reset} Sync Chess.com Now",
                f"    {c_yellow}[Q / Ctrl+C]{c_reset} Stop Server & Exit",
            ]
        )
    else:
        lines.extend(
            [
                "",
                f"  {c_dim}Running in non-interactive mode. Press Ctrl+C to stop.{c_reset}",
            ]
        )

    lines.append("")
    return "\n".join(lines)


def handle_terminal_command(
    key: str,
    *,
    base_url: str,
    tracker: TrackerService,
    open_url: Callable[[str], Any] = webbrowser.open,
) -> tuple[bool, Optional[str]]:
    """Dispatch a single terminal shortcut key. Returns (should_quit, status_message)."""
    clean_base = base_url.rstrip("/")
    norm = key.lower() if key not in ("\r", "\n", "\x03", "") else key

    if norm in ("", "\r", "\n", "o"):
        try:
            open_url(clean_base)
            return False, f"Opening Web Studio: {clean_base}"
        except Exception as exc:
            return False, f"Could not open browser: {exc}"

    if norm == "v":
        url = f"{clean_base}/overlay"
        try:
            open_url(url)
            return False, f"Opening OBS Overlay: {url}"
        except Exception as exc:
            return False, f"Could not open browser: {exc}"

    if norm == "g":
        url = f"{clean_base}/gallery"
        try:
            open_url(url)
            return False, f"Opening Style Gallery: {url}"
        except Exception as exc:
            return False, f"Could not open browser: {exc}"

    if norm == "r":
        tracker.trigger_refresh()
        return False, "Triggered immediate Chess.com sync."

    if norm in ("q", "\x03"):
        return True, "Stopping server..."

    return False, None


def _run_interactive_loop(
    stop_event: threading.Event,
    *,
    base_url: str,
    tracker: TrackerService,
) -> None:
    if sys.platform == "win32":
        import msvcrt

        while not stop_event.is_set():
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\x00", "\xe0"):
                    if msvcrt.kbhit():
                        msvcrt.getwch()
                    continue
                should_quit, msg = handle_terminal_command(
                    ch,
                    base_url=base_url,
                    tracker=tracker,
                )
                if msg:
                    print(f"  {msg}")
                if should_quit:
                    stop_event.set()
                    break
            stop_event.wait(0.1)
        return

    import select

    while not stop_event.is_set():
        try:
            ready, _, _ = select.select([sys.stdin], [], [], 0.25)
        except Exception:
            stop_event.wait(0.25)
            continue
        if not ready:
            continue
        line = sys.stdin.readline()
        if line == "":
            # EOF reached (e.g. background stdin closed) — keep serving until Ctrl+C / shutdown
            while not stop_event.is_set():
                stop_event.wait(0.25)
            return
        cmd = "\n" if line in ("\n", "\r\n") else line.strip()[:1]
        should_quit, msg = handle_terminal_command(
            cmd,
            base_url=base_url,
            tracker=tracker,
        )
        if msg:
            print(f"  {msg}")
        if should_quit:
            stop_event.set()
            break


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    use_color = _enable_windows_ansi()
    cfg = load_config()
    requested_port = args.port if args.port is not None else cfg.port

    stop_event = threading.Event()
    tracker = TrackerService(cfg, on_config_persist=save_config)
    registry = PresetRegistry()

    fallback_note = ""
    try:
        server = OverlayServer(
            tracker,
            registry=registry,
            port=requested_port,
            on_config_persist=save_config,
            on_shutdown=stop_event.set,
        )
    except OSError:
        server = OverlayServer(
            tracker,
            registry=registry,
            port=0,
            on_config_persist=save_config,
            on_shutdown=stop_event.set,
        )
        fallback_note = f"Port {requested_port} was busy; running on port {server.port} instead."

    def _handle_sig(_sig, _frame) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_sig)
    signal.signal(signal.SIGTERM, _handle_sig)

    tracker.start()
    server.start()

    is_tty = bool(sys.stdin and sys.stdin.isatty())
    interactive = (not args.headless) and is_tty

    print(
        format_banner(
            server.base_url(),
            interactive=interactive,
            port_fallback_note=fallback_note,
            use_color=use_color,
        ),
        flush=True,
    )

    should_open = args.open or ((not args.headless) and (not args.no_open) and cfg.auto_open_browser)
    if should_open:
        try:
            webbrowser.open(server.base_url())
        except Exception:
            pass

    try:
        if interactive:
            _run_interactive_loop(stop_event, base_url=server.base_url(), tracker=tracker)
        else:
            while not stop_event.is_set():
                stop_event.wait(0.25)
    except KeyboardInterrupt:
        stop_event.set()
    finally:
        tracker.stop()
        server.stop()
        _cleanup_windows_console_icons()
        print("  ChessStatsOBS stopped cleanly.")

    return 0
