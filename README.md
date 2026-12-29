<img src="icon.ico" alt="ChessStatsOBS" width="80" />

# ChessStatsOBS

A local OBS Browser Source overlay server and Web Studio for tracking live [Chess.com](https://www.chess.com) session statistics.

## Theme Previews

Preview 5 of the **100 built-in transparent OBS overlay themes** — browse, preview with live or mock data, and hot-swap all of them in the **Style Gallery** (`/gallery`).

<table>
  <tr>
    <td align="center" width="50%">
      <img src="docs/previews/modern_dark_card.png" alt="Modern Dark Card overlay theme" width="100%" /><br />
      <strong>Modern Dark Card</strong> <em>(Classic)</em>
    </td>
    <td align="center" width="50%">
      <img src="docs/previews/royal_marble_gold.png" alt="Royal Marble &amp; Gold overlay theme" width="100%" /><br />
      <strong>Royal Marble &amp; Gold</strong> <em>(Classic)</em>
    </td>
  </tr>
  <tr>
    <td align="center" width="50%">
      <img src="docs/previews/cyberpunk_neon_edgy.png" alt="Cyberpunk Neon Edgy overlay theme" width="100%" /><br />
      <strong>Cyberpunk Neon Edgy</strong> <em>(Creative &amp; Fun)</em>
    </td>
    <td align="center" width="50%">
      <img src="docs/previews/gameboy_dmg_lcd.png" alt="Game Boy DMG-01 LCD overlay theme" width="100%" /><br />
      <strong>Game Boy DMG-01 LCD</strong> <em>(Retro &amp; Tech)</em>
    </td>
  </tr>
  <tr>
    <td align="center" colspan="2">
      <img src="docs/previews/grandmaster_broadcast.png" alt="Grandmaster Broadcast lower-third overlay theme" width="100%" /><br />
      <strong>Grandmaster Broadcast</strong> <em>(Broadcast Lower-Third)</em>
    </td>
  </tr>
</table>

## Features

- **Unified Web Studio (`http://127.0.0.1:8001`)**: Configure accounts, session start times, Road-to-Elo goals, overlay layout, and API settings alongside a live OBS preview and API telemetry monitor.
- **Multi-Account & Time-Control Tracking**: Track one or more accounts across Bullet, Blitz, Rapid, and Daily in `Auto-Switch`, `Combined`, or `Separate` breakdown modes without mixing ratings across time controls or unrated/variant games.
- **Session Analytics**: Exact pre-session rating baselines (including live rating display before Game 1), rating delta, W-D-L record, win rate, score %, streaks, 10-game form, session peak/low, average accuracy, performance rating (TPR), and goal progress.
- **100 Built-In Styles + Custom Presets**: Preview with live or mock data and hot-swap transparent overlay themes in the **Style Gallery** (`/gallery`), or add custom `.html` templates.
- **Multiple OBS Sources**: Run a single local server and customize individual OBS Browser Sources independently via URL query parameters.

## Quick Start

**Requirements:** Python 3.10+

```bash
pip install -r requirements.txt
python chess_stats.py
```

Open **Web Studio** at `http://127.0.0.1:8001` (or press `Enter` / `O` in the terminal).

### CLI Options

```bash
python chess_stats.py --open        # Auto-open Web Studio in your browser
python chess_stats.py --no-open     # Do not auto-open browser on launch
python chess_stats.py --headless    # Run non-interactively (background service)
python chess_stats.py --port 8001   # Override HTTP port for this session
```

Interactive terminal shortcuts: `Enter`/`O` (Web Studio), `V` (Overlay), `G` (Style Gallery), `R` (Sync now), `Q`/`Ctrl+C` (Quit).

## OBS Studio Setup

1. Launch `python chess_stats.py` and configure your account(s), session start time, and style in **Web Studio** (`http://127.0.0.1:8001`).
2. In **OBS Studio**, add a **Browser Source** pointing to:
   ```text
   http://127.0.0.1:8001/overlay
   ```

### Per-Source URL Overrides

Override settings per Browser Source with query parameters (or generate links using the URL builder in Web Studio):

| Parameter | Values / Example | Description |
| --- | --- | --- |
| `account` | `hikaru_fan` | Filter to a single Chess.com username |
| `tc` | `bullet`, `blitz`, `rapid`, `daily` | Track a single time control |
| `style` | `esports_ticker_bar` | Override the overlay preset slug |
| `mode` | `combined`, `separate`, `auto`, `single` | Override tracking mode |
| `scale` | `1.25` | Override overlay zoom scale |
| `show_*` | `0` or `1` | Toggle sections (`show_header`, `show_streak`, `show_form`, `show_tc`, `show_goal`, `show_accuracy`, `show_winrate`, `show_updated`) |

Example:

```text
http://127.0.0.1:8001/overlay?account=hikaru_fan&tc=blitz&style=grandmaster_broadcast&scale=1.4&show_goal=0
```

## Data Directory & Custom Presets

Runtime data is stored in `Documents/ChessStats` (override with the `CHESS_STATS_DIR` environment variable):

- `user_prefs.json` — Saved application settings
- `api_cache/` — Conditional HTTP and immutable historical archive cache
- `full_stats.json` — Exported live session statistics JSON
- `custom_presets/*.html` — Custom overlay templates (automatically listed under **Custom** in Web Studio and Style Gallery)

## Chess.com API Compliance

Follows the [Chess.com Published-Data API](https://www.chess.com/news/view/published-data-api) guidelines:

- **Identifiable `User-Agent`**: Sends `ChessStatsOBS/4.0.0 (https://github.com/Jasio30/chess_stats; contact: ...)` when a contact email or username is set in **Settings**.
- **Serial, Rate-Spaced Requests**: All requests to `api.chess.com` are serialized under a single lock with minimum inter-request spacing.
- **Conditional & Disk Caching**: Uses `ETag`/`If-None-Match`, `Last-Modified`, and `Cache-Control` (`304 Not Modified`), and caches completed past archive months (>24h past UTC month end) permanently on disk.
- **Archive Discovery & Backoff**: Discovers archives via `/pub/player/{username}/games/archives` with lowercase URL-encoded usernames and honors `HTTP 429` / `Retry-After` with exponential backoff and jitter.

## Testing

```bash
python -m unittest discover -s tests
```

## Disclaimer & License

This project is an independent open-source application and is not affiliated with, endorsed by, or associated with Chess.com. All related trademarks are the property of their respective owners.

Licensed under the MIT License.
