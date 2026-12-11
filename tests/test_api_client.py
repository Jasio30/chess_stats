"""Tests for TOS-compliant ChessComClient (headers, caching, backoff, serial locking)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from typing import Any

from chess_stats_app.api_client import (
    ChessComClient,
    PlayerNotFoundError,
    RateLimitError,
    build_user_agent,
    normalize_username,
)


class _FakeResponse:
    def __init__(self, status_code: int, payload: Any = None, headers: dict[str, str] | None = None) -> None:
        self.status_code = status_code
        self._payload = payload
        self.headers = headers or {}

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeSession:
    def __init__(self, handler) -> None:
        self.headers: dict[str, str] = {}
        self._handler = handler
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.active_in_flight = 0
        self.max_in_flight = 0
        self._probe_lock = threading.Lock()

    def get(self, url: str, headers: dict[str, str] | None = None, timeout: float = 15.0):
        with self._probe_lock:
            self.active_in_flight += 1
            if self.active_in_flight > self.max_in_flight:
                self.max_in_flight = self.active_in_flight
        try:
            self.calls.append((url, dict(headers or {})))
            return self._handler(url, dict(headers or {}))
        finally:
            with self._probe_lock:
                self.active_in_flight -= 1


class TestChessComClient(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_user_agent_and_username_normalization(self) -> None:
        ua_with = build_user_agent("streamer@example.org")
        ua_without = build_user_agent("")
        self.assertIn("streamer@example.org", ua_with)
        self.assertNotIn("your_email@example.com", ua_with)
        self.assertNotIn("your_email@example.com", ua_without)
        self.assertIn("ChessStatsOBS/", ua_without)

        self.assertEqual(normalize_username("  Hikaru_Test "), "hikaru_test")
        self.assertEqual(normalize_username("User Name"), "user%20name")

    def test_session_headers_and_etag_304_caching(self) -> None:
        call_num = 0

        def handler(url: str, req_headers: dict[str, str]):
            nonlocal call_num
            call_num += 1
            if call_num == 1:
                return _FakeResponse(
                    200,
                    {"chess_blitz": {"last": {"rating": 1820}, "best": {"rating": 1900}}},
                    headers={"ETag": '"etag-v1"', "Last-Modified": "Mon, 01 Dec 2026 10:00:00 GMT"},
                )
            self.assertEqual(req_headers.get("If-None-Match"), '"etag-v1"')
            self.assertEqual(req_headers.get("If-Modified-Since"), "Mon, 01 Dec 2026 10:00:00 GMT")
            return _FakeResponse(304, headers={"ETag": '"etag-v1"'})

        session = _FakeSession(handler)
        client = ChessComClient(
            contact="test@chess.example",
            min_request_gap=0.05,
            cache_dir=self.tmp.name,
            session=session,  # type: ignore[arg-type]
            sleep_fn=lambda _s: None,
        )
        self.assertEqual(session.headers.get("Accept-Encoding"), "gzip")
        self.assertIn("test@chess.example", session.headers.get("User-Agent", ""))

        r1 = client.get_player_stats("MixedCaseUser")
        r2 = client.get_player_stats("MixedCaseUser")
        self.assertEqual(r1["blitz"]["current"], 1820)
        self.assertEqual(r2["blitz"]["current"], 1820)
        self.assertIn("/player/mixedcaseuser/stats", session.calls[0][0])

        health = client.get_health()
        self.assertEqual(health.requests_total, 2)
        self.assertEqual(health.requests_200, 1)
        self.assertEqual(health.cache_hits_304, 1)
        self.assertEqual(health.requests_last_minute, 2)
        self.assertTrue(health.has_contact)

    def test_immutable_past_month_uses_disk_cache(self) -> None:
        def handler(_url: str, _hdrs: dict[str, str]):
            return _FakeResponse(200, {"games": [{"url": "https://chess.com/game/1"}]}, headers={"ETag": '"m1"'})

        session = _FakeSession(handler)
        c1 = ChessComClient(cache_dir=self.tmp.name, session=session, sleep_fn=lambda _s: None)  # type: ignore[arg-type]
        games1 = c1.get_monthly_games("Tester", 2026, 1, is_immutable=True)
        self.assertEqual(len(games1), 1)
        self.assertEqual(len(session.calls), 1)

        # New client reading from same disk cache directory hits local cache with 0 HTTP requests
        c2 = ChessComClient(cache_dir=self.tmp.name, session=session, sleep_fn=lambda _s: None)  # type: ignore[arg-type]
        games2 = c2.get_monthly_games("Tester", 2026, 1, is_immutable=True)
        self.assertEqual(games2, games1)
        self.assertEqual(len(session.calls), 1)
        self.assertEqual(c2.get_health().cache_hits_local, 1)

    def test_429_rate_limit_backoff_and_404_not_found(self) -> None:
        def handler(url: str, _hdrs: dict[str, str]):
            if "missing" in url:
                return _FakeResponse(404, {"message": "Not found"})
            return _FakeResponse(429, {}, headers={"Retry-After": "42"})

        session = _FakeSession(handler)
        now_box = [1000.0]
        client = ChessComClient(
            cache_dir=self.tmp.name,
            session=session,  # type: ignore[arg-type]
            sleep_fn=lambda _s: None,
            time_fn=lambda: now_box[0],
        )

        with self.assertRaises(PlayerNotFoundError):
            client.get_player_profile("missing")

        with self.assertRaises(RateLimitError) as ctx:
            client.get_player_stats("player1")
        self.assertEqual(ctx.exception.retry_after, 42.0)

        health = client.get_health()
        self.assertTrue(health.rate_limited)
        self.assertEqual(health.status, "rate_limited")
        self.assertEqual(health.backoff_until, 1042.0)
        self.assertEqual(health.rate_limit_hits, 1)
        self.assertFalse(health.has_contact)

        # Subsequent call during backoff must not hit network
        calls_before = len(session.calls)
        with self.assertRaises(RateLimitError):
            client.get_player_stats("player1")
        self.assertEqual(len(session.calls), calls_before)

    def test_strict_serial_execution_under_concurrent_threads(self) -> None:
        def handler(_url: str, _hdrs: dict[str, str]):
            time.sleep(0.02)
            return _FakeResponse(200, {"archives": []})

        session = _FakeSession(handler)
        client = ChessComClient(
            min_request_gap=0.05,
            cache_dir=self.tmp.name,
            session=session,  # type: ignore[arg-type]
            sleep_fn=lambda _s: None,
        )

        errors: list[Exception] = []

        def worker(idx: int) -> None:
            try:
                client.get_game_archives(f"user{idx}", force_revalidate=True)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        self.assertEqual(session.max_in_flight, 1)


if __name__ == "__main__":
    unittest.main()
