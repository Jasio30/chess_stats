"""Typed domain models for Chess.com data and API health telemetry."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Iterator, Optional


@dataclass(slots=True)
class GameRecord:
    """Normalized record for a single finished Chess.com game."""

    url: str
    account: str
    end_time: int
    time_class: str
    rules: str
    rated: bool
    color: str
    result_code: str
    outcome: str  # "win" | "draw" | "loss"
    player_rating: int
    opponent: str
    opponent_rating: int
    accuracy: Optional[float] = None


@dataclass(slots=True)
class PlayerProfile:
    """Public profile metadata from /pub/player/{username}."""

    username: str
    title: Optional[str] = None
    avatar: Optional[str] = None
    name: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(slots=True)
class OfficialRatings:
    """Official current and all-time best ratings keyed by time_class."""

    ratings: dict[str, dict[str, int]] = field(default_factory=dict)

    def get(self, time_class: str, default: Optional[dict[str, int]] = None) -> Optional[dict[str, int]]:
        return self.ratings.get(time_class, default)

    def __getitem__(self, time_class: str) -> dict[str, int]:
        return self.ratings[time_class]

    def __contains__(self, time_class: object) -> bool:
        return time_class in self.ratings

    def __iter__(self) -> Iterator[str]:
        return iter(self.ratings)

    def __len__(self) -> int:
        return len(self.ratings)

    def items(self):
        return self.ratings.items()

    def keys(self):
        return self.ratings.keys()

    def to_dict(self) -> dict[str, dict[str, int]]:
        return dict(self.ratings)


@dataclass(slots=True)
class ApiHealthStatus:
    """Live API compliance, caching, and rate-limit diagnostics."""

    status: str = "idle"  # "idle" | "ok" | "rate_limited" | "error"
    rate_limited: bool = False
    backoff_until: Optional[float] = None
    requests_total: int = 0
    requests_200: int = 0
    requests_last_minute: int = 0
    cache_hits_304: int = 0
    cache_hits_local: int = 0
    rate_limit_hits: int = 0
    last_sync_iso: Optional[str] = None
    last_error: Optional[str] = None
    next_poll_at: Optional[float] = None
    poll_interval: int = 15
    min_request_gap: float = 0.35
    has_contact: bool = False

    def to_dict(self) -> dict:
        return asdict(self)
