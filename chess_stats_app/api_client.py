"""TOS-compliant, strictly serial Chess.com Published-Data API client."""

from __future__ import annotations

import email.utils
import hashlib
import json
import os
import random
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Optional
from urllib.parse import quote

import requests

from chess_stats_app import APP_NAME, REPO_URL, __version__
from chess_stats_app.models import ApiHealthStatus, OfficialRatings, PlayerProfile
from chess_stats_app.paths import atomic_write_json, get_cache_dir

BASE_URL = "https://api.chess.com/pub"
_ARCHIVE_RE = re.compile(r"/games/(\d{4})/(\d{2})/?$")
_MAX_AGE_RE = re.compile(r"(?:^|,)\s*max-age=(\d+)", re.IGNORECASE)


class ChessApiError(Exception):
    """Base exception for Chess.com API failures."""


class RateLimitError(ChessApiError):
    """Raised when Chess.com responds with 429/5xx or backoff is active."""

    def __init__(self, message: str, retry_after: float = 15.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class PlayerNotFoundError(ChessApiError):
    """Raised when a player profile or endpoint returns HTTP 404/410."""


def build_user_agent(contact: str = "") -> str:
    """Build a Chess.com PubAPI-compliant User-Agent header."""
    clean = (contact or "").strip()
    if clean:
        return f"{APP_NAME}/{__version__} ({REPO_URL}; contact: {clean})"
    return f"{APP_NAME}/{__version__} ({REPO_URL}; obs-overlay-client)"


def normalize_username(username: str) -> str:
    """Lowercase and URL-encode a Chess.com username for PubAPI paths."""
    return quote((username or "").strip().lower(), safe="")


def _parse_max_age(cache_control: Optional[str]) -> Optional[int]:
    if not cache_control:
        return None
    match = _MAX_AGE_RE.search(cache_control)
    if not match:
        return None
    try:
        return max(0, int(match.group(1)))
    except ValueError:
        return None


def _parse_retry_after(header_value: Optional[str]) -> Optional[float]:
    if not header_value:
        return None
    raw = header_value.strip()
    try:
        return max(1.0, float(raw))
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        delta = (dt - datetime.now(timezone.utc)).total_seconds()
        return max(1.0, delta)
    except Exception:
        return None


def _extract_rating_block(block: Any) -> Optional[dict[str, int]]:
    if not isinstance(block, dict):
        return None
    last = block.get("last") if isinstance(block.get("last"), dict) else {}
    best = block.get("best") if isinstance(block.get("best"), dict) else {}
    current_val = int(last.get("rating", 0) or 0)
    best_val = int(best.get("rating", 0) or 0)
    if current_val <= 0 and best_val <= 0:
        return None
    return {"current": current_val, "best": max(best_val, current_val)}


class ChessComClient:
    """Serial HTTP client with ETag/Last-Modified caching and 429 backoff."""

    def __init__(
        self,
        contact: str = "",
        min_request_gap: float = 0.35,
        timeout: float = 15.0,
        cache_dir: Optional[str] = None,
        session: Optional[requests.Session] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        time_fn: Callable[[], float] = time.time,
        monotonic_fn: Callable[[], float] = time.monotonic,
    ) -> None:
        self._contact = (contact or "").strip()
        self._min_request_gap = max(0.05, float(min_request_gap))
        self._timeout = float(timeout)
        self._cache_dir = cache_dir or get_cache_dir()
        os.makedirs(self._cache_dir, exist_ok=True)

        self._session = session or requests.Session()
        self._sleep = sleep_fn
        self._time = time_fn
        self._monotonic = monotonic_fn

        self._request_lock = threading.Lock()
        self._state_lock = threading.Lock()
        self._last_request_ts: float = 0.0
        self._backoff_attempt: int = 0
        self._recent_request_ts: deque[float] = deque()
        self._mem_cache: dict[str, tuple[dict[str, Any], Any]] = {}
        self._health = ApiHealthStatus(min_request_gap=self._min_request_gap)

        self.set_contact(self._contact)

    def set_contact(self, contact: str) -> None:
        """Update contact string and session headers."""
        with self._state_lock:
            self._contact = (contact or "").strip()
            self._health.has_contact = bool(self._contact)
            self._session.headers.update(
                {
                    "User-Agent": build_user_agent(self._contact),
                    "Accept": "application/json",
                    "Accept-Encoding": "gzip",
                }
            )

    def set_min_request_gap(self, gap: float) -> None:
        with self._state_lock:
            self._min_request_gap = max(0.05, float(gap))
            self._health.min_request_gap = self._min_request_gap

    @property
    def user_agent(self) -> str:
        return str(self._session.headers.get("User-Agent", ""))

    def _prune_recent_locked(self, now: float) -> None:
        cutoff = now - 60.0
        while self._recent_request_ts and self._recent_request_ts[0] < cutoff:
            self._recent_request_ts.popleft()

    def _record_request_locked(self, now: float) -> None:
        self._health.requests_total += 1
        self._recent_request_ts.append(now)
        self._prune_recent_locked(now)
        self._health.requests_last_minute = len(self._recent_request_ts)

    def get_health(self) -> ApiHealthStatus:
        now = self._time()
        with self._state_lock:
            self._prune_recent_locked(now)
            return ApiHealthStatus(
                status=self._health.status,
                rate_limited=self._health.rate_limited,
                backoff_until=self._health.backoff_until,
                requests_total=self._health.requests_total,
                requests_200=self._health.requests_200,
                requests_last_minute=len(self._recent_request_ts),
                cache_hits_304=self._health.cache_hits_304,
                cache_hits_local=self._health.cache_hits_local,
                rate_limit_hits=self._health.rate_limit_hits,
                last_sync_iso=self._health.last_sync_iso,
                last_error=self._health.last_error,
                next_poll_at=self._health.next_poll_at,
                poll_interval=self._health.poll_interval,
                min_request_gap=self._health.min_request_gap,
                has_contact=self._health.has_contact,
            )

    def clear_cache(self) -> int:
        """Delete cached API payloads and metadata from memory and disk."""
        removed = 0
        with self._request_lock:
            self._mem_cache.clear()
            if os.path.isdir(self._cache_dir):
                for name in os.listdir(self._cache_dir):
                    if name.endswith(".json"):
                        try:
                            os.remove(os.path.join(self._cache_dir, name))
                            removed += 1
                        except OSError:
                            pass
        return removed

    def _cache_paths(self, url: str) -> tuple[str, str]:
        digest = hashlib.sha256(url.encode("utf-8")).hexdigest()
        return (
            os.path.join(self._cache_dir, f"{digest}.json"),
            os.path.join(self._cache_dir, f"{digest}.meta.json"),
        )

    def _read_cache(self, url: str) -> tuple[Optional[dict[str, Any]], Any]:
        if url in self._mem_cache:
            return self._mem_cache[url]
        data_path, meta_path = self._cache_paths(url)
        if not (os.path.exists(data_path) and os.path.exists(meta_path)):
            return None, None
        try:
            with open(meta_path, "r", encoding="utf-8") as mf:
                meta = json.load(mf)
            with open(data_path, "r", encoding="utf-8") as df:
                payload = json.load(df)
            if isinstance(meta, dict):
                self._mem_cache[url] = (meta, payload)
                return meta, payload
        except Exception:
            return None, None
        return None, None

    def _write_cache(self, url: str, meta: dict[str, Any], payload: Any) -> None:
        data_path, meta_path = self._cache_paths(url)
        self._mem_cache[url] = (meta, payload)
        try:
            atomic_write_json(data_path, payload, indent=None)
            atomic_write_json(meta_path, meta, indent=2)
        except OSError:
            pass

    def _apply_rate_limit(self, wait_seconds: float, error_msg: str) -> RateLimitError:
        until = self._time() + wait_seconds
        with self._state_lock:
            self._backoff_attempt += 1
            self._health.rate_limit_hits += 1
            self._health.status = "rate_limited"
            self._health.rate_limited = True
            self._health.backoff_until = until
            self._health.last_error = error_msg
        return RateLimitError(error_msg, retry_after=wait_seconds)

    def _compute_backoff(self, retry_after_header: Optional[str]) -> float:
        parsed = _parse_retry_after(retry_after_header)
        if parsed is not None:
            return parsed
        with self._state_lock:
            attempt = self._backoff_attempt
        base = min(300.0, 15.0 * (2 ** attempt))
        return base + random.uniform(0.5, 2.5)

    def fetch_json(
        self,
        url: str,
        *,
        local_ttl: Optional[int] = None,
        respect_ttl: bool = False,
        force_revalidate: bool = False,
        mark_immutable: bool = False,
    ) -> Any:
        """Fetch JSON from *url* serially with conditional ETag/Last-Modified caching."""
        with self._request_lock:
            now = self._time()
            meta, cached_payload = self._read_cache(url)

            if meta is not None and cached_payload is not None and not force_revalidate:
                is_immutable_hit = bool(meta.get("immutable")) or mark_immutable
                expires_at = meta.get("expires_at")
                is_ttl_hit = (
                    respect_ttl
                    and expires_at is not None
                    and now < float(expires_at)
                )
                if is_immutable_hit or is_ttl_hit:
                    if mark_immutable and not meta.get("immutable"):
                        meta = dict(meta)
                        meta["immutable"] = True
                        self._write_cache(url, meta, cached_payload)
                    with self._state_lock:
                        self._health.cache_hits_local += 1
                    return cached_payload

            with self._state_lock:
                backoff_until = self._health.backoff_until
                gap = self._min_request_gap

            if backoff_until is not None and now < backoff_until:
                remaining = max(1.0, backoff_until - now)
                raise RateLimitError(
                    f"Rate-limit backoff active ({remaining:.0f}s remaining).",
                    retry_after=remaining,
                )

            # Enforce serial spacing between outbound HTTP calls
            mono_now = self._monotonic()
            if self._last_request_ts > 0:
                elapsed = mono_now - self._last_request_ts
                if elapsed < gap:
                    self._sleep(gap - elapsed)

            req_headers: dict[str, str] = {}
            if meta is not None and cached_payload is not None:
                if meta.get("etag"):
                    req_headers["If-None-Match"] = str(meta["etag"])
                if meta.get("last_modified"):
                    req_headers["If-Modified-Since"] = str(meta["last_modified"])

            try:
                resp = self._session.get(url, headers=req_headers, timeout=self._timeout)
            except requests.RequestException as exc:
                self._last_request_ts = self._monotonic()
                now_err = self._time()
                with self._state_lock:
                    self._record_request_locked(now_err)
                    self._health.status = "error"
                    self._health.last_error = str(exc)
                raise ChessApiError(f"Network error requesting {url}: {exc}") from exc

            self._last_request_ts = self._monotonic()
            now_after = self._time()

            with self._state_lock:
                self._record_request_locked(now_after)

            if resp.status_code == 304 and cached_payload is not None:
                max_age = _parse_max_age(resp.headers.get("Cache-Control"))
                ttl_window = max(local_ttl or 0, max_age or 0) if respect_ttl else (max_age or 0)
                updated_meta = dict(meta or {})
                updated_meta.update(
                    {
                        "url": url,
                        "etag": resp.headers.get("ETag") or updated_meta.get("etag"),
                        "last_modified": resp.headers.get("Last-Modified") or updated_meta.get("last_modified"),
                        "cached_at": now_after,
                        "expires_at": (now_after + ttl_window) if ttl_window > 0 else updated_meta.get("expires_at"),
                        "immutable": bool(updated_meta.get("immutable") or mark_immutable),
                    }
                )
                self._write_cache(url, updated_meta, cached_payload)
                with self._state_lock:
                    self._backoff_attempt = 0
                    self._health.status = "ok"
                    self._health.rate_limited = False
                    self._health.backoff_until = None
                    self._health.cache_hits_304 += 1
                    self._health.last_error = None
                    self._health.last_sync_iso = datetime.now(timezone.utc).isoformat()
                return cached_payload

            if resp.status_code == 200:
                try:
                    payload = resp.json()
                except ValueError as exc:
                    with self._state_lock:
                        self._health.status = "error"
                        self._health.last_error = "Invalid JSON from Chess.com API"
                    raise ChessApiError(f"Invalid JSON from {url}") from exc

                max_age = _parse_max_age(resp.headers.get("Cache-Control"))
                ttl_window = max(local_ttl or 0, max_age or 0) if respect_ttl else (max_age or 0)
                new_meta = {
                    "url": url,
                    "etag": resp.headers.get("ETag"),
                    "last_modified": resp.headers.get("Last-Modified"),
                    "cached_at": now_after,
                    "expires_at": (now_after + ttl_window) if ttl_window > 0 else None,
                    "immutable": bool(mark_immutable),
                }
                self._write_cache(url, new_meta, payload)
                with self._state_lock:
                    self._backoff_attempt = 0
                    self._health.requests_200 += 1
                    self._health.status = "ok"
                    self._health.rate_limited = False
                    self._health.backoff_until = None
                    self._health.last_error = None
                    self._health.last_sync_iso = datetime.now(timezone.utc).isoformat()
                return payload

            if resp.status_code == 429 or resp.status_code in (502, 503, 504):
                wait_s = self._compute_backoff(resp.headers.get("Retry-After"))
                raise self._apply_rate_limit(
                    wait_s,
                    f"HTTP {resp.status_code} from Chess.com API; backing off for {wait_s:.0f}s.",
                )

            if resp.status_code in (404, 410):
                raise PlayerNotFoundError(f"Resource not found (HTTP {resp.status_code}): {url}")

            with self._state_lock:
                self._health.status = "error"
                self._health.last_error = f"HTTP {resp.status_code}"
            raise ChessApiError(f"Unexpected HTTP {resp.status_code} for {url}")

    def get_player_profile(self, username: str) -> PlayerProfile:
        user_slug = normalize_username(username)
        url = f"{BASE_URL}/player/{user_slug}"
        data = self.fetch_json(url, local_ttl=21600, respect_ttl=True)
        return PlayerProfile(
            username=str(data.get("username") or username.strip()),
            title=data.get("title"),
            avatar=data.get("avatar"),
            name=data.get("name"),
        )

    def get_player_stats(self, username: str) -> OfficialRatings:
        user_slug = normalize_username(username)
        url = f"{BASE_URL}/player/{user_slug}/stats"
        data = self.fetch_json(url, respect_ttl=False)
        ratings: dict[str, dict[str, int]] = {}
        for tc in ("bullet", "blitz", "rapid", "daily"):
            block = _extract_rating_block(data.get(f"chess_{tc}"))
            if block is not None:
                ratings[tc] = block
        return OfficialRatings(ratings=ratings)

    def get_game_archives(
        self, username: str, force_revalidate: bool = False
    ) -> list[tuple[int, int, str]]:
        user_slug = normalize_username(username)
        url = f"{BASE_URL}/player/{user_slug}/games/archives"
        data = self.fetch_json(
            url,
            local_ttl=300,
            respect_ttl=True,
            force_revalidate=force_revalidate,
        )
        archives: list[tuple[int, int, str]] = []
        for entry in data.get("archives", []) or []:
            match = _ARCHIVE_RE.search(str(entry))
            if match:
                archives.append((int(match.group(1)), int(match.group(2)), str(entry)))
        archives.sort(key=lambda item: (item[0], item[1]))
        return archives

    def get_monthly_games(
        self,
        username: str,
        year: int,
        month: int,
        is_immutable: bool = False,
    ) -> list[dict[str, Any]]:
        user_slug = normalize_username(username)
        url = f"{BASE_URL}/player/{user_slug}/games/{year}/{month:02d}"
        data = self.fetch_json(
            url,
            respect_ttl=False,
            mark_immutable=is_immutable,
        )
        games = data.get("games", [])
        return list(games) if isinstance(games, list) else []
