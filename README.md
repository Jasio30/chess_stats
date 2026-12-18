# Chess.com Live Stats OBS Overlay (v4.0)

![App Icon](icon.ico)

A modular Python local OBS overlay server and **unified Web Studio** that tracks live Chess.com session statistics—supporting multiple accounts, separate or combined Bullet / Blitz / Rapid / Daily tracking, accurate pre-session rating deltas, win streaks, move accuracy, Road-to-Elo goals, and **29 customizable transparent overlay styles** with an interactive Style Gallery.

## What's New in v4.0

- **Unified Web Studio (`http://127.0.0.1:8001`)**: Everything lives in one modern browser UI—Accounts & Session setup, Live OBS Preview, Style Gallery, Live Session Monitor, Road-to-Elo Goal Tracker, and API Compliance Settings—launched from a clean terminal window (with the ChessStatsOBS window icon) offering clickable links and keyboard shortcuts (`[Enter / O]` to open Web Studio, `[V]` for Overlay, `[G]` for Style Gallery, `[R]` to sync, `[Q]` to quit).
- **Multi-Account Support**: Track one main account or multiple accounts simultaneously (combined total or separate per-account OBS sources).
- **Time-Control Precision & Distinct Multi-Modes**: Streamlined toggle pills (`Bullet`, `Blitz`, `Rapid`, `Daily`) with 1-click presets (`All Live`, `Only Blitz`, `Only Bullet`, `Only Rapid`) and 3 distinct multi-TC modes (`Auto-Switch` for latest active TC only, `Combined Total` for one merged scoreboard, `Separate Breakdown` replacing the combined counters with side-by-side per-TC rating/W-D-L cards)—ratings and deltas are never mixed across time controls or unrated/variant games.
- **Exact Pre-Session Rating Baseline**: Uses your actual rating *before* the session began (from prior games or `/stats` baseline) so winning Game 1 (`+8`) displays `+8` immediately instead of `+0`.
- **Zero-Game Display**: Displays your official live rating from Chess.com even before you play your first game of the session.
- **Streamer Analytics**: Live Win Rate, Score %, Win/Loss Streaks, Recent 10-Game Form strip, Session Peak/Low, Average Accuracy, Performance Rating (TPR), and **Road-to-Elo Goal** progress bar.
- **29 Built-In Styles + Interactive Gallery**: Browse, search, test with mock or live data, and hot-swap styles in one click inside **Style Gallery** (`http://127.0.0.1:8001/gallery`) (including the featherweight `Ultra Minimal Plain Text` style; every style supports all 9 live widget sections).
- **Session Start Date & Time Picker**: Pick the exact session start date and time from the Web Studio date/time picker or quick shortcuts (`Start Now`, `Today 00:00`, `Last 7 Days`, `This Month`).
- **Live API Pulls & Expandable TOS Compliance Dashboard**: Inspect exact total pulls, 60-second request rate, 304 cache hits, skipped local cache calls, 429 limit status, live auto-check countdown, and an expandable 7-rule Chess.com Published-Data API compliance breakdown inside **Live Monitor**.
- **Multiple OBS Sources via URL Parameters**: Point different OBS Browser Sources at specific accounts, time controls, or styles without running multiple instances.
- **Headless & CLI Options**: Run `python chess_stats.py --open`, `--no-open`, `--headless`, or `--port 8001`.

## Chess.com API Terms of Service Compliance

This project strictly follows the [Chess.com Published-Data API](https://www.chess.com/news/view/published-data-api) guidelines:

1. **Identifiable `User-Agent`**: Configure your contact email or Chess.com username in **Settings** inside Web Studio so every request sends a descriptive `User-Agent` (`ChessStatsOBS/4.0 (https://github.com/Jasio30/chess_stats; contact: ...)`).
2. **Strict Serial Requests**: All outbound requests to `api.chess.com` are serialized under a single lock with minimum inter-request spacing (never concurrent/parallel scraping).
3. **HTTP Conditional Caching (`ETag` / `If-None-Match`, `Last-Modified`, `Cache-Control`)**: Unchanged endpoints return `304 Not Modified` from Chess.com; completed historical archive months (>24h past UTC month end) are cached permanently on disk so they are fetched at most once.
4. **Archive Discovery & Lowercase Normalization**: Uses `/pub/player/{username}/games/archives` with lowercase URL-encoded usernames instead of guessing monthly URLs.
5. **Rate-Limit Backoff**: Honors `HTTP 429` and `Retry-After` headers with exponential backoff + jitter and pauses polling until safe.

## Prerequisites & Installation

- **Python 3.10+** (no Tkinter required)
- Install dependencies:
  ```bash
  pip install -r requirements.txt
  ```
  (`requests>=2.31.0`)

### Run from Source
```bash
python chess_stats.py
```
Click the Web Studio link (`http://127.0.0.1:8001`) in your terminal—or press `Enter` / `O`—to open the Web Studio in your browser.

Useful CLI flags:
```bash
python chess_stats.py --open             # Open Web Studio automatically in browser
python chess_stats.py --no-open          # Keep terminal open without auto-opening browser
python chess_stats.py --headless         # Run non-interactively (e.g. stream PC background service)
python chess_stats.py --port 8001        # Override HTTP port for this session
```

## OBS Studio Setup

1. Launch `python chess_stats.py` and open **Web Studio** (`http://127.0.0.1:8001`) from the terminal link or press `Enter`.
2. Add one or more **Chess.com usernames**, set your **Session Start Date & Time**, **Time Controls** (`All Live` or single/multiple toggles), and multi-TC display mode (`Auto-Switch`, `Combined Total`, or `Separate Breakdown`).
3. Customize scale, visible sections, and **Road-to-Elo Goal** while watching the **Live OBS Preview**, or switch to **Style Gallery** (`http://127.0.0.1:8001/gallery`) to browse all 29 styles live.
4. In **OBS Studio**, add a **Browser Source** pointing to:
   ```text
   http://127.0.0.1:8001/overlay
   ```

### Multiple OBS Browser Sources (URL Parameters)

You can create separate OBS Browser Sources from one running app using query parameters (or use the custom URL builder inside **Studio**):

- `?tc=blitz` / `?tc=bullet` / `?tc=rapid` — Track a single time control in that source.
- `?account=username` — Filter to one specific account.
- `?style=esports_ticker_bar` — Override the visual style for that source independently.
- `?scale=1.25` — Override zoom scale for that source.
- `?mode=auto` — Override tracking mode (`combined`, `separate`, `auto`, `single`).
- `?show_goal=0&show_form=0` — Toggle sections (`show_header`, `show_streak`, `show_form`, `show_tc`, `show_goal`, `show_accuracy`, `show_winrate`, `show_updated`).

Example:
```text
http://127.0.0.1:8001/overlay?account=hikaru_fan&tc=blitz&style=grandmaster_broadcast&scale=1.4
```

## Custom Presets & Data Directory

Application preferences (`user_prefs.json`), API disk cache (`api_cache/`), exported JSON (`full_stats.json`), and custom styles (`custom_presets/*.html`) live in `Documents/ChessStats` (overrideable with the `CHESS_STATS_DIR` environment variable). Any `.html` file placed in `Documents/ChessStats/custom_presets/` automatically appears under the **Custom** category in Web Studio and Style Gallery.

## Disclaimer

This project is an independent open-source application and is **not affiliated with, endorsed by, sponsored by, or otherwise associated with Chess.com**. All related product names, logos, and brands are property of their respective owners.

## License

This project is open-source and available under the [MIT License](LICENSE).
