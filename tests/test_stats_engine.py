"""Tests for pure chess analytics, baseline resolution, filtering & aggregation."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from chess_stats_app.config import AccountConfig, AppConfig, FilterConfig, GoalConfig
from chess_stats_app.models import ApiHealthStatus, OfficialRatings, PlayerProfile
from chess_stats_app.stats_engine import (
    build_mock_snapshot,
    build_session_snapshot,
    classify_result,
    compute_tc_stats,
    filter_snapshot,
    parse_raw_games,
)
from chess_stats_app.tracker import TrackerService


def _raw_game(
    url: str,
    end_time: int,
    white_user: str,
    white_res: str,
    white_rtg: int,
    black_user: str,
    black_res: str,
    black_rtg: int,
    *,
    tc: str = "blitz",
    rules: str = "chess",
    rated: bool = True,
    accuracies: dict[str, float] | None = None,
) -> dict:
    obj = {
        "url": url,
        "end_time": end_time,
        "time_class": tc,
        "rules": rules,
        "rated": rated,
        "white": {"username": white_user, "result": white_res, "rating": white_rtg},
        "black": {"username": black_user, "result": black_res, "rating": black_rtg},
    }
    if accuracies is not None:
        obj["accuracies"] = accuracies
    return obj


class TestStatsEngine(unittest.TestCase):
    def test_result_classification_codes(self) -> None:
        self.assertEqual(classify_result("win"), "win")
        for loss in ("checkmated", "timeout", "resigned", "abandoned", "lose", "kingofthehill", "threecheck", "bughousepartnerlose", "ruledout"):
            self.assertEqual(classify_result(loss), "loss", loss)
        for draw in ("agreed", "stalemate", "repetition", "timevsinsufficient", "insufficient", "50move", "draw"):
            self.assertEqual(classify_result(draw), "draw", draw)
        self.assertIsNone(classify_result("unknown_code"))

    def test_exact_pre_session_baseline_and_first_game_delta(self) -> None:
        start_ts = 2000
        raw = [
            _raw_game("g0", 1500, "Alice", "win", 1800, "Bob", "resigned", 1795, tc="blitz"),
            _raw_game("g1", 2100, "Bob2", "checkmated", 1805, "Alice", "win", 1808, tc="blitz", accuracies={"white": 78.0, "black": 91.5}),
        ]
        games = parse_raw_games("alice", raw)
        stats, sess = compute_tc_stats(games, start_ts=start_ts, time_class="blitz")
        self.assertEqual(len(sess), 1)
        self.assertEqual(stats["wins"], 1)
        self.assertEqual(stats["baseline_rating"], 1800)
        self.assertEqual(stats["rating"], 1808)
        self.assertEqual(stats["rating_change"], 8)  # Game 1 win +8 must NOT be +0!
        self.assertEqual(stats["avg_accuracy"], 91.5)

    def test_zero_game_session_uses_official_rating(self) -> None:
        stats, sess = compute_tc_stats(
            [],
            start_ts=5000,
            time_class="rapid",
            official_rating={"current": 1950, "best": 2010},
        )
        self.assertEqual(len(sess), 0)
        self.assertEqual(stats["rating"], 1950)
        self.assertEqual(stats["rating_change"], 0)
        self.assertEqual(stats["all_time_best"], 2010)

    def test_tc_isolation_and_rated_standard_filters(self) -> None:
        start_ts = int(datetime(2026, 12, 1, 12, 0).timestamp())
        raw = [
            _raw_game("b0", start_ts - 500, "Alice", "win", 1500, "O1", "lose", 1500, tc="bullet"),
            _raw_game("z0", start_ts - 500, "Alice", "win", 1800, "O2", "lose", 1800, tc="blitz"),
            _raw_game("b1", start_ts + 100, "Alice", "win", 1510, "O3", "lose", 1500, tc="bullet"),
            _raw_game("z1", start_ts + 200, "Alice", "win", 1809, "O4", "lose", 1810, tc="blitz"),
            # Unrated & variant games must be excluded when rated_only & standard_only are True
            _raw_game("u1", start_ts + 300, "Alice", "resigned", 1800, "O5", "win", 1800, tc="blitz", rated=False),
            _raw_game("v1", start_ts + 400, "Alice", "threecheck", 1790, "O6", "win", 1800, tc="blitz", rules="threecheck"),
        ]
        games = parse_raw_games("Alice", raw)
        cfg = AppConfig(
            accounts=[AccountConfig("Alice")],
            start_datetime=datetime.fromtimestamp(start_ts).strftime("%Y-%m-%d %H:%M"),
            filters=FilterConfig(time_controls=["bullet", "blitz"], tracking_mode="combined", rated_only=True, standard_only=True),
        )
        snap = build_session_snapshot(
            cfg,
            [{"username": "Alice", "label": "Main", "official_ratings": OfficialRatings(), "games": games}],
            ApiHealthStatus(status="ok"),
            1.0,
        )
        # Combined WDL counts 1 bullet win + 1 blitz win = 2W 0D 0L; headline rating strictly reflects blitz (latest game) +9
        self.assertEqual(snap["primary"]["wins"], 2)
        self.assertEqual(snap["primary"]["losses"], 0)
        self.assertEqual(snap["primary"]["active_tc"], "blitz")
        self.assertEqual(snap["primary"]["rating"], 1809)
        self.assertEqual(snap["primary"]["rating_change"], 9)
        self.assertEqual(snap["time_controls"]["bullet"]["rating"], 1510)
        self.assertEqual(snap["time_controls"]["bullet"]["rating_change"], 10)

        # Slice strictly to bullet
        bullet_only = filter_snapshot(snap, tc="bullet")
        self.assertEqual(bullet_only["primary"]["wins"], 1)
        self.assertEqual(bullet_only["primary"]["rating"], 1510)
        self.assertEqual(bullet_only["primary"]["rating_change"], 10)

    def test_multi_account_streaks_form_and_goal_math(self) -> None:
        start_ts = int(datetime(2026, 12, 1, 12, 0).timestamp())
        g_alice = parse_raw_games(
            "alice",
            [
                _raw_game("a0", start_ts - 500, "alice", "win", 1850, "o", "lose", 1840, tc="blitz"),
                _raw_game("a1", start_ts + 100, "alice", "win", 1860, "o", "lose", 1850, tc="blitz", accuracies={"white": 90.0, "black": 80.0}),
                _raw_game("a2", start_ts + 200, "alice", "agreed", 1861, "o", "agreed", 1870, tc="blitz"),
            ],
        )
        g_smurf = parse_raw_games(
            "smurf",
            [
                _raw_game("s0", start_ts - 500, "smurf", "win", 1600, "o", "lose", 1600, tc="blitz"),
                _raw_game("s1", start_ts + 300, "smurf", "win", 1612, "o", "lose", 1605, tc="blitz", accuracies={"white": 94.0, "black": 85.0}),
                _raw_game("s2", start_ts + 400, "smurf", "win", 1620, "o", "lose", 1615, tc="blitz"),
            ],
        )
        cfg = AppConfig(
            accounts=[AccountConfig("alice", "Main"), AccountConfig("smurf", "Alt")],
            start_datetime=datetime.fromtimestamp(start_ts).strftime("%Y-%m-%d %H:%M"),
            filters=FilterConfig(time_controls=["blitz"], tracking_mode="combined"),
            goal=GoalConfig(enabled=True, title="Road to 1900", time_control="blitz", account="alice", start_rating=1800, target_rating=1900),
        )
        snap = build_session_snapshot(
            cfg,
            [
                {"username": "alice", "label": "Main", "official_ratings": OfficialRatings(), "games": g_alice},
                {"username": "smurf", "label": "Alt", "official_ratings": OfficialRatings(), "games": g_smurf},
            ],
            ApiHealthStatus(status="ok"),
            2.0,
        )
        p = snap["primary"]
        self.assertEqual((p["wins"], p["draws"], p["losses"]), (3, 1, 0))
        self.assertEqual(p["current_streak"], {"type": "win", "count": 2})
        self.assertEqual(p["best_win_streak"], 2)
        self.assertEqual([f["outcome"] for f in p["recent_form"]], ["win", "draw", "win", "win"])
        self.assertEqual(p["avg_accuracy"], 92.0)

        # Goal targeting Alice (1861 out of 1800..1900 = 61%)
        self.assertEqual(snap["goal"]["current_rating"], 1861)
        self.assertEqual(snap["goal"]["remaining"], 39)
        self.assertEqual(snap["goal"]["progress_pct"], 61.0)
        self.assertFalse(snap["goal"]["reached"])

        # Filter snapshot to Alice only
        alice_only = filter_snapshot(snap, account="alice")
        self.assertEqual(alice_only["primary"]["wins"], 1)
        self.assertEqual(alice_only["primary"]["draws"], 1)
        self.assertEqual(alice_only["primary"]["rating"], 1861)
        self.assertEqual(alice_only["primary"]["rating_change"], 11)

    def test_mock_snapshot_generation(self) -> None:
        snap = build_mock_snapshot(AppConfig())
        snap2 = build_mock_snapshot(AppConfig())
        self.assertTrue(snap["mock"])
        self.assertTrue(snap["display"]["show_flash"])
        self.assertGreater(snap["primary"]["total_games"], 0)
        self.assertTrue(snap["goal"]["enabled"])
        self.assertIn("blitz", snap["time_controls"])
        self.assertEqual(snap["primary"]["last_game_id"], snap2["primary"]["last_game_id"])
        self.assertTrue(str(snap["primary"]["last_game_id"]).endswith(":1767268200"))

        acc = snap["accounts"][0]
        self.assertEqual(acc["username"], "player")
        self.assertEqual(acc["display_name"], "Player")
        self.assertEqual(acc["title"], "GM")
        self.assertEqual(snap["primary"]["active_account"], "player")
        self.assertNotIn("hikaru", acc["username"].lower())
        self.assertNotIn("hikaru", acc["display_name"].lower())
        for item in snap["primary"]["recent_form"]:
            self.assertNotIn("hikaru", str(item.get("account", "")).lower())

    def test_zero_game_selected_tcs_does_not_leak_to_unchecked_blitz(self) -> None:
        cfg = AppConfig(
            accounts=[AccountConfig("Alice")],
            filters=FilterConfig(time_controls=["bullet", "rapid"], tracking_mode="combined", single_tc="blitz"),
        )
        snap = build_session_snapshot(
            cfg,
            [
                {
                    "username": "Alice",
                    "label": "Main",
                    "official_ratings": OfficialRatings(
                        ratings={
                            "bullet": {"current": 1520, "best": 1600},
                            "blitz": {"current": 1890, "best": 1950},
                            "rapid": {"current": 1710, "best": 1800},
                        }
                    ),
                    "games": [],
                }
            ],
            ApiHealthStatus(status="ok"),
            1.0,
        )
        self.assertEqual(snap["primary"]["active_tc"], "bullet")
        self.assertEqual(snap["primary"]["rating"], 1520)
        self.assertEqual(set(snap["time_controls"].keys()), {"bullet", "rapid"})
        self.assertNotIn("blitz", snap["time_controls"])

    def test_auto_combined_and_separate_modes_distinct_behavior(self) -> None:
        start_ts = int(datetime(2026, 12, 1, 12, 0).timestamp())
        raw = [
            _raw_game("b0", start_ts - 500, "Alice", "win", 1500, "O1", "lose", 1500, tc="bullet"),
            _raw_game("z0", start_ts - 500, "Alice", "win", 1800, "O2", "lose", 1800, tc="blitz"),
            _raw_game("b1", start_ts + 100, "Alice", "win", 1510, "O3", "lose", 1500, tc="bullet"),
            _raw_game("z1", start_ts + 200, "Alice", "win", 1809, "O4", "lose", 1810, tc="blitz"),
            _raw_game("z2", start_ts + 300, "Alice", "resigned", 1801, "O5", "win", 1815, tc="blitz"),
        ]
        games = parse_raw_games("Alice", raw)
        bundle = [{"username": "Alice", "label": "Main", "official_ratings": OfficialRatings(), "games": games}]
        start_str = datetime.fromtimestamp(start_ts).strftime("%Y-%m-%d %H:%M")

        snap_auto = build_session_snapshot(
            AppConfig(
                accounts=[AccountConfig("Alice")],
                start_datetime=start_str,
                filters=FilterConfig(time_controls=["bullet", "blitz"], tracking_mode="auto"),
            ),
            bundle,
            ApiHealthStatus(status="ok"),
            1.0,
        )
        snap_combined = build_session_snapshot(
            AppConfig(
                accounts=[AccountConfig("Alice")],
                start_datetime=start_str,
                filters=FilterConfig(time_controls=["bullet", "blitz"], tracking_mode="combined"),
            ),
            bundle,
            ApiHealthStatus(status="ok"),
            1.0,
        )
        snap_separate = build_session_snapshot(
            AppConfig(
                accounts=[AccountConfig("Alice")],
                start_datetime=start_str,
                filters=FilterConfig(time_controls=["bullet", "blitz"], tracking_mode="separate"),
            ),
            bundle,
            ApiHealthStatus(status="ok"),
            1.0,
        )

        # Auto focuses primary W-D-L purely on latest active TC (blitz: 1W-0D-1L)
        self.assertEqual((snap_auto["primary"]["wins"], snap_auto["primary"]["losses"]), (1, 1))
        self.assertEqual(snap_auto["primary"]["active_tc"], "blitz")
        self.assertEqual(snap_auto["primary"]["rating"], 1801)

        # Combined merges W-D-L across bullet+blitz (2W-0D-1L) while tracking mode is preserved
        self.assertEqual((snap_combined["primary"]["wins"], snap_combined["primary"]["losses"]), (2, 1))
        self.assertEqual(snap_combined["session"]["tracking_mode"], "combined")

        # Separate exposes separate mode flag + full per-TC breakdown for side-by-side display
        self.assertEqual(snap_separate["session"]["tracking_mode"], "separate")
        self.assertEqual(snap_separate["time_controls"]["bullet"]["wins"], 1)
        self.assertEqual(snap_separate["time_controls"]["blitz"]["wins"], 1)
        self.assertEqual(snap_separate["time_controls"]["blitz"]["losses"], 1)

    def test_goal_progress_blank_and_explicit_start_and_filter_preserve(self) -> None:
        start_ts = int(datetime(2026, 12, 1, 12, 0).timestamp())
        start_str = datetime.fromtimestamp(start_ts).strftime("%Y-%m-%d %H:%M")

        def make_snap(
            current_rtg: int,
            *,
            start_rtg: int | None = None,
            target_rtg: int = 500,
            with_loss_game: bool = False,
            with_equal_game: bool = False,
        ) -> dict:
            raw = []
            if with_loss_game:
                raw = [
                    _raw_game("b0", start_ts - 500, "Alice", "win", current_rtg + 20, "O1", "lose", current_rtg, tc="blitz"),
                    _raw_game("b1", start_ts + 100, "Alice", "resigned", current_rtg, "O2", "win", current_rtg + 10, tc="blitz"),
                ]
            elif with_equal_game:
                raw = [
                    _raw_game("b0", start_ts - 500, "Alice", "win", current_rtg, "O1", "lose", current_rtg - 10, tc="blitz"),
                    _raw_game("b1", start_ts + 100, "Alice", "agreed", current_rtg, "O2", "agreed", current_rtg, tc="blitz"),
                ]
            games = parse_raw_games("Alice", raw)
            cfg = AppConfig(
                accounts=[AccountConfig("Alice", "Main")],
                start_datetime=start_str,
                filters=FilterConfig(time_controls=["blitz"], tracking_mode="single", single_tc="blitz"),
                goal=GoalConfig(
                    enabled=True,
                    title="Road to Goal",
                    time_control="blitz",
                    account="",
                    start_rating=start_rtg,
                    target_rating=target_rtg,
                ),
            )
            return build_session_snapshot(
                cfg,
                [
                    {
                        "username": "Alice",
                        "label": "Main",
                        "official_ratings": OfficialRatings(ratings={"blitz": {"current": current_rtg, "best": max(current_rtg, 400)}}),
                        "games": games,
                    }
                ],
                ApiHealthStatus(status="ok"),
                1.0,
            )

        # 1. Blank Start Elo -> tracks 0 -> target even with 0 session games, equal baseline, or losing session
        s_zero_games = make_snap(252, start_rtg=None, target_rtg=500)
        self.assertEqual(s_zero_games["goal"]["start_rating"], 0)
        self.assertEqual(s_zero_games["goal"]["progress_pct"], 50.4)
        self.assertEqual(s_zero_games["goal"]["remaining"], 248)
        self.assertFalse(s_zero_games["goal"]["reached"])

        s_equal = make_snap(252, start_rtg=None, target_rtg=500, with_equal_game=True)
        self.assertEqual(s_equal["goal"]["progress_pct"], 50.4)

        s_loss = make_snap(252, start_rtg=None, target_rtg=500, with_loss_game=True)
        self.assertEqual(s_loss["goal"]["progress_pct"], 50.4)

        # 2. Target reached with blank Start Elo
        s_reached = make_snap(520, start_rtg=None, target_rtg=500)
        self.assertEqual(s_reached["goal"]["progress_pct"], 100.0)
        self.assertEqual(s_reached["goal"]["remaining"], 0)
        self.assertTrue(s_reached["goal"]["reached"])

        # 3. Explicit Start Elo normal range + drop below explicit Start Elo + misconfigured start >= target
        s_exp = make_snap(1860, start_rtg=1800, target_rtg=1900)
        self.assertEqual(s_exp["goal"]["start_rating"], 1800)
        self.assertEqual(s_exp["goal"]["progress_pct"], 60.0)

        s_below = make_snap(1780, start_rtg=1800, target_rtg=1900)
        self.assertEqual(s_below["goal"]["progress_pct"], 0.0)
        self.assertEqual(s_below["goal"]["remaining"], 120)

        s_misconf = make_snap(252, start_rtg=600, target_rtg=500)
        self.assertEqual(s_misconf["goal"]["progress_pct"], 50.4)

        # 4. filter_snapshot preserves blank start_rating rather than freezing baseline
        filtered = filter_snapshot(s_loss, account="alice")
        self.assertEqual(filtered["goal"]["start_rating"], 0)
        self.assertEqual(filtered["goal"]["progress_pct"], 50.4)

    def test_mock_snapshot_uses_showcase_goal_with_disabled_first_account(self) -> None:
        cfg = AppConfig(
            accounts=[
                AccountConfig("disabled_first", enabled=False),
                AccountConfig("active_streamer", "Stream", enabled=True),
            ],
            goal=GoalConfig(enabled=True, title="Custom Tiny", time_control="blitz", start_rating=3500, target_rating=3600),
        )
        snap = build_mock_snapshot(cfg)
        self.assertTrue(snap["goal"]["enabled"])
        self.assertEqual(snap["goal"]["current_rating"], 1842)
        self.assertEqual(snap["goal"]["target_rating"], 1900)
        self.assertEqual(snap["goal"]["progress_pct"], 71.0)
        self.assertEqual(snap["accounts"][0]["username"], "active_streamer")
        self.assertEqual(snap["accounts"][0]["title"], "GM")

    def test_poll_once_skips_session_baseline_when_session_games_exist(self) -> None:
        now_utc = datetime.now(timezone.utc)
        now_ts = int(now_utc.timestamp())

        class _StubClient:
            def set_contact(self, _c: str) -> None:
                pass

            def set_min_request_gap(self, _g: float) -> None:
                pass

            def get_health(self) -> ApiHealthStatus:
                return ApiHealthStatus(status="ok")

            def get_player_profile(self, username: str) -> PlayerProfile:
                return PlayerProfile(username=username)

            def get_player_stats(self, _username: str) -> OfficialRatings:
                return OfficialRatings(
                    ratings={
                        "blitz": {"current": 252, "best": 386},
                        "rapid": {"current": 410, "best": 450},
                    }
                )

            def get_game_archives(self, _username: str, force_revalidate: bool = False):
                return [(now_utc.year, now_utc.month, f"https://api.chess.com/pub/player/alice/games/{now_utc.year}/{now_utc.month:02d}")]

            def get_monthly_games(self, _username: str, _y: int, _m: int, is_immutable: bool = False):
                return [
                    _raw_game("s1", now_ts - 900, "alice", "win", 260, "opp", "lose", 250, tc="blitz"),
                    _raw_game("s2", now_ts - 300, "alice", "resigned", 252, "opp2", "win", 265, tc="blitz"),
                ]

        old_env = os.environ.get("CHESS_STATS_DIR")
        with tempfile.TemporaryDirectory() as tmpdir:
            os.environ["CHESS_STATS_DIR"] = tmpdir
            try:
                cfg = AppConfig(
                    accounts=[AccountConfig("alice", enabled=True)],
                    start_datetime=(datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d %H:%M"),
                )
                tracker = TrackerService(cfg, client=_StubClient())  # type: ignore[arg-type]
                tracker.poll_once()
                saved_cfg = tracker.get_config()
                self.assertNotIn("alice:blitz", saved_cfg.session_baselines)
                self.assertEqual(saved_cfg.session_baselines.get("alice:rapid"), 410)
            finally:
                if old_env is None:
                    os.environ.pop("CHESS_STATS_DIR", None)
                else:
                    os.environ["CHESS_STATS_DIR"] = old_env


if __name__ == "__main__":
    unittest.main()
