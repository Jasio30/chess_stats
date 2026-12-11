"""Tests for AppConfig validation, atomic persistence, and v3 migration."""

from __future__ import annotations

import json
import os
import tempfile
import unittest

from chess_stats_app.config import (
    AccountConfig,
    ApiConfig,
    AppConfig,
    DisplayConfig,
    load_config,
    parse_start_datetime,
    save_config,
)


class TestConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.prefs_path = os.path.join(self.tmp.name, "user_prefs.json")

    def test_legacy_v3_migration(self) -> None:
        with open(self.prefs_path, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "username": "LegacyStreamer",
                    "start_date": "2026-11-01",
                    "preset": "Cyberpunk Neon Edgy",
                },
                f,
            )
        cfg = load_config(self.prefs_path)
        self.assertEqual(len(cfg.accounts), 1)
        self.assertEqual(cfg.accounts[0].username, "LegacyStreamer")
        self.assertEqual(cfg.start_datetime, "2026-11-01 00:00")
        self.assertEqual(cfg.display.preset, "cyberpunk_neon_edgy")

        with open(self.prefs_path, "w", encoding="utf-8") as f:
            json.dump({"username": "u2", "start_date": "2026-11-02", "preset": "Default (Built-in)"}, f)
        cfg2 = load_config(self.prefs_path)
        self.assertEqual(cfg2.display.preset, "default_glass")

    def test_validation_clamping_deduplication_and_roundtrip(self) -> None:
        raw = AppConfig(
            accounts=[
                AccountConfig("  Alice ", "Main", True),
                AccountConfig("alice", "Dup", True),
                AccountConfig("Bob", "Alt", False),
            ],
            start_datetime="2026-12-11 19:30",
            display=DisplayConfig(preset="Royal Marble & Gold", scale=9.5),
            api=ApiConfig(contact=" dev@test.io ", poll_interval=2, min_request_gap=0.01),
            port=80,
        )
        saved = save_config(raw, self.prefs_path)
        loaded = load_config(self.prefs_path)

        self.assertEqual([a.username for a in loaded.accounts], ["Alice", "Bob"])
        self.assertEqual(loaded.api.poll_interval, 10)  # clamped >= 10s
        self.assertEqual(loaded.api.min_request_gap, 0.1)
        self.assertEqual(loaded.display.scale, 3.0)
        self.assertEqual(loaded.port, 1024)
        self.assertEqual(loaded.api.contact, "dev@test.io")
        self.assertEqual(saved.to_dict(), loaded.to_dict())

    def test_parse_start_datetime_formats(self) -> None:
        dt1 = parse_start_datetime("2026-12-11")
        dt2 = parse_start_datetime("2026-12-11 14:25")
        dt3 = parse_start_datetime("2026-12-11T14:25:00Z")
        self.assertIsNotNone(dt1.tzinfo)
        self.assertEqual((dt2.hour, dt2.minute), (14, 25))
        self.assertIsNotNone(dt3.tzinfo)


if __name__ == "__main__":
    unittest.main()
