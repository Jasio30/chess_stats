"""Filesystem paths, directory resolution, and atomic file helpers."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from typing import Any


def get_base_dir() -> str:
    """Return the application root directory (supports PyInstaller bundles)."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return sys._MEIPASS  # type: ignore[attr-defined]
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_docs_dir() -> str:
    """Return writable user data directory, respecting CHESS_STATS_DIR override."""
    override = os.environ.get("CHESS_STATS_DIR", "").strip()
    docs_dir = os.path.abspath(override) if override else os.path.join(
        os.path.expanduser("~"), "Documents", "ChessStats"
    )
    os.makedirs(docs_dir, exist_ok=True)
    return docs_dir


def get_presets_dir() -> str:
    """Return built-in HTML presets directory."""
    return os.path.join(get_base_dir(), "presetsHTML")


def get_static_dir() -> str:
    """Return shared static web assets directory."""
    return os.path.join(get_base_dir(), "chess_stats_app", "static")


def get_custom_presets_dir() -> str:
    """Return user custom presets directory inside Documents/ChessStats."""
    custom_dir = os.path.join(get_docs_dir(), "custom_presets")
    os.makedirs(custom_dir, exist_ok=True)
    return custom_dir


def get_cache_dir() -> str:
    """Return API disk cache directory inside Documents/ChessStats."""
    cache_dir = os.path.join(get_docs_dir(), "api_cache")
    os.makedirs(cache_dir, exist_ok=True)
    return cache_dir


def get_prefs_path() -> str:
    """Return user preferences JSON path."""
    return os.path.join(get_docs_dir(), "user_prefs.json")


def get_legacy_html_path() -> str:
    """Return legacy stats.html export path."""
    return os.path.join(get_docs_dir(), "stats.html")


def get_legacy_summary_path() -> str:
    """Return legacy summary_stats.json path."""
    return os.path.join(get_docs_dir(), "summary_stats.json")


def get_full_stats_path() -> str:
    """Return full session stats JSON snapshot path."""
    return os.path.join(get_docs_dir(), "full_stats.json")


def get_version_path() -> str:
    """Return version.json path for legacy/live reload signals."""
    return os.path.join(get_docs_dir(), "version.json")


def atomic_write_text(path: str, content: str, encoding: str = "utf-8") -> None:
    """Atomically write text to *path* using a same-directory temporary file."""
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".tmp", dir=parent)
    try:
        with os.fdopen(fd, "w", encoding=encoding) as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        except OSError:
            pass
        raise


def atomic_write_json(path: str, payload: Any, indent: int | None = 2) -> None:
    """Atomically serialize *payload* as UTF-8 JSON to *path*."""
    text = json.dumps(payload, indent=indent, ensure_ascii=False)
    atomic_write_text(path, text, encoding="utf-8")
