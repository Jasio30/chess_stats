"""Package module entrypoint (`python -m chess_stats_app`)."""

from __future__ import annotations

from chess_stats_app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
