"""Pure, unit-testable chess session analytics and aggregation engine."""

from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from chess_stats_app.config import (
    VALID_TIME_CONTROLS,
    AppConfig,
    parse_start_datetime,
)
from chess_stats_app.models import ApiHealthStatus, GameRecord, OfficialRatings

WIN_RESULTS: frozenset[str] = frozenset({"win"})
LOSS_RESULTS: frozenset[str] = frozenset(
    {
        "checkmated",
        "timeout",
        "resigned",
        "abandoned",
        "lose",
        "kingofthehill",
        "threecheck",
        "bughousepartnerlose",
        "ruledout",
    }
)
DRAW_RESULTS: frozenset[str] = frozenset(
    {
        "agreed",
        "stalemate",
        "repetition",
        "timevsinsufficient",
        "insufficient",
        "50move",
        "draw",
    }
)
_MOCK_ANCHOR_TS: int = 1767268800
_MOCK_DEFAULT_USERNAME: str = "player"
_MOCK_DEFAULT_LABEL: str = "Player"
_MOCK_DEFAULT_TITLE: str = "GM"


def classify_result(result_code: str) -> Optional[str]:
    """Map a Chess.com player result code to 'win', 'draw', 'loss', or None."""
    code = (result_code or "").strip().lower()
    if code in WIN_RESULTS:
        return "win"
    if code in DRAW_RESULTS:
        return "draw"
    if code in LOSS_RESULTS:
        return "loss"
    return None


def parse_raw_games(account_username: str, raw_games: Iterable[dict[str, Any]]) -> list[GameRecord]:
    """Normalize, deduplicate, and sort raw Chess.com game JSON objects."""
    target = (account_username or "").strip().lower()
    if not target:
        return []

    records: list[GameRecord] = []
    seen_keys: set[tuple[Any, ...]] = set()

    for game in raw_games or ():
        if not isinstance(game, dict):
            continue
        white = game.get("white")
        black = game.get("black")
        if not isinstance(white, dict) or not isinstance(black, dict):
            continue

        white_user = str(white.get("username") or "").strip().lower()
        black_user = str(black.get("username") or "").strip().lower()

        if white_user == target:
            color = "white"
            player_obj = white
            opp_obj = black
        elif black_user == target:
            color = "black"
            player_obj = black
            opp_obj = white
        else:
            continue

        result_code = str(player_obj.get("result") or "").strip().lower()
        outcome = classify_result(result_code)
        if outcome is None:
            continue

        try:
            end_time = int(game.get("end_time") or 0)
        except (TypeError, ValueError):
            continue
        if end_time <= 0:
            continue

        time_class = str(game.get("time_class") or "").strip().lower()
        if time_class not in VALID_TIME_CONTROLS:
            continue

        rules = str(game.get("rules") or "chess").strip().lower()
        rated = bool(game.get("rated", True))
        url = str(game.get("url") or "").strip()

        dedup_key = (url, end_time, color) if url else (end_time, str(opp_obj.get("username") or "").lower(), color, result_code)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        try:
            player_rating = int(player_obj.get("rating") or 0)
        except (TypeError, ValueError):
            player_rating = 0

        try:
            opponent_rating = int(opp_obj.get("rating") or 0)
        except (TypeError, ValueError):
            opponent_rating = 0

        accuracy: Optional[float] = None
        accuracies = game.get("accuracies")
        if isinstance(accuracies, dict) and color in accuracies:
            try:
                val = float(accuracies[color])
                if 0.0 <= val <= 100.0:
                    accuracy = round(val, 2)
            except (TypeError, ValueError):
                accuracy = None

        records.append(
            GameRecord(
                url=url,
                account=target,
                end_time=end_time,
                time_class=time_class,
                rules=rules,
                rated=rated,
                color=color,
                result_code=result_code,
                outcome=outcome,
                player_rating=player_rating,
                opponent=str(opp_obj.get("username") or ""),
                opponent_rating=opponent_rating,
                accuracy=accuracy,
            )
        )

    records.sort(key=lambda g: (g.end_time, g.url))
    return records


def compute_streak(outcomes: list[str]) -> tuple[dict[str, Any], int]:
    """Compute current streak and best consecutive win streak."""
    if not outcomes:
        return {"type": "none", "count": 0}, 0

    current_type = outcomes[-1]
    current_count = 0
    for item in reversed(outcomes):
        if item == current_type:
            current_count += 1
        else:
            break

    best_win = 0
    running = 0
    for item in outcomes:
        if item == "win":
            running += 1
            if running > best_win:
                best_win = running
        else:
            running = 0

    return {"type": current_type, "count": current_count}, best_win


def _color_split(games: list[GameRecord]) -> dict[str, Any]:
    wins = sum(1 for g in games if g.outcome == "win")
    draws = sum(1 for g in games if g.outcome == "draw")
    losses = sum(1 for g in games if g.outcome == "loss")
    total = len(games)
    return {
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "total": total,
        "win_rate": round((wins / total) * 100.0, 1) if total > 0 else 0.0,
    }


def compute_metrics_from_games(
    session_games: list[GameRecord],
    baseline_rating: int,
    current_rating: int,
    all_time_best: int = 0,
    time_class: Optional[str] = None,
) -> dict[str, Any]:
    """Compute full session statistics from an ordered list of session games."""
    wins = sum(1 for g in session_games if g.outcome == "win")
    draws = sum(1 for g in session_games if g.outcome == "draw")
    losses = sum(1 for g in session_games if g.outcome == "loss")
    total = wins + draws + losses

    score = round(wins + 0.5 * draws, 1)
    win_rate = round((wins / total) * 100.0, 1) if total > 0 else 0.0
    score_rate = round((score / total) * 100.0, 1) if total > 0 else 0.0

    rating_change = (current_rating - baseline_rating) if (current_rating > 0 and baseline_rating > 0) else 0

    played_ratings = [g.player_rating for g in session_games if g.player_rating > 0]
    rating_candidates = list(played_ratings)
    if current_rating > 0:
        rating_candidates.append(current_rating)
    session_peak = max(rating_candidates) if rating_candidates else 0
    session_low = min(rating_candidates) if rating_candidates else 0

    current_streak, best_win_streak = compute_streak([g.outcome for g in session_games])

    accs = [g.accuracy for g in session_games if g.accuracy is not None]
    avg_accuracy = round(sum(accs) / len(accs), 1) if accs else None

    opp_ratings = [g.opponent_rating for g in session_games if g.opponent_rating > 0]
    avg_opp_rating = round(sum(opp_ratings) / len(opp_ratings)) if opp_ratings else 0
    perf_rating = 0
    if total > 0 and avg_opp_rating > 0:
        perf_rating = max(100, round(avg_opp_rating + 400.0 * (wins - losses) / total))

    as_white = _color_split([g for g in session_games if g.color == "white"])
    as_black = _color_split([g for g in session_games if g.color == "black"])

    recent_form = [
        {
            "outcome": g.outcome,
            "tc": g.time_class,
            "rating": g.player_rating,
            "account": g.account,
            "end_time": g.end_time,
        }
        for g in session_games[-10:]
    ]

    last_game = session_games[-1] if session_games else None
    last_game_id = f"{last_game.url or last_game.end_time}:{last_game.end_time}" if last_game else None

    return {
        "time_class": time_class,
        "wins": wins,
        "draws": draws,
        "losses": losses,
        "total_games": total,
        "score": score,
        "win_rate": win_rate,
        "score_rate": score_rate,
        "rating": current_rating,
        "baseline_rating": baseline_rating,
        "rating_change": rating_change,
        "session_peak": session_peak,
        "session_low": session_low,
        "all_time_best": max(all_time_best, session_peak) if all_time_best > 0 else session_peak,
        "current_streak": current_streak,
        "best_win_streak": best_win_streak,
        "avg_accuracy": avg_accuracy,
        "accuracy_games": len(accs),
        "avg_opponent_rating": avg_opp_rating,
        "performance_rating": perf_rating,
        "as_white": as_white,
        "as_black": as_black,
        "recent_form": recent_form,
        "last_game_id": last_game_id,
        "last_outcome": last_game.outcome if last_game else None,
        "last_game_end_time": last_game.end_time if last_game else None,
    }


def _filter_games(
    games: Iterable[GameRecord],
    *,
    time_classes: Optional[set[str]] = None,
    rated_only: bool = True,
    standard_only: bool = True,
) -> list[GameRecord]:
    return [
        g
        for g in games
        if (time_classes is None or g.time_class in time_classes)
        and (not rated_only or g.rated)
        and (not standard_only or g.rules == "chess")
    ]


def _extract_official_block(official_ratings: Any, time_class: str) -> dict[str, int]:
    if isinstance(official_ratings, OfficialRatings):
        block = official_ratings.get(time_class) or {}
    elif isinstance(official_ratings, dict):
        block = official_ratings.get(time_class) or {}
    else:
        block = {}
    return {
        "current": int(block.get("current", 0) or 0),
        "best": int(block.get("best", 0) or 0),
    }


def compute_tc_stats(
    games_all: list[GameRecord],
    start_ts: int,
    time_class: str,
    rated_only: bool = True,
    standard_only: bool = True,
    official_rating: Optional[dict[str, int]] = None,
    saved_baseline: Optional[int] = None,
) -> tuple[dict[str, Any], list[GameRecord]]:
    """Compute exact pre-session baseline and session stats for one (account, tc)."""
    tc_games = _filter_games(
        games_all,
        time_classes={time_class},
        rated_only=rated_only,
        standard_only=standard_only,
    )
    tc_games.sort(key=lambda g: (g.end_time, g.url))

    before_games = [g for g in tc_games if g.end_time < start_ts]
    session_games = [g for g in tc_games if g.end_time >= start_ts]

    official_current = int((official_rating or {}).get("current", 0) or 0)
    official_best = int((official_rating or {}).get("best", 0) or 0)

    before_rated = [g.player_rating for g in before_games if g.player_rating > 0]
    session_rated = [g.player_rating for g in session_games if g.player_rating > 0]

    if before_rated:
        baseline_rating = before_rated[-1]
    elif saved_baseline and saved_baseline > 0:
        baseline_rating = int(saved_baseline)
    elif not session_games and official_current > 0:
        baseline_rating = official_current
    elif session_rated:
        baseline_rating = session_rated[0]
    else:
        baseline_rating = 0

    if session_rated:
        current_rating = session_rated[-1]
    elif official_current > 0:
        current_rating = official_current
    else:
        current_rating = baseline_rating

    metrics = compute_metrics_from_games(
        session_games,
        baseline_rating=baseline_rating,
        current_rating=current_rating,
        all_time_best=official_best,
        time_class=time_class,
    )
    return metrics, session_games


def _choose_default_tc(
    selected_tcs: list[str],
    tc_map: dict[str, dict[str, Any]],
    session_games: list[GameRecord],
    preferred_single: str,
    tracking_mode: str,
) -> str:
    if tracking_mode == "single" and preferred_single in tc_map:
        return preferred_single

    allowed = set(selected_tcs)
    for game in reversed(session_games):
        if game.time_class in allowed and game.time_class in tc_map:
            return game.time_class

    for candidate in ("blitz", "bullet", "rapid", "daily"):
        if candidate in allowed and candidate in tc_map and tc_map[candidate].get("rating", 0) > 0:
            return candidate

    for tc in selected_tcs:
        if tc in tc_map and tc_map[tc].get("rating", 0) > 0:
            return tc

    return selected_tcs[0] if selected_tcs else "blitz"


def _compute_goal_progress(
    goal_cfg: Any,
    accounts_data: list[dict[str, Any]],
    aggregated_tcs: dict[str, dict[str, Any]],
    fallback_account: str,
) -> dict[str, Any]:
    goal_tc = goal_cfg.time_control
    goal_acc = (goal_cfg.account or "").strip().lower()

    tc_stats: Optional[dict[str, Any]] = None
    if goal_acc:
        for acc in accounts_data:
            if acc["username"].lower() == goal_acc:
                tc_stats = acc["time_controls"].get(goal_tc)
                break
    elif fallback_account:
        for acc in accounts_data:
            if acc["username"].lower() == fallback_account.lower():
                tc_stats = acc["time_controls"].get(goal_tc)
                break

    if tc_stats is None:
        tc_stats = aggregated_tcs.get(goal_tc)

    current_rating = int((tc_stats or {}).get("rating", 0) or 0)
    explicit_start = (
        int(goal_cfg.start_rating)
        if (goal_cfg.start_rating and int(goal_cfg.start_rating) > 0)
        else 0
    )
    target_rating = int(goal_cfg.target_rating)

    if current_rating <= 0:
        progress_pct = 0.0
        remaining = max(0, target_rating)
        reached = False
    elif current_rating >= target_rating:
        progress_pct = 100.0
        remaining = 0
        reached = True
    elif explicit_start > 0 and target_rating > explicit_start:
        pct = ((current_rating - explicit_start) / (target_rating - explicit_start)) * 100.0
        progress_pct = round(max(0.0, min(100.0, pct)), 1)
        remaining = target_rating - current_rating
        reached = False
    elif target_rating > 0:
        # Blank Start Elo (or explicit_start >= target_rating) tracks 0 -> target_rating
        pct = (current_rating / target_rating) * 100.0
        progress_pct = round(max(0.0, min(100.0, pct)), 1)
        remaining = target_rating - current_rating
        reached = False
    else:
        progress_pct = 0.0
        remaining = 0
        reached = False

    return {
        "enabled": bool(goal_cfg.enabled),
        "title": goal_cfg.title,
        "time_control": goal_tc,
        "account": goal_acc or fallback_account,
        "start_rating": explicit_start,
        "current_rating": current_rating,
        "target_rating": target_rating,
        "remaining": remaining,
        "progress_pct": progress_pct,
        "reached": reached,
    }


def _aggregate_from_accounts(
    accounts_data: list[dict[str, Any]],
    account_session_games: dict[str, list[GameRecord]],
    selected_tcs: list[str],
    tracking_mode: str,
    single_tc: str,
    goal_cfg: Any,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    """Aggregate multi-account TC metrics and build consistent primary & goal blocks."""
    # Compute per-TC aggregated stats across the selected accounts
    aggregated_tcs: dict[str, dict[str, Any]] = {}
    all_tcs_to_build = list(selected_tcs)
    if tracking_mode == "single" and single_tc not in all_tcs_to_build:
        all_tcs_to_build.append(single_tc)
    if goal_cfg.enabled and goal_cfg.time_control not in all_tcs_to_build:
        all_tcs_to_build.append(goal_cfg.time_control)

    for tc in all_tcs_to_build:
        tc_games: list[GameRecord] = []
        latest_acc_for_tc: Optional[dict[str, Any]] = None
        latest_ts = -1
        best_all_time = 0

        for acc in accounts_data:
            acc_tc = acc["time_controls"].get(tc)
            if not acc_tc:
                continue
            best_all_time = max(best_all_time, int(acc_tc.get("all_time_best", 0) or 0))
            u_lower = acc["username"].lower()
            acc_games_tc = [g for g in account_session_games.get(u_lower, []) if g.time_class == tc]
            tc_games.extend(acc_games_tc)
            if acc_games_tc:
                acc_last_ts = acc_games_tc[-1].end_time
                if acc_last_ts > latest_ts:
                    latest_ts = acc_last_ts
                    latest_acc_for_tc = acc_tc
            elif latest_acc_for_tc is None and acc_tc.get("rating", 0) > 0:
                latest_acc_for_tc = acc_tc

        tc_games.sort(key=lambda g: (g.end_time, g.url))
        headline_rating = int((latest_acc_for_tc or {}).get("rating", 0) or 0)
        headline_baseline = int((latest_acc_for_tc or {}).get("baseline_rating", 0) or 0)
        aggregated_tcs[tc] = compute_metrics_from_games(
            tc_games,
            baseline_rating=headline_baseline,
            current_rating=headline_rating,
            all_time_best=best_all_time,
            time_class=tc,
        )

    # Determine primary active (account, time_class) without ever mixing ratings across TCs or accounts
    all_session_games: list[GameRecord] = []
    for u_lower, glist in account_session_games.items():
        all_session_games.extend(glist)
    all_session_games.sort(key=lambda g: (g.end_time, g.url))

    active_tc = _choose_default_tc(selected_tcs, aggregated_tcs, all_session_games, single_tc, tracking_mode)

    active_account = ""
    if tracking_mode in ("single", "auto"):
        primary_games = [g for g in all_session_games if g.time_class == active_tc]
    else:
        primary_games = [g for g in all_session_games if g.time_class in set(selected_tcs)]

    # Pick consistent (account, active_tc) for headline rating & rating_change
    chosen_acc_tc: Optional[dict[str, Any]] = None
    if primary_games:
        # Match account from the latest game played in active_tc (or latest game overall in primary_games)
        tc_games_only = [g for g in primary_games if g.time_class == active_tc]
        ref_game = tc_games_only[-1] if tc_games_only else primary_games[-1]
        active_account = ref_game.account
        for acc in accounts_data:
            if acc["username"].lower() == active_account:
                chosen_acc_tc = acc["time_controls"].get(active_tc)
                break

    if chosen_acc_tc is None:
        for acc in accounts_data:
            cand = acc["time_controls"].get(active_tc)
            if cand and cand.get("rating", 0) > 0:
                chosen_acc_tc = cand
                active_account = acc["username"].lower()
                break

    if chosen_acc_tc is None and accounts_data:
        active_account = accounts_data[0]["username"].lower()
        chosen_acc_tc = accounts_data[0]["time_controls"].get(active_tc)

    headline_rating = int((chosen_acc_tc or {}).get("rating", 0) or 0)
    headline_baseline = int((chosen_acc_tc or {}).get("baseline_rating", 0) or 0)
    headline_best = int((chosen_acc_tc or {}).get("all_time_best", 0) or 0)

    primary = compute_metrics_from_games(
        primary_games,
        baseline_rating=headline_baseline,
        current_rating=headline_rating,
        all_time_best=headline_best,
        time_class=active_tc,
    )
    primary["active_tc"] = active_tc
    primary["active_account"] = active_account
    primary["tracking_mode"] = tracking_mode

    goal_data = _compute_goal_progress(goal_cfg, accounts_data, aggregated_tcs, active_account)
    return aggregated_tcs, primary, goal_data


def build_session_snapshot(
    config: AppConfig,
    account_bundles: list[dict[str, Any]],
    health: ApiHealthStatus,
    version: float,
) -> dict[str, Any]:
    """Build complete thread-safe, JSON-serializable session snapshot."""
    cfg = config.normalized()
    start_dt = parse_start_datetime(cfg.start_datetime)
    start_ts = int(start_dt.timestamp())

    selected_tcs = list(cfg.filters.time_controls)
    tcs_to_compute = list(selected_tcs)
    if cfg.filters.tracking_mode == "single" and cfg.filters.single_tc not in tcs_to_compute:
        tcs_to_compute.append(cfg.filters.single_tc)
    if cfg.goal.enabled and cfg.goal.time_control not in tcs_to_compute:
        tcs_to_compute.append(cfg.goal.time_control)

    accounts_data: list[dict[str, Any]] = []
    account_session_games: dict[str, list[GameRecord]] = {}

    for bundle in account_bundles:
        username = str(bundle.get("username") or "").strip()
        if not username:
            continue
        u_lower = username.lower()
        label = str(bundle.get("label") or "").strip()
        profile = bundle.get("profile")
        official_ratings = bundle.get("official_ratings") or {}
        games_all: list[GameRecord] = list(bundle.get("games") or [])
        error = bundle.get("error")

        tc_map: dict[str, dict[str, Any]] = {}
        acc_selected_games: list[GameRecord] = []

        for tc in tcs_to_compute:
            off_block = _extract_official_block(official_ratings, tc)
            baseline_key = f"{u_lower}:{tc}"
            saved_base = cfg.session_baselines.get(baseline_key)
            tc_stat, tc_session_games = compute_tc_stats(
                games_all,
                start_ts=start_ts,
                time_class=tc,
                rated_only=cfg.filters.rated_only,
                standard_only=cfg.filters.standard_only,
                official_rating=off_block,
                saved_baseline=saved_base,
            )
            tc_map[tc] = tc_stat
            if tc in selected_tcs or (cfg.filters.tracking_mode == "single" and tc == cfg.filters.single_tc):
                acc_selected_games.extend(tc_session_games)

        acc_selected_games.sort(key=lambda g: (g.end_time, g.url))
        account_session_games[u_lower] = acc_selected_games

        acc_active_tc = _choose_default_tc(
            selected_tcs,
            tc_map,
            acc_selected_games,
            cfg.filters.single_tc,
            cfg.filters.tracking_mode,
        )
        acc_tc_ref = tc_map.get(acc_active_tc, {})
        acc_combined_games = (
            [g for g in acc_selected_games if g.time_class == acc_active_tc]
            if cfg.filters.tracking_mode in ("single", "auto")
            else acc_selected_games
        )
        acc_summary = compute_metrics_from_games(
            acc_combined_games,
            baseline_rating=int(acc_tc_ref.get("baseline_rating", 0) or 0),
            current_rating=int(acc_tc_ref.get("rating", 0) or 0),
            all_time_best=int(acc_tc_ref.get("all_time_best", 0) or 0),
            time_class=acc_active_tc,
        )

        profile_title = getattr(profile, "title", None) if profile is not None else None
        profile_avatar = getattr(profile, "avatar", None) if profile is not None else None
        profile_name = getattr(profile, "username", None) if profile is not None else None

        accounts_data.append(
            {
                "username": profile_name or username,
                "display_name": label or profile_name or username,
                "label": label,
                "title": profile_title,
                "avatar": profile_avatar,
                "error": error,
                "active_tc": acc_active_tc,
                "rating": acc_summary["rating"],
                "baseline_rating": acc_summary["baseline_rating"],
                "rating_change": acc_summary["rating_change"],
                "all_time_best": acc_summary["all_time_best"],
                "stats": acc_summary,
                "time_controls": tc_map,
                "_session_games": acc_selected_games,
            }
        )

    aggregated_tcs, primary, goal_data = _aggregate_from_accounts(
        accounts_data,
        account_session_games,
        selected_tcs,
        cfg.filters.tracking_mode,
        cfg.filters.single_tc,
        cfg.goal,
    )

    # Strip internal GameRecord objects before returning JSON-safe snapshot
    # Store lightweight serialized games in "_games_meta" only? Better: reconstruct cleanly in filter_snapshot
    # using a lightweight serializable game list inside "_games" (kept internal or ignored by UI)
    clean_accounts: list[dict[str, Any]] = []
    for acc in accounts_data:
        raw_sess = acc.pop("_session_games", [])
        acc_copy = dict(acc)
        acc_copy["_recent_games"] = [
            {
                "url": g.url,
                "account": g.account,
                "end_time": g.end_time,
                "time_class": g.time_class,
                "rules": g.rules,
                "rated": g.rated,
                "color": g.color,
                "result_code": g.result_code,
                "outcome": g.outcome,
                "player_rating": g.player_rating,
                "opponent": g.opponent,
                "opponent_rating": g.opponent_rating,
                "accuracy": g.accuracy,
            }
            for g in raw_sess
        ]
        clean_accounts.append(acc_copy)

    display_dict = {
        "preset": cfg.display.preset,
        "scale": cfg.display.scale,
        "show_header": cfg.display.show_header,
        "show_streak": cfg.display.show_streak,
        "show_form": cfg.display.show_form,
        "show_tc_breakdown": cfg.display.show_tc_breakdown,
        "show_goal": cfg.display.show_goal,
        "show_accuracy": cfg.display.show_accuracy,
        "show_winrate": cfg.display.show_winrate,
        "show_updated": cfg.display.show_updated,
        "show_flash": cfg.display.show_flash,
    }

    return {
        "version": version,
        "mock": False,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "session": {
            "start_datetime": cfg.start_datetime,
            "start_ts": start_ts,
            "tracking_mode": cfg.filters.tracking_mode,
            "selected_time_controls": selected_tcs,
            "single_tc": cfg.filters.single_tc,
            "rated_only": cfg.filters.rated_only,
            "standard_only": cfg.filters.standard_only,
        },
        "display": display_dict,
        "primary": primary,
        "time_controls": {tc: aggregated_tcs[tc] for tc in selected_tcs if tc in aggregated_tcs},
        "all_time_controls": aggregated_tcs,
        "accounts": clean_accounts,
        "goal": goal_data,
        "health": health.to_dict(),
    }


def filter_snapshot(
    snapshot: dict[str, Any],
    *,
    account: Optional[str] = None,
    tc: Optional[str] = None,
    mode: Optional[str] = None,
) -> dict[str, Any]:
    """Slice a live snapshot by account, time control, and/or tracking mode without extra API calls."""
    snap = copy.deepcopy(snapshot)
    acc_filter = (account or "").strip().lower()
    tc_filter = (tc or "").strip().lower()
    mode_override = (mode or "").strip().lower()

    if tc_filter and tc_filter not in VALID_TIME_CONTROLS:
        tc_filter = ""

    if not acc_filter and not tc_filter and not mode_override:
        return snap

    accounts = snap.get("accounts", [])
    if acc_filter:
        accounts = [a for a in accounts if a.get("username", "").lower() == acc_filter]
        snap["accounts"] = accounts

    session_info = snap.get("session", {})
    selected_tcs = list(session_info.get("selected_time_controls") or ["bullet", "blitz", "rapid"])
    if tc_filter:
        selected_tcs = [tc_filter]
        effective_mode = "single"
        effective_single_tc = tc_filter
    else:
        effective_mode = mode_override if mode_override in ("combined", "separate", "auto", "single") else session_info.get("tracking_mode", "combined")
        effective_single_tc = session_info.get("single_tc", "blitz")

    account_session_games: dict[str, list[GameRecord]] = {}
    for acc in accounts:
        u_lower = str(acc.get("username") or "").lower()
        raw_games = acc.get("_recent_games", [])
        g_objs = [
            GameRecord(
                url=g["url"],
                account=g["account"],
                end_time=g["end_time"],
                time_class=g["time_class"],
                rules=g["rules"],
                rated=g["rated"],
                color=g["color"],
                result_code=g["result_code"],
                outcome=g["outcome"],
                player_rating=g["player_rating"],
                opponent=g["opponent"],
                opponent_rating=g["opponent_rating"],
                accuracy=g.get("accuracy"),
            )
            for g in raw_games
            if (not tc_filter or g.get("time_class") == tc_filter)
        ]
        account_session_games[u_lower] = g_objs

        if tc_filter and tc_filter in (acc.get("time_controls") or {}):
            tc_ref = acc["time_controls"][tc_filter]
            acc["active_tc"] = tc_filter
            acc["rating"] = tc_ref.get("rating", 0)
            acc["baseline_rating"] = tc_ref.get("baseline_rating", 0)
            acc["rating_change"] = tc_ref.get("rating_change", 0)
            acc["all_time_best"] = tc_ref.get("all_time_best", 0)
            acc["stats"] = dict(tc_ref)

    goal_raw = snap.get("goal") or {}

    class _GoalProxy:
        enabled = bool(goal_raw.get("enabled", False))
        title = str(goal_raw.get("title", "Road to 2000"))
        time_control = tc_filter or str(goal_raw.get("time_control", "blitz"))
        account = acc_filter or str(goal_raw.get("account", ""))
        start_rating = goal_raw.get("start_rating")
        target_rating = int(goal_raw.get("target_rating", 2000) or 2000)

    aggregated_tcs, primary, goal_data = _aggregate_from_accounts(
        accounts,
        account_session_games,
        selected_tcs,
        effective_mode,
        effective_single_tc,
        _GoalProxy(),
    )

    session_info["tracking_mode"] = effective_mode
    session_info["selected_time_controls"] = selected_tcs
    session_info["single_tc"] = effective_single_tc

    snap["primary"] = primary
    snap["time_controls"] = {k: v for k, v in aggregated_tcs.items() if k in selected_tcs}
    snap["all_time_controls"] = aggregated_tcs
    snap["goal"] = goal_data
    return snap


def sanitize_snapshot_for_client(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Return a clean copy without internal _recent_games arrays for HTTP/disk output."""
    out = copy.deepcopy(snapshot)
    for acc in out.get("accounts", []):
        acc.pop("_recent_games", None)
    return out


def build_mock_snapshot(config: Optional[AppConfig] = None) -> dict[str, Any]:
    """Generate rich realistic showcase stats for Style Gallery and preview mode."""
    cfg = (config or AppConfig()).normalized()
    anchor_ts = _MOCK_ANCHOR_TS

    mock_games = [
        GameRecord("https://chess.com/g/1", _MOCK_DEFAULT_USERNAME, anchor_ts - 5400, "rapid", "chess", True, "white", "win", "win", 1918, "opp1", 1905, 91.2),
        GameRecord("https://chess.com/g/2", _MOCK_DEFAULT_USERNAME, anchor_ts - 4800, "rapid", "chess", True, "black", "resigned", "loss", 1910, "opp2", 1924, 82.5),
        GameRecord("https://chess.com/g/3", _MOCK_DEFAULT_USERNAME, anchor_ts - 4200, "bullet", "chess", True, "white", "win", "win", 1788, "opp3", 1775, 86.4),
        GameRecord("https://chess.com/g/4", _MOCK_DEFAULT_USERNAME, anchor_ts - 3900, "bullet", "chess", True, "black", "win", "win", 1795, "opp4", 1790, 89.1),
        GameRecord("https://chess.com/g/5", _MOCK_DEFAULT_USERNAME, anchor_ts - 3600, "blitz", "chess", True, "white", "win", "win", 1821, "opp5", 1810, 90.3),
        GameRecord("https://chess.com/g/6", _MOCK_DEFAULT_USERNAME, anchor_ts - 3200, "blitz", "chess", True, "black", "agreed", "draw", 1821, "opp6", 1825, 88.0),
        GameRecord("https://chess.com/g/7", _MOCK_DEFAULT_USERNAME, anchor_ts - 2800, "blitz", "chess", True, "white", "checkmated", "loss", 1813, "opp7", 1802, 79.4),
        GameRecord("https://chess.com/g/8", _MOCK_DEFAULT_USERNAME, anchor_ts - 2400, "blitz", "chess", True, "black", "win", "win", 1822, "opp8", 1835, 92.6),
        GameRecord("https://chess.com/g/9", _MOCK_DEFAULT_USERNAME, anchor_ts - 1800, "blitz", "chess", True, "white", "win", "win", 1830, "opp9", 1828, 89.7),
        GameRecord("https://chess.com/g/10", _MOCK_DEFAULT_USERNAME, anchor_ts - 1200, "blitz", "chess", True, "black", "win", "win", 1836, "opp10", 1819, 91.5),
        GameRecord("https://chess.com/g/11", _MOCK_DEFAULT_USERNAME, anchor_ts - 600, "blitz", "chess", True, "white", "win", "win", 1842, "opp11", 1845, 93.1),
    ]
    before_games = [
        GameRecord("https://chess.com/g/b1", _MOCK_DEFAULT_USERNAME, anchor_ts - 90000, "blitz", "chess", True, "white", "win", "win", 1814, "opp0", 1801, 88.0),
        GameRecord("https://chess.com/g/b2", _MOCK_DEFAULT_USERNAME, anchor_ts - 90000, "bullet", "chess", True, "white", "win", "win", 1781, "opp0", 1770, 85.0),
        GameRecord("https://chess.com/g/b3", _MOCK_DEFAULT_USERNAME, anchor_ts - 90000, "rapid", "chess", True, "white", "win", "win", 1916, "opp0", 1900, 90.0),
    ]

    from chess_stats_app.config import AccountConfig, GoalConfig

    mock_cfg = copy.deepcopy(cfg)
    enabled_accs = [a for a in cfg.accounts if a.enabled]
    base_acc = enabled_accs[0] if enabled_accs else (cfg.accounts[0] if cfg.accounts else None)
    if base_acc is not None:
        mock_acc = copy.deepcopy(base_acc)
        mock_acc.enabled = True
        mock_cfg.accounts = [mock_acc]
    else:
        mock_cfg.accounts = [AccountConfig(username=_MOCK_DEFAULT_USERNAME, label=_MOCK_DEFAULT_LABEL, enabled=True)]
    mock_cfg.start_datetime = datetime.fromtimestamp(anchor_ts - 7200).strftime("%Y-%m-%d %H:%M")
    mock_cfg.goal = GoalConfig(
        enabled=True,
        title="Road to 1900",
        time_control="blitz",
        account="",
        start_rating=1700,
        target_rating=1900,
    )

    acc_user = mock_cfg.accounts[0].username
    all_games = [
        GameRecord(
            url=g.url,
            account=acc_user.lower(),
            end_time=g.end_time,
            time_class=g.time_class,
            rules=g.rules,
            rated=g.rated,
            color=g.color,
            result_code=g.result_code,
            outcome=g.outcome,
            player_rating=g.player_rating,
            opponent=g.opponent,
            opponent_rating=g.opponent_rating,
            accuracy=g.accuracy,
        )
        for g in (before_games + mock_games)
    ]

    bundle = {
        "username": acc_user,
        "label": mock_cfg.accounts[0].label or acc_user,
        "profile": type("MockProfile", (), {"username": acc_user, "title": _MOCK_DEFAULT_TITLE, "avatar": None})(),
        "official_ratings": OfficialRatings(
            ratings={
                "bullet": {"current": 1795, "best": 1860},
                "blitz": {"current": 1842, "best": 1905},
                "rapid": {"current": 1910, "best": 1944},
                "daily": {"current": 1650, "best": 1710},
            }
        ),
        "games": all_games,
        "error": None,
    }
    health = ApiHealthStatus(
        status="ok",
        rate_limited=False,
        requests_total=12,
        cache_hits_304=9,
        cache_hits_local=24,
        last_sync_iso=datetime.now(timezone.utc).isoformat(),
    )
    snap = build_session_snapshot(mock_cfg, [bundle], health, version=1.0)
    snap["mock"] = True
    return snap
