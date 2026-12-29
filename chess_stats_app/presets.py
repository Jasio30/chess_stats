"""Preset registry and metadata catalog for built-in and custom OBS overlay styles."""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from typing import Optional

from chess_stats_app.config import resolve_legacy_preset_slug
from chess_stats_app.paths import get_custom_presets_dir, get_presets_dir

CATEGORIES: tuple[str, ...] = (
    "Classic",
    "Broadcast & Esports",
    "Graphic & High-Contrast",
    "Retro & Tech",
    "Stylized & Atmospheric",
    "Creative & Fun",
    "Minimal & Compact",
    "Multi-TC & Dashboard",
    "Custom",
)


@dataclass(frozen=True, slots=True)
class PresetInfo:
    slug: str
    name: str
    category: str
    description: str
    path: str
    is_custom: bool = False
    layout: str = "card"

    def to_dict(self) -> dict:
        return asdict(self)


_BUILTIN_META: dict[str, tuple[str, str, str, str]] = {
    "default_glass": (
        "Default Glass Dashboard",
        "Classic",
        "Frosted dark glass dashboard with W/D/L cards, ratio bar, streak & Road-to-Elo goal.",
        "card",
    ),
    "modern_dark_card": (
        "Modern Dark Card",
        "Classic",
        "Sleek Material/Linear dark card with crisp dividers, TC badges & goal strip.",
        "card",
    ),
    "premium_glass_overlay": (
        "Premium Glass Overlay",
        "Classic",
        "Wide frosted glass showcase panel with glowing counters, win-rate & TC breakdown.",
        "card",
    ),
    "vibrant_gradient_bold": (
        "Vibrant Gradient Bold",
        "Classic",
        "Indigo-violet gradient-bordered vertical card with glowing cyan and coral metrics.",
        "card",
    ),
    "wooden_classic_board": (
        "Wooden Classic Board",
        "Classic",
        "Tournament mahogany and ivory wood-framed scoreboard with classic serif styling.",
        "card",
    ),
    "royal_marble_gold": (
        "Royal Marble & Gold",
        "Classic",
        "Luxury dark obsidian and brushed gold chess club plaque with refined serif typography.",
        "card",
    ),
    "grandmaster_broadcast": (
        "Grandmaster Broadcast",
        "Broadcast & Esports",
        "Championship TV lower-third graphic with gold trim, title badge, form & Road-to-Elo strip.",
        "bar",
    ),
    "chessboard_clock": (
        "DGT Chessboard Clock",
        "Broadcast & Esports",
        "Styled like a physical tournament digital chess clock with dual LCD windows and turn LED.",
        "card",
    ),
    "streamer_overlay_horizontal": (
        "Streamer Overlay Horizontal",
        "Broadcast & Esports",
        "Sleek magenta-accented horizontal stream bar with inline W/D/L, rating, streak and form.",
        "bar",
    ),
    "native_platform_chesscom": (
        "Native Chess.com",
        "Broadcast & Esports",
        "Dark slate (#312e2b) overlay with #81b64c green accents styled to match Chess.com.",
        "card",
    ),
    "native_platform_lichess": (
        "Native Lichess",
        "Broadcast & Esports",
        "Deep charcoal (#161512) overlay with #d59120 amber accents styled to match Lichess.",
        "card",
    ),
    "tournament_scoresheet": (
        "Tournament Scoresheet",
        "Broadcast & Esports",
        "Ruled off-white FIDE notation pad with Elo/W-L-D columns and ink-blue monospace typography.",
        "card",
    ),
    "vintage_1972_broadcast": (
        "Vintage 1972 Broadcast",
        "Broadcast & Esports",
        "1970s championship TV chyron with cream/amber condensed numerals and subtle CRT scanlines.",
        "bar",
    ),
    "split_flap_solari": (
        "Split-Flap Solari Board",
        "Broadcast & Esports",
        "Airport departure board with split center-seam mechanical tiles and live CSS flip transitions.",
        "card",
    ),
    "neo_brutalism_bold": (
        "Neo-Brutalism Bold",
        "Graphic & High-Contrast",
        "3px solid black borders, zero blur, hard 4px offset shadows and acid-yellow/coral flat fills.",
        "card",
    ),
    "swiss_bauhaus_grid": (
        "Swiss Bauhaus Grid",
        "Graphic & High-Contrast",
        "Asymmetric modular grid with hairline dividers, bold Helvetica type and primary Bauhaus colors.",
        "card",
    ),
    "blueprint_schematic": (
        "Blueprint Schematic",
        "Graphic & High-Contrast",
        "Deep engineering-blue coordinate grid with corner crosshairs, dashed callouts and monospace readouts.",
        "card",
    ),
    "e_ink_paperwhite": (
        "E-Ink Paperwhite",
        "Graphic & High-Contrast",
        "Matte light-gray e-reader canvas with zero shadows, serif numbers and brief invert refresh flash.",
        "card",
    ),
    "windows_95_classic": (
        "Windows 95 Classic",
        "Retro & Tech",
        "Beveled #c0c0c0 window chrome, navy-to-teal title bar, pixel system font and inset stat wells.",
        "card",
    ),
    "frutiger_aero_gloss": (
        "Frutiger Aero Gloss",
        "Retro & Tech",
        "Late-2000s skeuomorphic aqua & lime gel pills with white specular highlights and translucent glass.",
        "card",
    ),
    "led_stadium_matrix": (
        "LED Stadium Matrix",
        "Retro & Tech",
        "Dark perforated stadium grille housing glowing green, amber and red dot-matrix digits.",
        "card",
    ),
    "lcars_scifi_console": (
        "LCARS Sci-Fi Console",
        "Retro & Tech",
        "Pure black console framed by sweeping peach, amber and lavender L-brackets with condensed caps.",
        "card",
    ),
    "art_deco_gatsby": (
        "Art Deco Gatsby",
        "Stylized & Atmospheric",
        "Deep emerald-obsidian card framed by geometric gold double-lines, notched corners and 1920s sans type.",
        "card",
    ),
    "dark_academia_leather": (
        "Dark Academia Leather",
        "Stylized & Atmospheric",
        "Rich burgundy leather cover with dashed stitched border, antique brass labels and old-style serifs.",
        "card",
    ),
    "jagged_phantom_ui": (
        "Jagged Phantom UI",
        "Stylized & Atmospheric",
        "High-energy skewed black, white and crimson comic-noir polygons for fast bullet or blitz streams.",
        "card",
    ),
    "botanical_sage_zen": (
        "Botanical Sage Zen",
        "Stylized & Atmospheric",
        "Muted sage green and warm cream card with soft rounded corners and delicate inline SVG leaves.",
        "card",
    ),
    "esports_ticker_bar": (
        "Esports Multi-TC Ticker",
        "Multi-TC & Dashboard",
        "Single-row broadcast ticker showing Bullet, Blitz & Rapid ratings side-by-side.",
        "bar",
    ),
    "vertical_sidebar_hud": (
        "Vertical Sidebar HUD",
        "Multi-TC & Dashboard",
        "Tall vertical HUD tower built for the side column beside a 1:1 chessboard.",
        "sidebar",
    ),
    "holographic_prism": (
        "Holographic Prism",
        "Multi-TC & Dashboard",
        "Iridescent prism-bordered obsidian glass dashboard with multi-TC chips and goal meter.",
        "card",
    ),
    "anime_cute_bubble": (
        "Anime Cute Bubble",
        "Creative & Fun",
        "Kawaii pastel bubble card with sparkles, pink borders, bouncy streak & pastel form dots.",
        "card",
    ),
    "cyberpunk_neon_edgy": (
        "Cyberpunk Neon Edgy",
        "Creative & Fun",
        "Neon cyan and magenta HUD panel with clipped corners, scanline sheen & glitch energy.",
        "card",
    ),
    "fantasy_rpg_scroll": (
        "Fantasy RPG Scroll",
        "Creative & Fun",
        "Parchment chronicle scroll with bronze borders, Cinzel serif and Quest Elo progress bar.",
        "card",
    ),
    "lofi_pastel_clouds": (
        "Lofi Pastel Clouds",
        "Creative & Fun",
        "Soft cream pill cloud with pastel dividers, chill study vibe and compact form strip.",
        "bar",
    ),
    "military_hud_tactical": (
        "Military HUD Tactical",
        "Creative & Fun",
        "Tactical green night-vision HUD with corner reticles and zero-padded mission counters.",
        "card",
    ),
    "retro_terminal_simple": (
        "Retro Terminal",
        "Creative & Fun",
        "Phosphor-green CRT terminal window with blinking cursor and monospace diagnostics.",
        "card",
    ),
    "synthwave_80s_grid": (
        "Synthwave 80s Grid",
        "Creative & Fun",
        "Retrowave purple and cyan horizon grid card with glowing neon numbers and sunset goal bar.",
        "card",
    ),
    "pixel_arcade_8bit": (
        "Pixel Arcade 8-Bit",
        "Creative & Fun",
        "Retro 8-bit arcade cabinet HUD with pixel borders and RPG HP-style win-rate & goal bar.",
        "card",
    ),
    "neon_sakura_tokyo": (
        "Neon Sakura Tokyo",
        "Creative & Fun",
        "Tokyo Night indigo glass with sakura pink & electric cyan neon accents.",
        "card",
    ),
    "newspaper_gazette": (
        "Chess Gazette Broadsheet",
        "Creative & Fun",
        "Vintage tournament newspaper box score on warm newsprint with editorial ink rules.",
        "card",
    ),
    "comic_pop_art": (
        "Comic Pop Art",
        "Creative & Fun",
        "Bold pop-art manga card with halftone dot texture, thick ink outlines & streak burst.",
        "card",
    ),
    "cozy_cafe_chalkboard": (
        "Cozy Cafe Chalkboard",
        "Creative & Fun",
        "Walnut-framed coffee-shop slate chalkboard with warm chalk lettering and tally.",
        "card",
    ),
    "minimalist_dark_obs": (
        "Minimalist Dark OBS",
        "Minimal & Compact",
        "Ultra-lightweight transparent drop-shadow text overlay for clean boards.",
        "compact",
    ),
    "minimalist_light_apple": (
        "Minimalist Light Apple",
        "Minimal & Compact",
        "Crisp frosted light macOS/iOS pill with clean typography and delta pill.",
        "bar",
    ),
    "plain_text_minimalist": (
        "Plain Text Minimalist",
        "Minimal & Compact",
        "Zero-clutter transparent single-line ticker with readable high-contrast drop shadow.",
        "compact",
    ),
    "ultra_minimal_text": (
        "Ultra Minimal Plain Text",
        "Minimal & Compact",
        "Featherweight plain text with zero boxes or clutter — clean numbers with optional inline stats.",
        "compact",
    ),
    "transparent_floating_pills": (
        "Transparent Floating Pills",
        "Minimal & Compact",
        "Zero-box floating translucent dark pills with hairline borders over any scene.",
        "bar",
    ),
    "staunton_walnut_check": (
        "Staunton Walnut Check",
        "Classic",
        "Walnut and maple inlay chess club card with checkerboard corner strip and brass trim.",
        "card",
    ),
    "velvet_chess_club": (
        "Velvet Chess Club",
        "Classic",
        "Emerald parlor felt with champagne gold double trim and inline SVG crown emblem.",
        "card",
    ),
    "obsidian_slate_pro": (
        "Obsidian Slate Pro",
        "Classic",
        "Matte carbon card with crisp slate hairlines, top specular sheen and sapphire Elo highlight.",
        "card",
    ),
    "ivory_porcelain_serif": (
        "Ivory Porcelain Serif",
        "Classic",
        "Warm museum alabaster light card with taupe hairlines and Cormorant Garamond serif numerals.",
        "card",
    ),
    "midnight_sapphire_gold": (
        "Midnight Sapphire & Gold",
        "Classic",
        "Royal navy-sapphire panel framed in brushed gold with corner diamond accents.",
        "card",
    ),
    "nordic_frost_glass": (
        "Nordic Frost Glass",
        "Classic",
        "Light Scandinavian frosted glass card with icy sky border and aurora teal accents.",
        "card",
    ),
    "fide_championship_lower": (
        "FIDE Championship Lower-Third",
        "Broadcast & Esports",
        "TV championship navy lower-third with gold stripe, W/D/L blocks, TPR and form strip.",
        "bar",
    ),
    "f1_pitwall_telemetry": (
        "F1 Pit-Wall Telemetry",
        "Broadcast & Esports",
        "Motorsport carbon timing ribbon with racing red stripe and purple-sector peak badge.",
        "bar",
    ),
    "boxing_fight_night": (
        "Fight Night Tale of the Tape",
        "Broadcast & Esports",
        "Arena championship card with crimson-and-gold belt header and heavy round blocks.",
        "card",
    ),
    "tournament_vinyl_mat": (
        "Tournament Vinyl Roll-Up",
        "Broadcast & Esports",
        "Classic forest-green and buff-cream club vinyl board with algebraic coordinate rails.",
        "card",
    ),
    "soviet_1960_wallboard": (
        "Soviet 1960 Wallboard",
        "Broadcast & Esports",
        "Mid-century demonstration wallboard with cream slide plaques and stenciled numerals.",
        "card",
    ),
    "esports_valorant_hud": (
        "Tactical Arena Esports",
        "Broadcast & Esports",
        "Competitive clipped-corner navy HUD bar with razor red accents and kill-feed counters.",
        "bar",
    ),
    "monochrome_ink_noir": (
        "Monochrome Ink Noir",
        "Graphic & High-Contrast",
        "Pure black-and-white editorial noir contrast with inverted Elo block and zero blur.",
        "card",
    ),
    "risograph_duotone": (
        "Risograph Duotone Print",
        "Graphic & High-Contrast",
        "Warm paper stock with cobalt blue and coral offset duotone print layering and dot grain.",
        "card",
    ),
    "hazard_industrial_tape": (
        "Hazard Industrial Caution",
        "Graphic & High-Contrast",
        "Gunmetal steel chassis with black-and-yellow caution stripe and riveted corner bolts.",
        "card",
    ),
    "editorial_magazine_vogue": (
        "Editorial Magazine Serif",
        "Graphic & High-Contrast",
        "High-contrast ivory print sheet with Bodoni Moda numerals and crisp 1px black hairlines.",
        "card",
    ),
    "constructivist_poster": (
        "Retro Poster Constructivist",
        "Graphic & High-Contrast",
        "Avant-garde aged cream poster with stark black bars and vermilion diagonal accent.",
        "card",
    ),
    "high_contrast_accessible": (
        "High-Contrast Colorblind Safe",
        "Graphic & High-Contrast",
        "WCAG AAA high-contrast dark card using the Okabe-Ito colorblind-safe semantic palette.",
        "card",
    ),
    "gameboy_dmg_lcd": (
        "Game Boy DMG-01 LCD",
        "Retro & Tech",
        "Classic 1989 handheld gray bezel framing a four-shade olive-green dot-matrix LCD.",
        "card",
    ),
    "mac_system7_classic": (
        "Classic Mac System 7",
        "Retro & Tech",
        "1991 platinum window with horizontal pinstripe title bar and 1-bit dithered goal meter.",
        "card",
    ),
    "pipboy_amber_crt": (
        "Amber Phosphor CRT",
        "Retro & Tech",
        "Warm glowing amber phosphor CRT monitor with scanlines and bracketed terminal labels.",
        "card",
    ),
    "nixie_tube_clock": (
        "Nixie Tube Display",
        "Retro & Tech",
        "Walnut and brass housing with smoked-glass capsules and glowing orange filament digits.",
        "card",
    ),
    "teenage_op1_synth": (
        "Tactile Synth Console",
        "Retro & Tech",
        "Anodized light-aluminum synth deck with color-coded rotary dots and dark OLED screen.",
        "card",
    ),
    "nothing_dot_matrix": (
        "Nothing Dot-Matrix OS",
        "Retro & Tech",
        "Minimalist obsidian widget with dotted grid texture, red status dot and DotGothic16 type.",
        "card",
    ),
    "mech_keycap_deck": (
        "Mechanical Keycap Deck",
        "Retro & Tech",
        "Sculpted 3D PBT keycap tiles in warm cream and graphite with a teal Elo enter key.",
        "card",
    ),
    "catppuccin_mocha_ide": (
        "Catppuccin Mocha IDE",
        "Retro & Tech",
        "Developer IDE tab styled in the exact Catppuccin Mocha palette with JetBrains Mono.",
        "card",
    ),
    "japanese_sumie_ink": (
        "Sumi-e Ink & Hanko Seal",
        "Stylized & Atmospheric",
        "Textured washi paper with inline SVG ink brushstroke divider and vermilion Hanko seal.",
        "card",
    ),
    "ukiyoe_great_wave": (
        "Ukiyo-e Indigo Wave",
        "Stylized & Atmospheric",
        "Prussian indigo woodblock card with ochre gold trim and stylized wave crest SVG.",
        "card",
    ),
    "aurora_borealis_night": (
        "Aurora Borealis Night",
        "Stylized & Atmospheric",
        "Arctic midnight glass swept with luminous emerald-teal, cyan and violet aurora glows.",
        "card",
    ),
    "stained_glass_cathedral": (
        "Stained Glass Gothic",
        "Stylized & Atmospheric",
        "Leaded black came dividers framing jewel-toned cathedral glass panes and gothic arch SVG.",
        "card",
    ),
    "celestial_tarot_gold": (
        "Celestial Tarot Star-Chart",
        "Stylized & Atmospheric",
        "Astral midnight tarot plaque with gold filigree double-lines and moon/star SVG motifs.",
        "card",
    ),
    "volcanic_obsidian_magma": (
        "Volcanic Magma Forge",
        "Stylized & Atmospheric",
        "Dark basalt chassis with glowing molten magma seams and ember-lit rating readout.",
        "card",
    ),
    "mediterranean_azulejo": (
        "Azulejo Ceramic Tile",
        "Stylized & Atmospheric",
        "Porcelain-white ceramic panel framed in cobalt blue with geometric corner tile SVGs.",
        "card",
    ),
    "matcha_kyoto_tea": (
        "Kyoto Matcha Ceremony",
        "Stylized & Atmospheric",
        "Warm bamboo cream paired with ceremonial matcha green, hojicha brown and serif ink.",
        "card",
    ),
    "egyptian_papyrus": (
        "Egyptian Papyrus",
        "Stylized & Atmospheric",
        "Sun-baked woven papyrus scroll with lapis lazuli, carnelian and burnished gold cartouche accents.",
        "card",
    ),
    "poker_felt_balatro": (
        "Casino Felt Playing Card",
        "Creative & Fun",
        "Emerald poker felt with stitched gold rail, ivory suit-pip tiles and poker-chip streak.",
        "card",
    ),
    "dnd_character_sheet": (
        "Tabletop RPG Character Sheet",
        "Creative & Fun",
        "Weathered vellum sheet with octagonal ability shields, hit-dice streak and XP Elo bar.",
        "card",
    ),
    "stardew_pixel_wood": (
        "Cozy Pixel Farm Wood",
        "Creative & Fun",
        "Chunky golden-oak pixel-art frame with warm parchment interior and meadow accents.",
        "card",
    ),
    "vhs_tape_1989": (
        "VHS Tape 1989",
        "Creative & Fun",
        "Retro camcorder OSD bar with PLAY/SP indicators, scanlines and RGB chromatic glow.",
        "bar",
    ),
    "neon_diner_marquee": (
        "Retro Neon Diner",
        "Creative & Fun",
        "1950s midnight-teal diner marquee with checkered stripe and cherry/turquoise neon.",
        "card",
    ),
    "vaporwave_marble_sunset": (
        "Vaporwave Mallsoft",
        "Creative & Fun",
        "Pastel-sunset grid card with retro window bar, cyan-pink neon and Orbitron numerals.",
        "card",
    ),
    "trading_card_foil": (
        "Collector Trading Card",
        "Creative & Fun",
        "Iridescent holographic foil card border framing dark holo stat boxes and star stamp.",
        "card",
    ),
    "graph_paper_notebook": (
        "Graph Paper Study Pad",
        "Creative & Fun",
        "Off-white 5mm engineering grid pad with margin line, punch holes and highlighter tags.",
        "card",
    ),
    "swiss_mono_pill": (
        "Swiss Mono Pill",
        "Minimal & Compact",
        "Matte obsidian horizontal pill with crisp JetBrains Mono figures and minimal dots.",
        "bar",
    ),
    "corner_bracket_hud": (
        "Corner Reticle Transparent",
        "Minimal & Compact",
        "Boxless transparent overlay framed only by four crisp cyan corner L-brackets.",
        "compact",
    ),
    "outline_wireframe_dark": (
        "Wireframe Hairline Dark",
        "Minimal & Compact",
        "Featherlight dark translucent rectangle with crisp 1px wireframe border and dividers.",
        "compact",
    ),
    "frost_mini_bar": (
        "Frosted Glass Mini Bar",
        "Minimal & Compact",
        "Translucent dark frosted horizontal bar with subtle top sheen and inline goal strip.",
        "bar",
    ),
    "neon_underline_clean": (
        "Neon Underline Minimal",
        "Minimal & Compact",
        "Floating drop-shadowed text perched over a glowing cyan-to-violet gradient underline.",
        "compact",
    ),
    "ink_ribbon_light": (
        "Paper Tape Minimal",
        "Minimal & Compact",
        "Crisp matte off-white ticker tape strip with bold dark ink border for bright streams.",
        "bar",
    ),
    "sidebar_wooden_club": (
        "Wooden Club Sidebar",
        "Multi-TC & Dashboard",
        "Tall mahogany-and-walnut sidebar with peak, TPR and stacked wooden TC cards.",
        "sidebar",
    ),
    "sidebar_cyber_rail": (
        "Cyber Telemetry Sidebar",
        "Multi-TC & Dashboard",
        "Clipped-corner dark neon vertical tower with cyan/magenta accents and stacked TC cards.",
        "sidebar",
    ),
    "sidebar_minimal_glass": (
        "Minimal Frost Sidebar",
        "Multi-TC & Dashboard",
        "Clean frosted glass vertical dock built for the column beside a 1:1 chessboard.",
        "sidebar",
    ),
    "analytics_pro_dashboard": (
        "Grandmaster Analytics Pro",
        "Multi-TC & Dashboard",
        "Data-rich coaching dashboard showcasing Peak, TPR, Best Streak, W/D/L, TC & Goal.",
        "card",
    ),
    "command_center_banner": (
        "Multi-TC Command Banner",
        "Multi-TC & Dashboard",
        "Wide graphite broadcast banner with Peak, TPR, inline multi-TC strip and goal bar.",
        "bar",
    ),
}


def _humanize_slug(slug: str) -> str:
    return slug.replace("_", " ").replace("-", " ").title()


class PresetRegistry:
    """Discovers and resolves built-in and user custom HTML overlay presets."""

    def __init__(
        self,
        presets_dir: Optional[str] = None,
        custom_dir: Optional[str] = None,
    ) -> None:
        self._presets_dir = presets_dir or get_presets_dir()
        self._custom_dir = custom_dir or get_custom_presets_dir()

    def list_presets(self) -> list[PresetInfo]:
        found: dict[str, PresetInfo] = {}

        if os.path.isdir(self._presets_dir):
            for fname in sorted(os.listdir(self._presets_dir)):
                if not fname.lower().endswith(".html"):
                    continue
                slug = fname[:-5].lower()
                full_path = os.path.join(self._presets_dir, fname)
                if not os.path.isfile(full_path):
                    continue
                meta = _BUILTIN_META.get(slug)
                if meta:
                    name, category, desc, layout = meta
                else:
                    name, category, desc, layout = (
                        _humanize_slug(slug),
                        "Classic",
                        "Built-in OBS overlay theme.",
                        "card",
                    )
                found[slug] = PresetInfo(
                    slug=slug,
                    name=name,
                    category=category,
                    description=desc,
                    path=full_path,
                    is_custom=False,
                    layout=layout,
                )

        if os.path.isdir(self._custom_dir):
            for fname in sorted(os.listdir(self._custom_dir)):
                if not fname.lower().endswith(".html"):
                    continue
                slug = fname[:-5].lower()
                full_path = os.path.join(self._custom_dir, fname)
                if not os.path.isfile(full_path):
                    continue
                found[slug] = PresetInfo(
                    slug=slug,
                    name=f"{_humanize_slug(slug)} (Custom)",
                    category="Custom",
                    description="Custom user HTML preset from Documents/ChessStats/custom_presets.",
                    path=full_path,
                    is_custom=True,
                    layout="card",
                )

        category_order = {cat: idx for idx, cat in enumerate(CATEGORIES)}
        items = list(found.values())
        items.sort(
            key=lambda p: (
                0 if p.slug == "default_glass" else 1,
                category_order.get(p.category, 99),
                p.name.lower(),
            )
        )
        return items

    def get_preset(self, slug_or_name: Optional[str]) -> Optional[PresetInfo]:
        items = self.list_presets()
        if not items:
            return None
        by_slug = {p.slug: p for p in items}
        by_name = {p.name.lower(): p for p in items}

        raw = (slug_or_name or "").strip()
        if raw.lower() in by_name:
            return by_name[raw.lower()]

        candidate = resolve_legacy_preset_slug(raw)
        if candidate in by_slug:
            return by_slug[candidate]

        return by_slug.get("default_glass") or items[0]

    def resolve_slug(self, slug_or_name: Optional[str]) -> str:
        preset = self.get_preset(slug_or_name)
        return preset.slug if preset else "default_glass"

    def read_preset_html(self, slug_or_name: Optional[str]) -> str:
        preset = self.get_preset(slug_or_name)
        if preset is None or not os.path.exists(preset.path):
            return "<!DOCTYPE html><html><body><div>No preset available.</div></body></html>"
        with open(preset.path, "r", encoding="utf-8") as handle:
            return handle.read()
