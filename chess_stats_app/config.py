"""Application configuration schema, validation, and legacy migration."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any, Optional

from chess_stats_app.paths import atomic_write_json, get_prefs_path

VALID_TIME_CONTROLS: tuple[str, ...] = ("bullet", "blitz", "rapid", "daily")
VALID_TRACKING_MODES: tuple[str, ...] = ("combined", "separate", "auto", "single")


def _clamp_int(value: Any, low: int, high: int, default: int) -> int:
    try:
        num = int(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


def _clamp_float(value: Any, low: float, high: float, default: float) -> float:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return default
    return max(low, min(high, num))


def resolve_legacy_preset_slug(name: str) -> str:
    """Convert legacy UI preset labels or filenames into canonical slugs."""
    raw = (name or "").strip()
    if not raw or raw.lower() in {"default (built-in)", "default", "default_glass", "default glass"}:
        return "default_glass"
    if raw.lower().endswith(".html"):
        raw = raw[:-5]
    return raw.lower().replace(" ", "_").replace("-", "_")


def default_start_datetime_str() -> str:
    """Return today at 00:00 in local time formatted as YYYY-MM-DD HH:MM."""
    now = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return now.strftime("%Y-%m-%d %H:%M")


def _attach_local_tz(dt: datetime) -> datetime:
    try:
        return dt.astimezone()
    except OSError:
        return dt.replace(tzinfo=datetime.now().astimezone().tzinfo)


def parse_start_datetime(value: str) -> datetime:
    """Parse session start string into a timezone-aware local datetime."""
    raw = (value or "").strip()
    if not raw:
        dt = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        return _attach_local_tz(dt)

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(raw, fmt)
            return _attach_local_tz(dt)
        except ValueError:
            continue

    iso_candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    dt = datetime.fromisoformat(iso_candidate)
    if dt.tzinfo is None:
        return _attach_local_tz(dt)
    return dt


@dataclass
class AccountConfig:
    username: str
    label: str = ""
    enabled: bool = True

    def normalized(self) -> "AccountConfig":
        clean_user = self.username.strip()
        clean_label = self.label.strip()
        return AccountConfig(username=clean_user, label=clean_label, enabled=bool(self.enabled))


@dataclass
class FilterConfig:
    time_controls: list[str] = field(default_factory=lambda: ["bullet", "blitz", "rapid"])
    tracking_mode: str = "combined"
    single_tc: str = "blitz"
    rated_only: bool = True
    standard_only: bool = True

    def normalized(self) -> "FilterConfig":
        tcs: list[str] = []
        for tc in self.time_controls or []:
            tc_l = str(tc).strip().lower()
            if tc_l in VALID_TIME_CONTROLS and tc_l not in tcs:
                tcs.append(tc_l)
        if not tcs:
            tcs = ["bullet", "blitz", "rapid"]

        mode = (self.tracking_mode or "combined").strip().lower()
        if mode not in VALID_TRACKING_MODES:
            mode = "combined"

        single = (self.single_tc or "blitz").strip().lower()
        if single not in VALID_TIME_CONTROLS:
            single = "blitz"

        return FilterConfig(
            time_controls=tcs,
            tracking_mode=mode,
            single_tc=single,
            rated_only=bool(self.rated_only),
            standard_only=bool(self.standard_only),
        )


@dataclass
class GoalConfig:
    enabled: bool = False
    title: str = "Road to 2000"
    time_control: str = "blitz"
    account: str = ""
    start_rating: Optional[int] = None
    target_rating: int = 2000

    def normalized(self) -> "GoalConfig":
        tc = (self.time_control or "blitz").strip().lower()
        if tc not in VALID_TIME_CONTROLS:
            tc = "blitz"

        start_r: Optional[int] = None
        if self.start_rating not in (None, "", 0):
            try:
                parsed = int(self.start_rating)
                if parsed > 0:
                    start_r = parsed
            except (TypeError, ValueError):
                start_r = None

        target_r = _clamp_int(self.target_rating, 100, 4000, 2000)
        title = (self.title or "").strip() or f"Road to {target_r}"
        return GoalConfig(
            enabled=bool(self.enabled),
            title=title,
            time_control=tc,
            account=(self.account or "").strip(),
            start_rating=start_r,
            target_rating=target_r,
        )


@dataclass
class DisplayConfig:
    preset: str = "default_glass"
    scale: float = 1.5
    show_header: bool = True
    show_streak: bool = True
    show_form: bool = True
    show_tc_breakdown: bool = False
    show_goal: bool = True
    show_accuracy: bool = True
    show_winrate: bool = True
    show_updated: bool = True
    show_flash: bool = True

    def normalized(self) -> "DisplayConfig":
        return DisplayConfig(
            preset=resolve_legacy_preset_slug(self.preset),
            scale=round(_clamp_float(self.scale, 0.5, 3.0, 1.5), 2),
            show_header=bool(self.show_header),
            show_streak=bool(self.show_streak),
            show_form=bool(self.show_form),
            show_tc_breakdown=bool(self.show_tc_breakdown),
            show_goal=bool(self.show_goal),
            show_accuracy=bool(self.show_accuracy),
            show_winrate=bool(self.show_winrate),
            show_updated=bool(self.show_updated),
            show_flash=bool(self.show_flash),
        )


@dataclass
class ApiConfig:
    contact: str = ""
    poll_interval: int = 15
    min_request_gap: float = 0.35

    def normalized(self) -> "ApiConfig":
        return ApiConfig(
            contact=(self.contact or "").strip(),
            poll_interval=_clamp_int(self.poll_interval, 10, 300, 15),
            min_request_gap=round(_clamp_float(self.min_request_gap, 0.1, 5.0, 0.35), 2),
        )


@dataclass
class AppConfig:
    accounts: list[AccountConfig] = field(default_factory=list)
    start_datetime: str = field(default_factory=default_start_datetime_str)
    filters: FilterConfig = field(default_factory=FilterConfig)
    goal: GoalConfig = field(default_factory=GoalConfig)
    display: DisplayConfig = field(default_factory=DisplayConfig)
    api: ApiConfig = field(default_factory=ApiConfig)
    port: int = 8001
    auto_open_browser: bool = False
    session_baselines: dict[str, int] = field(default_factory=dict)

    def normalized(self) -> "AppConfig":
        seen: set[str] = set()
        clean_accounts: list[AccountConfig] = []
        for acc in self.accounts or []:
            item = acc.normalized() if isinstance(acc, AccountConfig) else AccountConfig(**acc).normalized()
            key = item.username.lower()
            if key and key not in seen:
                seen.add(key)
                clean_accounts.append(item)

        try:
            parsed_dt = parse_start_datetime(self.start_datetime)
            clean_start = parsed_dt.strftime("%Y-%m-%d %H:%M")
        except Exception:
            clean_start = default_start_datetime_str()

        clean_baselines: dict[str, int] = {}
        for k, v in (self.session_baselines or {}).items():
            try:
                val = int(v)
                if val > 0:
                    clean_baselines[str(k).lower()] = val
            except (TypeError, ValueError):
                continue

        return AppConfig(
            accounts=clean_accounts,
            start_datetime=clean_start,
            filters=self.filters.normalized(),
            goal=self.goal.normalized(),
            display=self.display.normalized(),
            api=self.api.normalized(),
            port=_clamp_int(self.port, 1024, 65535, 8001),
            auto_open_browser=bool(self.auto_open_browser),
            session_baselines=clean_baselines,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.normalized())

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AppConfig":
        if not isinstance(raw, dict):
            return cls().normalized()

        # Detect legacy v3.x user_prefs.json format: {"username": ..., "start_date": ..., "preset": ...}
        if "accounts" not in raw and ("username" in raw or "start_date" in raw):
            legacy_user = str(raw.get("username", "") or "").strip()
            legacy_date = str(raw.get("start_date", "") or "").strip()
            legacy_preset = str(raw.get("preset", "") or "")
            accounts = [AccountConfig(username=legacy_user)] if legacy_user else []
            start_dt = f"{legacy_date} 00:00" if len(legacy_date) == 10 else (legacy_date or default_start_datetime_str())
            return cls(
                accounts=accounts,
                start_datetime=start_dt,
                display=DisplayConfig(preset=resolve_legacy_preset_slug(legacy_preset)),
            ).normalized()

        accounts_raw = raw.get("accounts", []) or []
        accounts = [
            AccountConfig(
                username=str(item.get("username", "")),
                label=str(item.get("label", "")),
                enabled=bool(item.get("enabled", True)),
            )
            for item in accounts_raw
            if isinstance(item, dict)
        ]

        filters_raw = raw.get("filters") or {}
        filters = FilterConfig(
            time_controls=list(filters_raw.get("time_controls", ["bullet", "blitz", "rapid"])),
            tracking_mode=str(filters_raw.get("tracking_mode", "combined")),
            single_tc=str(filters_raw.get("single_tc", "blitz")),
            rated_only=bool(filters_raw.get("rated_only", True)),
            standard_only=bool(filters_raw.get("standard_only", True)),
        )

        goal_raw = raw.get("goal") or {}
        goal = GoalConfig(
            enabled=bool(goal_raw.get("enabled", False)),
            title=str(goal_raw.get("title", "Road to 2000")),
            time_control=str(goal_raw.get("time_control", "blitz")),
            account=str(goal_raw.get("account", "")),
            start_rating=goal_raw.get("start_rating"),
            target_rating=goal_raw.get("target_rating", 2000),
        )

        display_raw = raw.get("display") or {}
        display = DisplayConfig(
            preset=str(display_raw.get("preset", "default_glass")),
            scale=display_raw.get("scale", 1.5),
            show_header=bool(display_raw.get("show_header", True)),
            show_streak=bool(display_raw.get("show_streak", True)),
            show_form=bool(display_raw.get("show_form", True)),
            show_tc_breakdown=bool(display_raw.get("show_tc_breakdown", False)),
            show_goal=bool(display_raw.get("show_goal", True)),
            show_accuracy=bool(display_raw.get("show_accuracy", True)),
            show_winrate=bool(display_raw.get("show_winrate", True)),
            show_updated=bool(display_raw.get("show_updated", True)),
            show_flash=bool(display_raw.get("show_flash", True)),
        )

        api_raw = raw.get("api") or {}
        api = ApiConfig(
            contact=str(api_raw.get("contact", "")),
            poll_interval=api_raw.get("poll_interval", 15),
            min_request_gap=api_raw.get("min_request_gap", 0.35),
        )

        return cls(
            accounts=accounts,
            start_datetime=str(raw.get("start_datetime") or default_start_datetime_str()),
            filters=filters,
            goal=goal,
            display=display,
            api=api,
            port=raw.get("port", 8001),
            auto_open_browser=bool(raw.get("auto_open_browser", False)),
            session_baselines=dict(raw.get("session_baselines") or {}),
        ).normalized()


def load_config(path: Optional[str] = None) -> AppConfig:
    """Load configuration from disk, migrating legacy v3 prefs if encountered."""
    prefs_path = path or get_prefs_path()
    if not os.path.exists(prefs_path):
        return AppConfig().normalized()
    try:
        with open(prefs_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return AppConfig.from_dict(data)
    except Exception:
        return AppConfig().normalized()


def save_config(cfg: AppConfig, path: Optional[str] = None) -> AppConfig:
    """Validate and atomically persist configuration to disk."""
    prefs_path = path or get_prefs_path()
    clean = cfg.normalized()
    atomic_write_json(prefs_path, clean.to_dict(), indent=2)
    return clean
