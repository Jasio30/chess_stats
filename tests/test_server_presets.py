"""Integration tests for OverlayServer routes and all 100 overlay HTML presets."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from chess_stats_app.config import AccountConfig, AppConfig
from chess_stats_app.paths import get_presets_dir
from chess_stats_app.presets import CATEGORIES, _BUILTIN_META, PresetRegistry
from chess_stats_app.server import OverlayServer
from chess_stats_app.tracker import TrackerService

OPAQUE_BODY_BG_RE = re.compile(
    r"body\s*\{[^}]*background(?:-color)?\s*:\s*(?:#|rgb|white|black)",
    re.IGNORECASE | re.DOTALL,
)

NEW_PRESET_SLUGS: tuple[str, ...] = (
    "native_platform_chesscom",
    "native_platform_lichess",
    "tournament_scoresheet",
    "vintage_1972_broadcast",
    "split_flap_solari",
    "neo_brutalism_bold",
    "swiss_bauhaus_grid",
    "blueprint_schematic",
    "e_ink_paperwhite",
    "windows_95_classic",
    "frutiger_aero_gloss",
    "led_stadium_matrix",
    "lcars_scifi_console",
    "art_deco_gatsby",
    "dark_academia_leather",
    "jagged_phantom_ui",
    "botanical_sage_zen",
)

NEW_54_PRESET_SLUGS: tuple[str, ...] = (
    # Classic (6)
    "staunton_walnut_check",
    "velvet_chess_club",
    "obsidian_slate_pro",
    "ivory_porcelain_serif",
    "midnight_sapphire_gold",
    "nordic_frost_glass",
    # Broadcast & Esports (7)
    "fide_championship_lower",
    "f1_pitwall_telemetry",
    "boxing_fight_night",
    "tournament_vinyl_mat",
    "soviet_1960_wallboard",
    "stockfish_engine_eval",
    "esports_valorant_hud",
    # Graphic & High-Contrast (6)
    "monochrome_ink_noir",
    "risograph_duotone",
    "hazard_industrial_tape",
    "editorial_magazine_vogue",
    "constructivist_poster",
    "high_contrast_accessible",
    # Retro & Tech (8)
    "gameboy_dmg_lcd",
    "mac_system7_classic",
    "pipboy_amber_crt",
    "nixie_tube_clock",
    "teenage_op1_synth",
    "nothing_dot_matrix",
    "mech_keycap_deck",
    "catppuccin_mocha_ide",
    # Stylized & Atmospheric (8)
    "japanese_sumie_ink",
    "ukiyoe_great_wave",
    "aurora_borealis_night",
    "stained_glass_cathedral",
    "celestial_tarot_gold",
    "volcanic_obsidian_magma",
    "mediterranean_azulejo",
    "matcha_kyoto_tea",
    # Creative & Fun (8)
    "poker_felt_balatro",
    "dnd_character_sheet",
    "stardew_pixel_wood",
    "vhs_tape_1989",
    "neon_diner_marquee",
    "vaporwave_marble_sunset",
    "trading_card_foil",
    "graph_paper_notebook",
    # Minimal & Compact (6)
    "swiss_mono_pill",
    "corner_bracket_hud",
    "outline_wireframe_dark",
    "frost_mini_bar",
    "neon_underline_clean",
    "ink_ribbon_light",
    # Multi-TC & Dashboard (5)
    "sidebar_wooden_club",
    "sidebar_cyber_rail",
    "sidebar_minimal_glass",
    "analytics_pro_dashboard",
    "command_center_banner",
)


class TestServerAndPresets(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.old_env = os.environ.get("CHESS_STATS_DIR")
        os.environ["CHESS_STATS_DIR"] = self.tmp.name

        self.cfg = AppConfig(accounts=[AccountConfig("hikaru_fan", "Main")])
        self.tracker = TrackerService(self.cfg)
        self.registry = PresetRegistry()
        self.server = OverlayServer(self.tracker, registry=self.registry, port=0)
        self.server.start()

    def tearDown(self) -> None:
        self.server.stop()
        self.tracker.stop()
        if self.old_env is None:
            os.environ.pop("CHESS_STATS_DIR", None)
        else:
            os.environ["CHESS_STATS_DIR"] = self.old_env
        self.tmp.cleanup()

    def _get(self, path: str) -> tuple[int, str, dict[str, str]]:
        url = self.server.base_url() + path
        with urlopen(url, timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8"), dict(resp.headers)

    def test_all_100_presets_exist_transparent_widget_parity_and_serve_200(self) -> None:
        presets = self.registry.list_presets()
        self.assertEqual(len(presets), 100)
        self.assertIn("ultra_minimal_text", [p.slug for p in presets])

        preset_files = [f for f in os.listdir(get_presets_dir()) if f.endswith(".html")]
        self.assertEqual(len(preset_files), 100)

        valid_layouts = {"card", "bar", "sidebar", "compact"}
        for p in presets:
            self.assertIn(p.slug, _BUILTIN_META, f"Missing metadata for {p.slug}")
            self.assertNotEqual(p.description, "Built-in OBS overlay theme.", p.slug)
            self.assertIn(p.category, CATEGORIES, f"Invalid category for {p.slug}: {p.category}")
            self.assertIn(p.layout, valid_layouts, f"Invalid layout for {p.slug}: {p.layout}")

        required_sections = (
            "header",
            "streak",
            "form",
            "tc",
            "winrate",
            "accuracy",
            "goal",
            "updated",
            "accounts",
        )

        for p in presets:
            with open(p.path, "r", encoding="utf-8") as handle:
                html = handle.read()
            self.assertIn("/static/overlay_base.css", html, p.slug)
            self.assertIn("/static/overlay_core.js", html, p.slug)
            self.assertIn("cs-goal-track", html, f"{p.slug} missing cs-goal-track")
            self.assertIn("cs-goal-fill", html, f"{p.slug} missing cs-goal-fill")
            self.assertIn('data-cs="goal-fill"', html, f"{p.slug} missing data-cs=goal-fill")
            self.assertNotRegex(html, OPAQUE_BODY_BG_RE, f"{p.slug} has opaque body background")

            found_sections = set(re.findall(r'data-cs-section="([^"]+)"', html))
            for sec in required_sections:
                self.assertIn(sec, found_sections, f"{p.slug} missing section {sec}")

            status, body, _ = self._get(f"/overlay?style={p.slug}")
            self.assertEqual(status, 200)
            self.assertIn("data-cs-root", body, p.slug)

    def test_new_presets_full_stats_compatibility_and_themes(self) -> None:
        presets_by_slug = {p.slug: p for p in self.registry.list_presets()}
        required_hooks = (
            "account-title",
            "account-name",
            "active-tc",
            "wins",
            "draws",
            "losses",
            "rating",
            "rating-change",
            "ratio-win",
            "ratio-draw",
            "ratio-loss",
            "streak",
            "winrate",
            "accuracy",
            "form",
            "tc-breakdown",
            "accounts-breakdown",
            "goal-title",
            "goal-numbers",
            "goal-fill",
            "updated",
        )
        required_sections = (
            "header",
            "streak",
            "form",
            "tc",
            "winrate",
            "accuracy",
            "goal",
            "updated",
            "accounts",
        )

        html_by_slug: dict[str, str] = {}
        for slug in NEW_PRESET_SLUGS:
            self.assertIn(slug, presets_by_slug, f"Missing preset {slug}")
            self.assertIn(slug, _BUILTIN_META, f"Missing metadata for {slug}")
            info = presets_by_slug[slug]
            self.assertNotEqual(info.description, "Built-in OBS overlay theme.", slug)

            with open(info.path, "r", encoding="utf-8") as handle:
                html = handle.read()
            html_by_slug[slug] = html

            self.assertIn("cs-stage", html, slug)
            self.assertIn("data-cs-root", html, slug)
            self.assertIn("data-cs-group", html, slug)

            found_sections = set(re.findall(r'data-cs-section="([^"]+)"', html))
            for sec in required_sections:
                self.assertIn(sec, found_sections, f"{slug} missing section {sec}")

            found_hooks = set(re.findall(r'data-cs="([^"]+)"', html))
            for hook in required_hooks:
                self.assertIn(hook, found_hooks, f"{slug} missing data-cs={hook}")

        chesscom_html = html_by_slug["native_platform_chesscom"]
        for token in ("#312e2b", "#81b64c"):
            self.assertIn(token, chesscom_html)
        self.assertNotIn("theme-lichess", chesscom_html)
        self.assertNotIn("URLSearchParams", chesscom_html)

        lichess_html = html_by_slug["native_platform_lichess"]
        for token in ("#161512", "#d59120"):
            self.assertIn(token, lichess_html)
        self.assertNotIn("theme-chesscom", lichess_html)
        self.assertNotIn("URLSearchParams", lichess_html)

        leather_html = html_by_slug["dark_academia_leather"]
        self.assertNotIn("theme-forest", leather_html)
        self.assertNotIn("URLSearchParams", leather_html)

        solari_html = html_by_slug["split_flap_solari"]
        self.assertIn("onChessStatsUpdate", solari_html)
        self.assertIn("solariFlip", solari_html)

        eink_html = html_by_slug["e_ink_paperwhite"]
        self.assertIn("onChessStatsUpdate", eink_html)
        self.assertIn("einkRefresh", eink_html)
        self.assertNotIn("backdrop-filter", eink_html)
        self.assertNotIn("drop-shadow", eink_html)

        self.assertNotIn("backdrop-filter", html_by_slug["neo_brutalism_bold"])
        self.assertIn("<svg", html_by_slug["botanical_sage_zen"])

        removed_taglines = {
            "art_deco_gatsby": "1925 EDITION",
            "blueprint_schematic": "REV.4 // BLUEPRINT",
            "botanical_sage_zen": "Botanical Study",
            "dark_academia_leather": "Ex Libris",
            "e_ink_paperwhite": "E-INK DISPLAY",
            "frutiger_aero_gloss": "FRUTIGER AERO",
            "jagged_phantom_ui": "PHANTOM // NOIR",
            "led_stadium_matrix": "DOT-MATRIX ARENA",
            "native_platform_chesscom": "CHESS.COM LIVE",
            "native_platform_lichess": "LICHESS MATCH",
            "neo_brutalism_bold": "NO BLUR TELEMETRY",
            "split_flap_solari": "SOLARI // TELEMETRY",
            "swiss_bauhaus_grid": "GRID // SYNC",
            "tournament_scoresheet": "ARBITER VERIFIED",
        }
        for slug, tagline in removed_taglines.items():
            self.assertNotIn(
                tagline,
                html_by_slug[slug],
                f"{slug} still contains removed tagline {tagline!r}",
            )

    def test_server_endpoints_and_preset_hot_swap(self) -> None:
        for path in (
            "/",
            "/overlay",
            "/gallery",
            "/static/dashboard.css",
            "/static/dashboard.js",
            "/static/overlay_base.css",
            "/static/overlay_core.js",
        ):
            st, body, _ = self._get(path)
            self.assertEqual(st, 200, path)
            if path == "/":
                self.assertIn("ChessStatsOBS", body)

        for removed_path in ("/stats.html", "/summary_stats.json", "/version.json"):
            with self.assertRaises(HTTPError) as ctx:
                self._get(removed_path)
            self.assertEqual(ctx.exception.code, 404, removed_path)

        st, mock_raw, _ = self._get("/api/stats?mock=1&tc=blitz")
        self.assertEqual(st, 200)
        mock_data = json.loads(mock_raw)
        self.assertTrue(mock_data["mock"])
        self.assertEqual(mock_data["primary"]["active_tc"], "blitz")

        _, ver1_raw, _ = self._get("/api/version")
        ver1 = json.loads(ver1_raw)["version"]

        # Hot swap via POST /api/preset
        req = Request(
            self.server.base_url() + "/api/preset",
            data=json.dumps({"preset": "grandmaster_broadcast"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            post_res = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(post_res["ok"])
        self.assertEqual(post_res["preset"], "grandmaster_broadcast")
        self.assertGreater(post_res["version"], ver1)

        _, presets_raw, _ = self._get("/api/presets")
        presets_json = json.loads(presets_raw)
        self.assertEqual(presets_json["active_preset"], "grandmaster_broadcast")

        # Hot swap to a newly added preset
        req2 = Request(
            self.server.base_url() + "/api/preset",
            data=json.dumps({"preset": "split_flap_solari"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urlopen(req2, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            post_res2 = json.loads(resp.read().decode("utf-8"))
        self.assertTrue(post_res2["ok"])
        self.assertEqual(post_res2["preset"], "split_flap_solari")

    def test_directory_traversal_rejected(self) -> None:
        for bad_path in ("/static/../../README.md", "/../../chess_stats.py", "/user_prefs.json"):
            with self.assertRaises(HTTPError) as ctx:
                self._get(bad_path)
            self.assertEqual(ctx.exception.code, 404)

    def test_overlay_anti_clipping_assets(self) -> None:
        st_css, css_text, _ = self._get("/static/overlay_base.css")
        self.assertEqual(st_css, 200)
        self.assertRegex(
            css_text,
            r"body\s*\{[^}]*overflow:\s*visible\s*!important",
        )
        self.assertIn(".cs-mode-separate .cs-tc-pill", css_text)
        self.assertIn(".cs-sep-hidden", css_text)
        self.assertIn(".cs-no-flash", css_text)
        padding_match = re.search(r"\.cs-stage\s*\{[^}]*padding:\s*(\d+)px", css_text)
        self.assertIsNotNone(padding_match)
        self.assertGreaterEqual(int(padding_match.group(1)), 20)

        st_js, js_text, _ = self._get("/static/overlay_core.js")
        self.assertEqual(st_js, 200)
        self.assertIn("syncStageBounds", js_text)
        self.assertIn("isFitMode", js_text)
        self.assertIn("[data-cs-group]", js_text)
        self.assertIn("cs-mode-separate", js_text)
        self.assertIn("cs-sep-hidden", js_text)
        self.assertIn("cs-tc-card", js_text)
        self.assertIn("getPrimaryHeadlineBlocks", js_text)
        self.assertIn("show_flash", js_text)
        self.assertIn("cs-no-flash", js_text)

        st_gal, gal_text, _ = self._get("/gallery")
        self.assertEqual(st_gal, 200)
        self.assertIn("/static/dashboard.js", gal_text)

        st_dash_js, dash_js, _ = self._get("/static/dashboard.js")
        self.assertEqual(st_dash_js, 200)
        self.assertIn('params.set("fit", "1")', dash_js)

    def test_preview_iframe_color_scheme_transparency(self) -> None:
        st_dash_css, dash_css, _ = self._get("/static/dashboard.css")
        self.assertEqual(st_dash_css, 200)
        self.assertRegex(dash_css, r":root\s*\{[^}]*color-scheme:\s*dark\s*;")
        self.assertRegex(
            dash_css,
            r"\.studio-preview-stage\s+iframe\s*,\s*\.stage-wrap\s+iframe\s*\{[^}]*background:\s*transparent\s*;[^}]*color-scheme:\s*light\s*;",
        )

        st_base_css, base_css, _ = self._get("/static/overlay_base.css")
        self.assertEqual(st_base_css, 200)
        self.assertRegex(base_css, r":root\s*\{[^}]*color-scheme:\s*light\s*;")
        self.assertRegex(base_css, r"html\s*\{[^}]*background:\s*transparent\s*!important")
        self.assertRegex(base_css, r"body\s*\{[^}]*background:\s*transparent\s*!important")

    def test_new_54_presets_full_compatibility_and_scoped_themes(self) -> None:
        presets_by_slug = {p.slug: p for p in self.registry.list_presets()}
        self.assertEqual(len(NEW_54_PRESET_SLUGS), 54)
        required_hooks = (
            "account-title",
            "account-name",
            "active-tc",
            "wins",
            "draws",
            "losses",
            "rating",
            "rating-change",
            "ratio-win",
            "ratio-draw",
            "ratio-loss",
            "streak",
            "winrate",
            "accuracy",
            "form",
            "tc-breakdown",
            "accounts-breakdown",
            "goal-title",
            "goal-numbers",
            "goal-fill",
            "updated",
        )
        required_sections = (
            "header",
            "streak",
            "form",
            "tc",
            "winrate",
            "accuracy",
            "goal",
            "updated",
            "accounts",
        )
        html_by_slug: dict[str, str] = {}

        for slug in NEW_54_PRESET_SLUGS:
            self.assertIn(slug, presets_by_slug, f"Missing preset {slug}")
            self.assertIn(slug, _BUILTIN_META, f"Missing metadata for {slug}")
            info = presets_by_slug[slug]
            with open(info.path, "r", encoding="utf-8") as handle:
                html = handle.read()
            html_by_slug[slug] = html

            self.assertIn("cs-stage", html, slug)
            self.assertIn("data-cs-root", html, slug)
            self.assertIn("data-cs-group", html, slug)

            found_sections = set(re.findall(r'data-cs-section="([^"]+)"', html))
            for sec in required_sections:
                self.assertIn(sec, found_sections, f"{slug} missing section {sec}")

            found_hooks = set(re.findall(r'data-cs="([^"]+)"', html))
            for hook in required_hooks:
                self.assertIn(hook, found_hooks, f"{slug} missing data-cs={hook}")

            style_match = re.search(r"<style[^>]*>(.*?)</style>", html, re.DOTALL | re.IGNORECASE)
            self.assertIsNotNone(style_match, f"{slug} missing <style>")
            css = style_match.group(1)

            root_match = re.search(r'class="([^"]+)"[^>]*data-cs-root', html)
            self.assertIsNotNone(root_match, f"{slug} missing class before data-cs-root")
            root_cls = root_match.group(1).split()[0]

            for css_var in ("--cs-win", "--cs-draw", "--cs-loss", "--cs-rating"):
                self.assertIn(css_var, css, f"{slug} missing {css_var}")

            for suffix in (
                r"\.cs-tc-pill\b",
                r"\.cs-tc-pill\.is-active\b",
                r"\.cs-tc-live-dot\b",
                r"\.cs-tc-ratio\b",
                r"\.cs-acc-pill\b",
                r"\.cs-dot\b",
                r"\.cs-goal-track\b",
                r"\.cs-goal-fill\b",
            ):
                pattern = rf"\.{re.escape(root_cls)}[^{{}}]*{suffix}"
                self.assertRegex(css, pattern, f"{slug} missing root-scoped rule {pattern}")

            # Ensure sync clock footer has no extra sibling <span> tagline
            updated_div = re.search(
                r'<div[^>]*data-cs-section="updated"[^>]*>(.*?)</div>',
                html,
                re.DOTALL,
            )
            if updated_div:
                inner = updated_div.group(1)
                spans = re.findall(r"<span\b[^>]*>", inner)
                self.assertEqual(
                    len(spans),
                    1,
                    f"{slug} has unexpected extra span(s) in updated footer: {inner!r}",
                )
                self.assertIn('data-cs="updated"', spans[0], slug)

        # Theme-specific feature assertions
        eval_html = html_by_slug["stockfish_engine_eval"]
        self.assertIn("onChessStatsUpdate", eval_html)
        self.assertIn('data-cs="perf-rating"', eval_html)

        apro_html = html_by_slug["analytics_pro_dashboard"]
        for hook in ('data-cs="perf-rating"', 'data-cs="peak-rating"', 'data-cs="best-streak"'):
            self.assertIn(hook, apro_html)

        for svg_slug in (
            "velvet_chess_club",
            "japanese_sumie_ink",
            "ukiyoe_great_wave",
            "stained_glass_cathedral",
            "celestial_tarot_gold",
            "mediterranean_azulejo",
        ):
            self.assertIn("<svg", html_by_slug[svg_slug], f"{svg_slug} missing inline SVG")

        for sb_slug in ("sidebar_wooden_club", "sidebar_cyber_rail", "sidebar_minimal_glass"):
            self.assertEqual(presets_by_slug[sb_slug].layout, "sidebar", sb_slug)
            self.assertRegex(
                html_by_slug[sb_slug],
                r"\.cs-tc-row\s*\{[^}]*flex-direction:\s*column",
                f"{sb_slug} missing vertical .cs-tc-row layout",
            )

        # Hot swap to new presets via POST /api/preset
        for swap_slug in ("stockfish_engine_eval", "gameboy_dmg_lcd"):
            req = Request(
                self.server.base_url() + "/api/preset",
                data=json.dumps({"preset": swap_slug}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
                post_res = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(post_res["ok"])
            self.assertEqual(post_res["preset"], swap_slug)

    def test_all_100_presets_have_themed_tc_breakdown_styles(self) -> None:
        presets = self.registry.list_presets()
        self.assertEqual(len(presets), 100)

        for p in presets:
            with open(p.path, "r", encoding="utf-8") as handle:
                html = handle.read()

            style_match = re.search(r"<style[^>]*>(.*?)</style>", html, re.DOTALL | re.IGNORECASE)
            self.assertIsNotNone(style_match, f"{p.slug} missing <style> block")
            css = style_match.group(1)

            self.assertEqual(
                css.count("{"),
                css.count("}"),
                f"{p.slug} has unbalanced CSS braces",
            )

            root_match = re.search(r'class="([^"]+)"[^>]*data-cs-root', html)
            self.assertIsNotNone(root_match, f"{p.slug} missing class on data-cs-root")
            root_cls = root_match.group(1).split()[0]

            for suffix in (
                r"\.cs-tc-pill\b",
                r"\.cs-tc-pill\.is-active\b",
                r"\.cs-tc-live-dot\b",
                r"\.cs-tc-ratio\b",
            ):
                pattern = rf"\.{re.escape(root_cls)}[^{{}}]*{suffix}"
                self.assertRegex(
                    css,
                    pattern,
                    f"{p.slug} missing root-scoped rule matching {pattern}",
                )

            self.assertNotRegex(
                css,
                r"(?:^|[;}])\s*\.cs-tc-pill\b",
                f"{p.slug} contains unscoped top-level .cs-tc-pill selector",
            )
            self.assertNotRegex(
                css,
                r"(?:^|[;}])\s*\.cs-tc-row\b",
                f"{p.slug} contains unscoped top-level .cs-tc-row selector",
            )
            self.assertNotRegex(
                css,
                r"(?:^|[;}])\s*\.cs-acc-pill\b",
                f"{p.slug} contains unscoped top-level .cs-acc-pill selector",
            )


if __name__ == "__main__":
    unittest.main()
