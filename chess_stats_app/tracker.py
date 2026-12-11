"""Background polling service coordinating Chess.com API fetches and local stats state."""

from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from chess_stats_app.api_client import (
    ChessApiError,
    ChessComClient,
    PlayerNotFoundError,
    RateLimitError,
)
from chess_stats_app.config import AppConfig, parse_start_datetime
from chess_stats_app.models import ApiHealthStatus, GameRecord, OfficialRatings
from chess_stats_app.paths import (
    atomic_write_json,
    get_full_stats_path,
    get_legacy_summary_path,
    get_version_path,
)
from chess_stats_app.stats_engine import (
    build_session_snapshot,
    filter_snapshot,
    parse_raw_games,
    sanitize_snapshot_for_client,
)


def _prev_month(year: int, month: int) -> tuple[int, int]:
    if month <= 1:
        return year - 1, 12
    return year, month - 1


def _month_end_utc(year: int, month: int) -> datetime:
    if month >= 12:
        return datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    return datetime(year, month + 1, 1, tzinfo=timezone.utc)


class TrackerService:
    """Thread-safe service that serially polls Chess.com and exposes live snapshots."""

    def __init__(
        self,
        config: AppConfig,
        client: Optional[ChessComClient] = None,
        on_config_persist: Optional[Callable[[AppConfig], None]] = None,
    ) -> None:
        self._config = config.normalized()
        self._client = client or ChessComClient(
            contact=self._config.api.contact,
            min_request_gap=self._config.api.min_request_gap,
        )
        self._on_config_persist = on_config_persist

        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self._version: float = time.time()
        self._next_poll_at: Optional[float] = None
        self._last_bundles: list[dict[str, Any]] = []
        self._not_found_until: dict[str, float] = {}
        self._last_archive_revalidation: dict[str, float] = {}
        self._snapshot: dict[str, Any] = build_session_snapshot(
            self._config, [], self._enriched_health(self._config), self._version
        )
        self._write_outputs(self._snapshot)

    def _enriched_health(self, cfg: Optional[AppConfig] = None) -> ApiHealthStatus:
        h = self._client.get_health()
        with self._lock:
            target_cfg = cfg or self._config
            h.next_poll_at = self._next_poll_at
            h.poll_interval = target_cfg.api.poll_interval
        return h

    def get_live_health(self) -> dict[str, Any]:
        return self._enriched_health().to_dict()

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._wake_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="ChessStatsTracker", daemon=True
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        self._stop_event.set()
        self._wake_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def bump_version(self) -> float:
        with self._lock:
            self._version = time.time()
            ver = self._version
            self._snapshot["version"] = ver
        try:
            atomic_write_json(get_version_path(), {"version": ver}, indent=None)
        except OSError:
            pass
        return ver

    def get_version(self) -> float:
        with self._lock:
            return self._version

    def get_config(self) -> AppConfig:
        with self._lock:
            return self._config.normalized()

    def update_config(self, new_config: AppConfig, bump_version: bool = True) -> None:
        clean = new_config.normalized()
        with self._lock:
            old = self._config
            self._config = clean
            accounts_changed = (
                [(a.username.lower(), a.enabled) for a in old.accounts]
                != [(a.username.lower(), a.enabled) for a in clean.accounts]
                or old.start_datetime != clean.start_datetime
            )
            if old.start_datetime != clean.start_datetime:
                clean.session_baselines.clear()
                self._config.session_baselines.clear()
            if accounts_changed:
                self._not_found_until.clear()
                self._last_archive_revalidation.clear()
            bundles = list(self._last_bundles)

        self._client.set_contact(clean.api.contact)
        self._client.set_min_request_gap(clean.api.min_request_gap)

        if bump_version:
            ver = self.bump_version()
        else:
            ver = self.get_version()

        # Recompute snapshot immediately from latest fetched bundles so UI/overlay updates instantaneously
        enabled_names = {a.username.lower(): a for a in clean.accounts if a.enabled}
        filtered_bundles = []
        for b in bundles:
            uname = str(b.get("username") or "").lower()
            if uname in enabled_names:
                b_copy = dict(b)
                b_copy["label"] = enabled_names[uname].label
                filtered_bundles.append(b_copy)

        new_snap = build_session_snapshot(clean, filtered_bundles, self._enriched_health(clean), ver)
        with self._lock:
            self._snapshot = new_snap
        self._write_outputs(new_snap)

        if accounts_changed:
            self._wake_event.set()

    def trigger_refresh(self) -> None:
        with self._lock:
            self._not_found_until.clear()
            self._last_archive_revalidation.clear()
        self._wake_event.set()

    def clear_cache(self) -> int:
        removed = self._client.clear_cache()
        self.trigger_refresh()
        return removed

    def get_snapshot(
        self,
        *,
        account: Optional[str] = None,
        tc: Optional[str] = None,
        mode: Optional[str] = None,
    ) -> dict[str, Any]:
        with self._lock:
            base = self._snapshot
            if not (account or tc or mode):
                return sanitize_snapshot_for_client(base)
            sliced = filter_snapshot(base, account=account, tc=tc, mode=mode)
            return sanitize_snapshot_for_client(sliced)

    def get_legacy_summary(
        self,
        *,
        account: Optional[str] = None,
        tc: Optional[str] = None,
    ) -> list[int]:
        snap = self.get_snapshot(account=account, tc=tc)
        return list(snap.get("legacy", [0, 0, 0, 0, 0]))

    def _write_outputs(self, snapshot: dict[str, Any]) -> None:
        clean = sanitize_snapshot_for_client(snapshot)
        try:
            atomic_write_json(get_legacy_summary_path(), clean.get("legacy", [0, 0, 0, 0, 0]), indent=None)
            atomic_write_json(get_full_stats_path(), clean, indent=2)
        except OSError:
            pass

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            with self._lock:
                self._next_poll_at = None
            wait_seconds = self.poll_once()
            next_ts = time.time() + wait_seconds
            with self._lock:
                self._next_poll_at = next_ts
            enriched = self._enriched_health().to_dict()
            with self._lock:
                self._snapshot["health"] = enriched
            self._wake_event.wait(timeout=wait_seconds)
            self._wake_event.clear()

    def poll_once(self) -> float:
        """Execute one serial polling cycle across enabled accounts. Returns sleep duration."""
        cfg = self.get_config()
        enabled_accounts = [a for a in cfg.accounts if a.enabled]

        if not enabled_accounts:
            snap = build_session_snapshot(cfg, [], self._enriched_health(cfg), self.get_version())
            with self._lock:
                self._last_bundles = []
                self._snapshot = snap
            self._write_outputs(snap)
            return float(cfg.api.poll_interval)

        health = self._enriched_health(cfg)
        now_epoch = time.time()
        if health.backoff_until is not None and now_epoch < health.backoff_until:
            remaining = max(2.0, health.backoff_until - now_epoch)
            with self._lock:
                self._snapshot["health"] = health.to_dict()
            return min(remaining, float(cfg.api.poll_interval))

        start_dt = parse_start_datetime(cfg.start_datetime)
        start_ts = int(start_dt.timestamp())
        start_utc = datetime.fromtimestamp(start_ts, tz=timezone.utc)
        now_utc = datetime.now(timezone.utc)
        min_y, min_m = _prev_month(start_utc.year, start_utc.month)

        bundles: list[dict[str, Any]] = []
        baselines_updated = False
        rate_limited_sleep: Optional[float] = None

        for acc in enabled_accounts:
            if self._stop_event.is_set():
                break
            u_lower = acc.username.lower()

            neg_until = self._not_found_until.get(u_lower)
            if neg_until is not None and time.time() < neg_until:
                bundles.append(
                    {
                        "username": acc.username,
                        "label": acc.label,
                        "profile": None,
                        "official_ratings": OfficialRatings(),
                        "games": [],
                        "error": f"Player '{acc.username}' not found on Chess.com.",
                    }
                )
                continue

            try:
                profile = self._client.get_player_profile(acc.username)
                official_ratings = self._client.get_player_stats(acc.username)
                archives = self._client.get_game_archives(acc.username)

                # If current UTC month is absent from cached archives, revalidate gently once per 60s
                current_ym = (now_utc.year, now_utc.month)
                has_current_month = any((y, m) == current_ym for y, m, _ in archives)
                last_reval = self._last_archive_revalidation.get(u_lower, 0.0)
                if not has_current_month and (time.time() - last_reval) >= 60.0:
                    self._last_archive_revalidation[u_lower] = time.time()
                    archives = self._client.get_game_archives(acc.username, force_revalidate=True)

                selected_archives = [
                    (y, m, url)
                    for (y, m, url) in archives
                    if (y, m) >= (min_y, min_m) and (y, m) <= current_ym
                ]

                raw_games_all: list[dict[str, Any]] = []
                for ay, am, _ in selected_archives:
                    if self._stop_event.is_set():
                        break
                    month_end = _month_end_utc(ay, am)
                    is_immutable = now_utc >= (month_end + timedelta(hours=24))
                    monthly = self._client.get_monthly_games(
                        acc.username, ay, am, is_immutable=is_immutable
                    )
                    raw_games_all.extend(monthly)

                parsed_games = parse_raw_games(acc.username, raw_games_all)

                # Capture initial pre-session baseline from /stats only when no filtered prior or session games exist
                for tc, rdata in official_ratings.items():
                    b_key = f"{u_lower}:{tc}"
                    if b_key not in cfg.session_baselines and rdata.get("current", 0) > 0:
                        tc_games = [
                            g
                            for g in parsed_games
                            if g.time_class == tc
                            and g.player_rating > 0
                            and (not cfg.filters.rated_only or g.rated)
                            and (not cfg.filters.standard_only or g.rules == "chess")
                        ]
                        has_prior = any(g.end_time < start_ts for g in tc_games)
                        has_session = any(g.end_time >= start_ts for g in tc_games)
                        if not has_prior and not has_session:
                            cfg.session_baselines[b_key] = int(rdata["current"])
                            baselines_updated = True

                bundles.append(
                    {
                        "username": profile.username or acc.username,
                        "label": acc.label,
                        "profile": profile,
                        "official_ratings": official_ratings,
                        "games": parsed_games,
                        "error": None,
                    }
                )
            except PlayerNotFoundError:
                self._not_found_until[u_lower] = time.time() + 300.0
                bundles.append(
                    {
                        "username": acc.username,
                        "label": acc.label,
                        "profile": None,
                        "official_ratings": OfficialRatings(),
                        "games": [],
                        "error": f"Player '{acc.username}' not found on Chess.com.",
                    }
                )
            except RateLimitError as exc:
                rate_limited_sleep = max(5.0, float(exc.retry_after))
                break
            except ChessApiError as exc:
                bundles.append(
                    {
                        "username": acc.username,
                        "label": acc.label,
                        "profile": None,
                        "official_ratings": OfficialRatings(),
                        "games": [],
                        "error": str(exc),
                    }
                )

        if baselines_updated:
            with self._lock:
                self._config.session_baselines.update(cfg.session_baselines)
            if self._on_config_persist is not None:
                try:
                    self._on_config_persist(self.get_config())
                except Exception:
                    pass

        latest_health = self._enriched_health(cfg)
        if rate_limited_sleep is not None and not bundles:
            with self._lock:
                self._snapshot["health"] = latest_health.to_dict()
            self._write_outputs(self._snapshot)
            return min(rate_limited_sleep, 300.0)

        snap = build_session_snapshot(cfg, bundles, latest_health, self.get_version())
        with self._lock:
            self._last_bundles = bundles
            self._snapshot = snap
        self._write_outputs(snap)

        if rate_limited_sleep is not None:
            return min(rate_limited_sleep, 300.0)
        return float(cfg.api.poll_interval)
