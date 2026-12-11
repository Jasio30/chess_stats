"""Modern multi-tab Tkinter desktop configurator and live monitor for ChessStatsOBS."""

from __future__ import annotations

import os
import sys
import threading
import time
import tkinter as tk
import webbrowser
from datetime import datetime, timedelta
from tkinter import messagebox, ttk
from typing import Optional
from urllib.parse import urlencode

from chess_stats_app import __version__
from chess_stats_app.config import (
    VALID_TIME_CONTROLS,
    AccountConfig,
    ApiConfig,
    AppConfig,
    DisplayConfig,
    FilterConfig,
    GoalConfig,
    default_start_datetime_str,
    load_config,
    parse_start_datetime,
    save_config,
)
from chess_stats_app.date_picker import CalendarPopup
from chess_stats_app.paths import get_base_dir, get_docs_dir, get_prefs_path
from chess_stats_app.presets import CATEGORIES, PresetInfo, PresetRegistry
from chess_stats_app.server import OverlayServer
from chess_stats_app.tracker import TrackerService

GOAL_AUTO_LABEL = "Auto (Active Account)"

TC_BUTTON_SPECS: tuple[tuple[str, str], ...] = (
    ("bullet", "⚡ Bullet"),
    ("blitz", "🔥 Blitz"),
    ("rapid", "⏱ Rapid"),
    ("daily", "☀ Daily"),
)

MULTI_MODE_SPECS: tuple[tuple[str, str, str], ...] = (
    ("auto", "Auto-Switch", "Tracks whichever selected time control you played most recently."),
    ("combined", "Combined Total", "Combines W-D-L across selected modes, with your active mode's live rating."),
    ("separate", "Separate Breakdown", "Displays Bullet / Blitz / Rapid ratings & records side-by-side."),
)


def _apply_windows_dark_titlebar(root: tk.Tk) -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        val = ctypes.c_int(1)
        for attr in (20, 19):
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)
            )
            if res == 0:
                break
    except Exception:
        pass


def _format_local_sync_time(iso_str: Optional[str]) -> str:
    if not iso_str:
        return "Pending"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.astimezone().strftime("%H:%M:%S")
    except Exception:
        return "Synced"


class ToolTip:
    """Lightweight dark hover tooltip for Tkinter controls."""

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self._tip: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _show(self, _event: tk.Event) -> None:
        if self._tip is not None or not self.text:
            return
        try:
            x = self.widget.winfo_rootx() + 12
            y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        except Exception:
            return
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tip.wm_geometry(f"+{x}+{y}")
        lbl = tk.Label(
            tip,
            text=self.text,
            bg="#1f242c",
            fg="#f0f6fc",
            relief=tk.SOLID,
            borderwidth=1,
            padx=8,
            pady=4,
            font=("Segoe UI", 8),
            wraplength=280,
            justify=tk.LEFT,
        )
        lbl.pack()
        self._tip = tip

    def _hide(self, _event: Optional[tk.Event] = None) -> None:
        if self._tip is not None:
            try:
                self._tip.destroy()
            except Exception:
                pass
            self._tip = None


class StatsApp:
    """Desktop configurator, live stats monitor, and service host."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"ChessStatsOBS v{__version__} — Streamer Overlay")
        self.root.geometry("800x735")
        self.root.minsize(720, 695)

        self.bg = "#0d1117"
        self.panel = "#161b22"
        self.input_bg = "#21262d"
        self.fg = "#f0f6fc"
        self.sub = "#8b949e"
        self.accent = "#00fa9a"
        self.blue = "#58a6ff"
        self.warn = "#f59e0b"
        self.danger = "#f85149"

        self.root.configure(bg=self.bg)
        self._load_icon()
        _apply_windows_dark_titlebar(self.root)

        self.registry = PresetRegistry()
        self.all_presets: list[PresetInfo] = self.registry.list_presets()
        self.config: AppConfig = load_config()

        self._ui_lock = threading.Lock()
        self._pending_preset_slug: Optional[str] = None
        self._after_id: Optional[str] = None
        self._toast_after_id: Optional[str] = None
        self._calendar_popup: Optional[CalendarPopup] = None
        self._stopped = False

        self.tracker = TrackerService(
            self.config,
            on_config_persist=self._persist_from_tracker,
        )

        try:
            self.server = OverlayServer(
                self.tracker,
                registry=self.registry,
                port=self.config.port,
                on_preset_selected=self._on_web_preset_selected,
            )
        except OSError:
            self.server = OverlayServer(
                self.tracker,
                registry=self.registry,
                port=0,
                on_preset_selected=self._on_web_preset_selected,
            )

        self._init_styles()
        self._init_vars()
        self._build_ui()
        self._sync_account_pickers()
        self._refresh_preset_dropdown()
        self._update_obs_url()

        self.tracker.start()
        self.server.start()
        if self.config.auto_open_browser:
            webbrowser.open(self.server.base_url() + "/overlay")

        self._after_id = self.root.after(450, self._poll_ui)

    def _load_icon(self) -> None:
        icon_path = os.path.join(get_base_dir(), "icon.ico")
        if os.path.exists(icon_path):
            try:
                self.root.iconbitmap(icon_path)
            except Exception:
                pass

    def _persist_from_tracker(self, cfg: AppConfig) -> None:
        save_config(cfg)

    def _on_web_preset_selected(self, slug: str) -> None:
        save_config(self.tracker.get_config())
        with self._ui_lock:
            self._pending_preset_slug = slug

    def _init_styles(self) -> None:
        style = ttk.Style()
        try:
            style.theme_use("clam")
        except Exception:
            pass

        style.configure("TNotebook", background=self.bg, borderwidth=0)
        style.configure(
            "TNotebook.Tab",
            background=self.panel,
            foreground=self.sub,
            padding=(14, 7),
            font=("Segoe UI", 10, "bold"),
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", self.input_bg)],
            foreground=[("selected", self.accent)],
        )
        style.configure(
            "TCombobox",
            fieldbackground=self.input_bg,
            background=self.panel,
            foreground=self.fg,
            arrowcolor=self.fg,
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", self.input_bg)],
            selectbackground=[("readonly", self.input_bg)],
            selectforeground=[("readonly", self.fg)],
            foreground=[("readonly", self.fg)],
        )
        style.configure(
            "Treeview",
            background=self.input_bg,
            foreground=self.fg,
            fieldbackground=self.input_bg,
            borderwidth=0,
            rowheight=24,
            font=("Segoe UI", 9),
        )
        style.configure(
            "Treeview.Heading",
            background=self.panel,
            foreground=self.sub,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
        )
        style.map("Treeview", background=[("selected", "#264f78")])

        self.root.option_add("*TCombobox*Listbox.background", self.input_bg)
        self.root.option_add("*TCombobox*Listbox.foreground", self.fg)
        self.root.option_add("*TCombobox*Listbox.selectBackground", self.accent)
        self.root.option_add("*TCombobox*Listbox.selectForeground", "#000000")

    def _init_vars(self) -> None:
        c = self.config
        self.accounts_list: list[AccountConfig] = [
            AccountConfig(a.username, a.label, a.enabled) for a in c.accounts
        ]

        self.var_new_user = tk.StringVar()
        self.var_new_label = tk.StringVar()
        self.var_start_dt = tk.StringVar(value=c.start_datetime)

        if c.filters.tracking_mode == "single":
            initial_tcs = {c.filters.single_tc}
            self._selected_multi_mode = "combined"
        else:
            initial_tcs = set(c.filters.time_controls or ["bullet", "blitz", "rapid"])
            self._selected_multi_mode = (
                c.filters.tracking_mode
                if c.filters.tracking_mode in ("auto", "combined", "separate")
                else "combined"
            )

        self.tc_selected: dict[str, bool] = {tc: (tc in initial_tcs) for tc in VALID_TIME_CONTROLS}
        self.tc_buttons: dict[str, tk.Button] = {}
        self.mode_buttons: dict[str, tk.Button] = {}
        self.var_mode_hint = tk.StringVar()
        self.var_filter_summary = tk.StringVar()

        self.var_rated_only = tk.BooleanVar(value=c.filters.rated_only)
        self.var_standard_only = tk.BooleanVar(value=c.filters.standard_only)

        # Tab 2 vars
        self.var_category = tk.StringVar(value="All")
        resolved_slug = self.registry.resolve_slug(c.display.preset)
        preset_obj = self.registry.get_preset(resolved_slug)
        self.var_preset_name = tk.StringVar(
            value=preset_obj.name if preset_obj else "Default Glass Dashboard"
        )
        self.var_scale = tk.DoubleVar(value=c.display.scale)
        self.var_scale_lbl = tk.StringVar(value=f"{c.display.scale:.2f}x")

        self.var_show_header = tk.BooleanVar(value=c.display.show_header)
        self.var_show_streak = tk.BooleanVar(value=c.display.show_streak)
        self.var_show_form = tk.BooleanVar(value=c.display.show_form)
        self.var_show_tc = tk.BooleanVar(value=c.display.show_tc_breakdown)
        self.var_show_winrate = tk.BooleanVar(value=c.display.show_winrate)
        self.var_show_accuracy = tk.BooleanVar(value=c.display.show_accuracy)
        self.var_show_goal = tk.BooleanVar(value=c.display.show_goal)
        self.var_show_updated = tk.BooleanVar(value=c.display.show_updated)

        self.var_goal_enabled = tk.BooleanVar(value=c.goal.enabled)
        self.var_goal_title = tk.StringVar(value=c.goal.title)
        self.var_goal_tc = tk.StringVar(value=c.goal.time_control)
        self.var_goal_account_choice = tk.StringVar(
            value=c.goal.account.strip() if c.goal.account.strip() else GOAL_AUTO_LABEL
        )
        self.var_goal_start = tk.StringVar(
            value="" if not c.goal.start_rating else str(c.goal.start_rating)
        )
        self.var_goal_target = tk.StringVar(value=str(c.goal.target_rating))

        self.var_custom_url_enabled = tk.BooleanVar(value=False)
        self.var_url_account = tk.StringVar(value="All Enabled")
        self.var_url_tc = tk.StringVar(value="Session Default")
        self.var_url_style = tk.StringVar(value="Use Active")
        self.var_obs_url = tk.StringVar()
        self.var_copy_btn = tk.StringVar(value="Copy OBS URL")

        # Tab 3 vars
        self.var_contact = tk.StringVar(value=c.api.contact)
        self.var_poll_interval = tk.StringVar(value=str(c.api.poll_interval))
        self.var_port = tk.StringVar(value=str(c.port))
        self.var_auto_open = tk.BooleanVar(value=c.auto_open_browser)

        self.var_header_accounts = tk.StringVar(value="No accounts")
        self.var_status_pill = tk.StringVar(value="IDLE")

        # API compliance metrics
        self.var_m_pulls = tk.StringVar(value="0 (0 fresh · 0 unchanged 304)")
        self.var_m_rpm = tk.StringVar(value="0 / min")
        self.var_m_local = tk.StringVar(value="0 calls skipped")
        self.var_m_429 = tk.StringVar(value="0 (Clear)")
        self.var_m_sync = tk.StringVar(value="Pending")
        self.var_m_next = tk.StringVar(value="--")

        self.var_next_check_badge = tk.StringVar(value="Next check: --")
        self.var_action_toast = tk.StringVar(value="")

    def _entry(self, parent: tk.Widget, textvariable: tk.StringVar, width: int = 20) -> tk.Entry:
        return tk.Entry(
            parent,
            textvariable=textvariable,
            width=width,
            bg=self.input_bg,
            fg=self.fg,
            insertbackground=self.fg,
            relief=tk.FLAT,
            font=("Segoe UI", 10),
        )

    def _btn(
        self,
        parent: tk.Widget,
        text: str = "",
        command=None,
        bg: Optional[str] = None,
        fg: str = "#ffffff",
        bold: bool = False,
        textvariable: Optional[tk.StringVar] = None,
    ) -> tk.Button:
        kwargs = dict(
            command=command,
            bg=bg or self.input_bg,
            fg=fg,
            activebackground=self.blue,
            activeforeground="#000000",
            relief=tk.FLAT,
            padx=10,
            pady=5,
            cursor="hand2",
            font=("Segoe UI", 9, "bold" if bold else "normal"),
        )
        if textvariable is not None:
            kwargs["textvariable"] = textvariable
        else:
            kwargs["text"] = text
        return tk.Button(parent, **kwargs)

    def _section_label(self, parent: tk.Widget, text: str) -> tk.Label:
        return tk.Label(
            parent,
            text=text,
            bg=self.panel,
            fg=self.blue,
            font=("Segoe UI", 9, "bold"),
        )

    def _show_toast(self, msg: str, color: Optional[str] = None) -> None:
        self.var_action_toast.set(msg)
        self.lbl_action_toast.config(fg=color or self.accent)
        if self._toast_after_id is not None:
            try:
                self.root.after_cancel(self._toast_after_id)
            except Exception:
                pass
        self._toast_after_id = self.root.after(2600, lambda: self.var_action_toast.set(""))

    def _build_ui(self) -> None:
        # Header bar
        hdr = tk.Frame(self.root, bg=self.bg, padx=16, pady=10)
        hdr.pack(fill=tk.X)

        left = tk.Frame(hdr, bg=self.bg)
        left.pack(side=tk.LEFT)
        tk.Label(
            left,
            text="CHESS.COM LIVE STATS",
            bg=self.bg,
            fg=self.accent,
            font=("Segoe UI", 15, "bold"),
        ).pack(side=tk.LEFT)
        tk.Label(
            left,
            text=f" v{__version__}",
            bg=self.bg,
            fg=self.sub,
            font=("Segoe UI", 10, "bold"),
        ).pack(side=tk.LEFT, padx=(6, 0), pady=(3, 0))

        right = tk.Frame(hdr, bg=self.bg)
        right.pack(side=tk.RIGHT)
        self.lbl_accounts_pill = tk.Label(
            right,
            textvariable=self.var_header_accounts,
            bg=self.panel,
            fg=self.blue,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4,
        )
        self.lbl_accounts_pill.pack(side=tk.LEFT, padx=(0, 8))

        self.lbl_status_pill = tk.Label(
            right,
            textvariable=self.var_status_pill,
            bg=self.input_bg,
            fg=self.sub,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4,
        )
        self.lbl_status_pill.pack(side=tk.LEFT)

        # Notebook tabs
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=14, pady=(0, 8))

        self.tab_session = tk.Frame(self.notebook, bg=self.bg, padx=8, pady=8)
        self.tab_overlay = tk.Frame(self.notebook, bg=self.bg, padx=8, pady=8)
        self.tab_monitor = tk.Frame(self.notebook, bg=self.bg, padx=8, pady=8)

        self.notebook.add(self.tab_session, text="Accounts & Session")
        self.notebook.add(self.tab_overlay, text="Overlay & Styles")
        self.notebook.add(self.tab_monitor, text="Live Monitor & API Compliance")

        self._build_tab_session()
        self._build_tab_overlay()
        self._build_tab_monitor()

        # Bottom persistent action bar
        bar = tk.Frame(self.root, bg=self.panel, padx=14, pady=10)
        bar.pack(fill=tk.X)

        btn_save = self._btn(
            bar, "SAVE SETTINGS", self.on_apply, bg=self.accent, fg="#031a10", bold=True
        )
        btn_save.pack(side=tk.LEFT, padx=(0, 8))
        ToolTip(
            btn_save,
            "Save typed settings (Start Date, Goal Title/Target, Contact, Port, Poll Interval) and push updates to OBS.",
        )

        btn_check = self._btn(
            bar, "CHECK CHESS.COM NOW", self.on_refresh, bg=self.blue, fg="#041529", bold=True
        )
        btn_check.pack(side=tk.LEFT, padx=(0, 8))
        ToolTip(
            btn_check,
            "Immediately query Chess.com for new games without waiting for the auto-poll timer.",
        )

        tk.Label(
            bar,
            textvariable=self.var_next_check_badge,
            bg=self.input_bg,
            fg=self.sub,
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=5,
        ).pack(side=tk.LEFT, padx=(0, 8))

        self._btn(
            bar, "STYLE GALLERY", self.on_open_gallery, bg=self.input_bg, fg=self.fg
        ).pack(side=tk.LEFT, padx=(0, 10))

        self.lbl_action_toast = tk.Label(
            bar,
            textvariable=self.var_action_toast,
            bg=self.panel,
            fg=self.accent,
            font=("Segoe UI", 9, "bold"),
        )
        self.lbl_action_toast.pack(side=tk.LEFT)

        self._btn(
            bar, "EXIT", self.on_stop, bg=self.danger, fg="#ffffff", bold=True
        ).pack(side=tk.RIGHT)

    def _build_tab_session(self) -> None:
        # Single source of truth for Accounts
        acc_box = tk.Frame(self.tab_session, bg=self.panel, padx=12, pady=10)
        acc_box.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        self._section_label(
            acc_box, "TRACKED CHESS.COM ACCOUNTS (SINGLE SOURCE OF TRUTH)"
        ).pack(anchor=tk.W, pady=(0, 6))

        add_row = tk.Frame(acc_box, bg=self.panel)
        add_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(add_row, text="Username:", bg=self.panel, fg=self.sub, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        ent_u = self._entry(add_row, self.var_new_user, width=18)
        ent_u.pack(side=tk.LEFT, padx=(6, 10), ipady=3)
        ent_u.bind("<Return>", lambda _e: self.on_add_account())

        tk.Label(add_row, text="Label (opt):", bg=self.panel, fg=self.sub, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        ent_l = self._entry(add_row, self.var_new_label, width=16)
        ent_l.pack(side=tk.LEFT, padx=(6, 10), ipady=3)
        ent_l.bind("<Return>", lambda _e: self.on_add_account())

        self._btn(
            add_row, "Add Account", self.on_add_account, bg=self.accent, fg="#000", bold=True
        ).pack(side=tk.LEFT)

        cols = ("enabled", "username", "label", "live")
        self.tree_accounts = ttk.Treeview(acc_box, columns=cols, show="headings", height=3)
        self.tree_accounts.heading("enabled", text="On")
        self.tree_accounts.heading("username", text="Username")
        self.tree_accounts.heading("label", text="Display Label")
        self.tree_accounts.heading("live", text="Live Rating / Status")
        self.tree_accounts.column("enabled", width=45, anchor=tk.CENTER)
        self.tree_accounts.column("username", width=155)
        self.tree_accounts.column("label", width=145)
        self.tree_accounts.column("live", width=275)
        self.tree_accounts.pack(fill=tk.BOTH, expand=True)
        self.tree_accounts.bind("<Double-1>", lambda _e: self.on_toggle_account())

        acc_btns = tk.Frame(acc_box, bg=self.panel, pady=6)
        acc_btns.pack(fill=tk.X)
        self._btn(acc_btns, "Toggle Enable", self.on_toggle_account).pack(side=tk.LEFT, padx=(0, 8))
        self._btn(acc_btns, "Remove Selected", self.on_remove_account, bg="#4a1d1d").pack(side=tk.LEFT)
        tk.Label(
            acc_btns,
            text="Tip: Double-click any row to toggle tracking on/off.",
            bg=self.panel,
            fg=self.sub,
            font=("Segoe UI", 8),
        ).pack(side=tk.RIGHT)

        # Session time card with dropdown Calendar
        time_box = tk.Frame(self.tab_session, bg=self.panel, padx=12, pady=10)
        time_box.pack(fill=tk.X, pady=(0, 8))
        self._section_label(
            time_box, "SESSION START DATE & TIME (YYYY-MM-DD HH:MM)"
        ).pack(anchor=tk.W, pady=(0, 6))

        t_row = tk.Frame(time_box, bg=self.panel)
        t_row.pack(fill=tk.X)
        self.ent_start_dt = self._entry(t_row, self.var_start_dt, width=18)
        self.ent_start_dt.pack(side=tk.LEFT, padx=(0, 6), ipady=4)

        self.btn_calendar = self._btn(
            t_row, "📅 Calendar", self.on_open_calendar, bg=self.blue, fg="#041529", bold=True
        )
        self.btn_calendar.pack(side=tk.LEFT, padx=(0, 10))
        ToolTip(self.btn_calendar, "Pick start date and time from a visual calendar.")

        self._btn(t_row, "Start Now", lambda: self._set_quick_start("now")).pack(side=tk.LEFT, padx=(0, 6))
        self._btn(t_row, "Today 00:00", lambda: self._set_quick_start("today")).pack(side=tk.LEFT, padx=(0, 6))
        self._btn(t_row, "Last 7 Days", lambda: self._set_quick_start("7d")).pack(side=tk.LEFT, padx=(0, 6))
        self._btn(t_row, "This Month", lambda: self._set_quick_start("month")).pack(side=tk.LEFT)

        # Overhauled Time Controls & Display Mode card
        flt_box = tk.Frame(self.tab_session, bg=self.panel, padx=12, pady=8)
        flt_box.pack(fill=tk.X)

        flt_hdr = tk.Frame(flt_box, bg=self.panel)
        flt_hdr.pack(fill=tk.X, pady=(0, 6))
        self._section_label(flt_hdr, "TIME CONTROLS & DISPLAY MODE").pack(side=tk.LEFT)

        preset_wrap = tk.Frame(flt_hdr, bg=self.panel)
        preset_wrap.pack(side=tk.RIGHT)
        for p_lbl, p_tcs in (
            ("All Live", ("bullet", "blitz", "rapid")),
            ("Only Blitz", ("blitz",)),
            ("Only Bullet", ("bullet",)),
            ("Only Rapid", ("rapid",)),
        ):
            self._btn(
                preset_wrap,
                p_lbl,
                lambda val=p_tcs: self._apply_tc_preset(val),
                bg=self.bg,
                fg=self.sub,
            ).pack(side=tk.LEFT, padx=(4, 0))

        # Row 1: Toggle buttons
        tc_row = tk.Frame(flt_box, bg=self.panel)
        tc_row.pack(fill=tk.X, pady=(0, 6))
        tk.Label(tc_row, text="Track:", bg=self.panel, fg=self.sub, font=("Segoe UI", 9, "bold"), width=9, anchor=tk.W).pack(side=tk.LEFT)

        for tc, label in TC_BUTTON_SPECS:
            btn = tk.Button(
                tc_row,
                text=label,
                command=lambda key=tc: self._on_toggle_tc(key),
                relief=tk.FLAT,
                padx=11,
                pady=4,
                cursor="hand2",
                font=("Segoe UI", 9, "bold"),
            )
            btn.pack(side=tk.LEFT, padx=(0, 6))
            self.tc_buttons[tc] = btn

        # Row 2: Multi-TC Display Mode segmented buttons + live hint
        mode_row = tk.Frame(flt_box, bg=self.panel)
        mode_row.pack(fill=tk.X, pady=(0, 4))
        tk.Label(mode_row, text="Multi-Mode:", bg=self.panel, fg=self.sub, font=("Segoe UI", 9, "bold"), width=9, anchor=tk.W).pack(side=tk.LEFT)

        for mode_key, mode_lbl, mode_desc in MULTI_MODE_SPECS:
            mbtn = tk.Button(
                mode_row,
                text=mode_lbl,
                command=lambda mk=mode_key: self._on_select_multi_mode(mk),
                relief=tk.FLAT,
                padx=11,
                pady=4,
                cursor="hand2",
                font=("Segoe UI", 9, "bold"),
            )
            mbtn.pack(side=tk.LEFT, padx=(0, 6))
            ToolTip(mbtn, mode_desc)
            self.mode_buttons[mode_key] = mbtn

        self.lbl_mode_hint = tk.Label(
            flt_box,
            textvariable=self.var_mode_hint,
            bg=self.panel,
            fg=self.sub,
            font=("Segoe UI", 8),
            anchor=tk.W,
        )
        self.lbl_mode_hint.pack(fill=tk.X, padx=(68, 0), pady=(0, 6))

        # Row 3: Game Filters & Active Summary
        opt_row = tk.Frame(flt_box, bg=self.panel)
        opt_row.pack(fill=tk.X)
        chk_rated = tk.Checkbutton(
            opt_row,
            text="Rated games only",
            variable=self.var_rated_only,
            command=self._on_filter_change,
            bg=self.panel,
            fg=self.fg,
            selectcolor=self.input_bg,
            activebackground=self.panel,
            activeforeground=self.fg,
        )
        chk_rated.pack(side=tk.LEFT, padx=(0, 12))
        ToolTip(chk_rated, "Exclude casual/unrated games from session W-D-L and rating changes.")

        chk_std = tk.Checkbutton(
            opt_row,
            text="Standard chess only",
            variable=self.var_standard_only,
            command=self._on_filter_change,
            bg=self.panel,
            fg=self.fg,
            selectcolor=self.input_bg,
            activebackground=self.panel,
            activeforeground=self.fg,
        )
        chk_std.pack(side=tk.LEFT)
        ToolTip(chk_std, "Exclude variants like Chess960, Crazyhouse, Three-Check, and Bughouse.")

        tk.Label(
            opt_row,
            textvariable=self.var_filter_summary,
            bg=self.input_bg,
            fg=self.accent,
            font=("Segoe UI", 8, "bold"),
            padx=9,
            pady=3,
        ).pack(side=tk.RIGHT)

        self._refresh_tc_mode_ui()

    def _build_tab_overlay(self) -> None:
        # Style selection
        sty_box = tk.Frame(self.tab_overlay, bg=self.panel, padx=12, pady=10)
        sty_box.pack(fill=tk.X, pady=(0, 8))
        self._section_label(sty_box, "OVERLAY PRESET & SCALE (AUTO-UPDATES OBS LIVE)").pack(anchor=tk.W, pady=(0, 6))

        r1 = tk.Frame(sty_box, bg=self.panel)
        r1.pack(fill=tk.X, pady=(0, 6))
        tk.Label(r1, text="Category:", bg=self.panel, fg=self.sub, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        cb_cat = ttk.Combobox(
            r1,
            textvariable=self.var_category,
            values=["All", *CATEGORIES],
            state="readonly",
            width=20,
        )
        cb_cat.pack(side=tk.LEFT, padx=(6, 12))
        cb_cat.bind("<<ComboboxSelected>>", lambda _e: self._refresh_preset_dropdown())

        tk.Label(r1, text="Style:", bg=self.panel, fg=self.sub, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        self.cb_preset = ttk.Combobox(
            r1,
            textvariable=self.var_preset_name,
            state="readonly",
            width=28,
        )
        self.cb_preset.pack(side=tk.LEFT, padx=(6, 10), fill=tk.X, expand=True)
        self.cb_preset.bind("<<ComboboxSelected>>", lambda _e: self._on_preset_combo_changed(auto_apply=True))

        self.lbl_preset_desc = tk.Label(
            sty_box,
            text="",
            bg=self.panel,
            fg=self.sub,
            font=("Segoe UI", 9),
            anchor=tk.W,
            justify=tk.LEFT,
        )
        self.lbl_preset_desc.pack(fill=tk.X, pady=(0, 6))

        r_scale = tk.Frame(sty_box, bg=self.panel)
        r_scale.pack(fill=tk.X)
        tk.Label(r_scale, text="Overlay Scale:", bg=self.panel, fg=self.sub, font=("Segoe UI", 9)).pack(side=tk.LEFT)
        scale_slider = tk.Scale(
            r_scale,
            from_=0.5,
            to=3.0,
            resolution=0.05,
            orient=tk.HORIZONTAL,
            variable=self.var_scale,
            showvalue=False,
            bg=self.panel,
            fg=self.fg,
            troughcolor=self.input_bg,
            highlightthickness=0,
            command=lambda val: self.var_scale_lbl.set(f"{float(val):.2f}x"),
        )
        scale_slider.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=10)
        scale_slider.bind("<ButtonRelease-1>", lambda _e: self._auto_apply_quiet(trigger_sync=False))
        tk.Label(
            r_scale,
            textvariable=self.var_scale_lbl,
            bg=self.panel,
            fg=self.accent,
            font=("Segoe UI", 10, "bold"),
            width=6,
        ).pack(side=tk.LEFT)

        # Visibility toggles
        vis_box = tk.Frame(self.tab_overlay, bg=self.panel, padx=12, pady=10)
        vis_box.pack(fill=tk.X, pady=(0, 8))
        self._section_label(vis_box, "VISIBLE WIDGET SECTIONS").pack(anchor=tk.W)
        tk.Label(
            vis_box,
            text="Supported by all 29 overlay styles (unused rows collapse automatically).",
            bg=self.panel,
            fg=self.sub,
            font=("Segoe UI", 8),
        ).pack(anchor=tk.W, pady=(0, 5))

        vis_grid = tk.Frame(vis_box, bg=self.panel)
        vis_grid.pack(fill=tk.X)
        toggles = [
            ("Header", self.var_show_header),
            ("Streak", self.var_show_streak),
            ("Recent Form", self.var_show_form),
            ("TC Breakdown", self.var_show_tc),
            ("Win Rate", self.var_show_winrate),
            ("Accuracy", self.var_show_accuracy),
            ("Goal Bar", self.var_show_goal),
            ("Sync Clock", self.var_show_updated),
        ]
        for idx, (lbl, var) in enumerate(toggles):
            tk.Checkbutton(
                vis_grid,
                text=lbl,
                variable=var,
                command=lambda: self._auto_apply_quiet(trigger_sync=False),
                bg=self.panel,
                fg=self.fg,
                selectcolor=self.input_bg,
                activebackground=self.panel,
                activeforeground=self.fg,
            ).grid(row=idx // 4, column=idx % 4, sticky=tk.W, padx=(0, 18), pady=2)

        # Road to Elo Goal
        goal_box = tk.Frame(self.tab_overlay, bg=self.panel, padx=12, pady=10)
        goal_box.pack(fill=tk.X, pady=(0, 8))
        self._section_label(goal_box, "ROAD-TO-ELO GOAL TRACKER").pack(anchor=tk.W, pady=(0, 6))

        g1 = tk.Frame(goal_box, bg=self.panel)
        g1.pack(fill=tk.X, pady=(0, 6))
        tk.Checkbutton(
            g1,
            text="Enable Goal",
            variable=self.var_goal_enabled,
            command=self._on_toggle_goal_enabled,
            bg=self.panel,
            fg=self.accent,
            selectcolor=self.input_bg,
            activebackground=self.panel,
            font=("Segoe UI", 9, "bold"),
        ).pack(side=tk.LEFT, padx=(0, 12))
        tk.Label(g1, text="Title:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self.ent_goal_title = self._entry(g1, self.var_goal_title, width=20)
        self.ent_goal_title.pack(side=tk.LEFT, padx=(6, 12), ipady=3)
        self.ent_goal_title.bind("<Return>", self._on_goal_entry_commit)
        self.ent_goal_title.bind("<FocusOut>", self._on_goal_entry_commit)
        tk.Label(g1, text="TC:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        cb_gtc = ttk.Combobox(
            g1,
            textvariable=self.var_goal_tc,
            values=list(VALID_TIME_CONTROLS),
            state="readonly",
            width=8,
        )
        cb_gtc.pack(side=tk.LEFT, padx=6)
        cb_gtc.bind("<<ComboboxSelected>>", lambda _e: self._auto_apply_quiet(trigger_sync=False))

        g2 = tk.Frame(goal_box, bg=self.panel)
        g2.pack(fill=tk.X)
        tk.Label(g2, text="Account:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self.cb_goal_account = ttk.Combobox(
            g2,
            textvariable=self.var_goal_account_choice,
            values=[GOAL_AUTO_LABEL],
            state="readonly",
            width=21,
        )
        self.cb_goal_account.pack(side=tk.LEFT, padx=(6, 12))
        self.cb_goal_account.bind("<<ComboboxSelected>>", lambda _e: self._auto_apply_quiet(trigger_sync=False))

        tk.Label(g2, text="Start Elo (optional):", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self.ent_goal_start = self._entry(g2, self.var_goal_start, width=8)
        self.ent_goal_start.pack(side=tk.LEFT, padx=(6, 12), ipady=3)
        self.ent_goal_start.bind("<Return>", self._on_goal_entry_commit)
        self.ent_goal_start.bind("<FocusOut>", self._on_goal_entry_commit)
        ToolTip(
            self.ent_goal_start,
            "Leave blank to track overall progress from 0 to Target Elo (e.g. 252/500 = 50%). "
            "Or enter a starting rating (e.g. 1800 -> 2000) to track a specific climb range.",
        )

        tk.Label(g2, text="Target Elo:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self.ent_goal_target = self._entry(g2, self.var_goal_target, width=8)
        self.ent_goal_target.pack(side=tk.LEFT, padx=6, ipady=3)
        self.ent_goal_target.bind("<Return>", self._on_goal_entry_commit)
        self.ent_goal_target.bind("<FocusOut>", self._on_goal_entry_commit)
        ToolTip(self.ent_goal_target, "Target rating to reach. Press Enter or click elsewhere to update OBS live.")

        # Simplified OBS Browser Source URL Box
        url_box = tk.Frame(self.tab_overlay, bg=self.panel, padx=12, pady=10)
        url_box.pack(fill=tk.X)
        self._section_label(url_box, "OBS BROWSER SOURCE URL").pack(anchor=tk.W, pady=(0, 3))

        tk.Label(
            url_box,
            text="Automatically reflects all settings above and hot-reloads OBS on every change.",
            bg=self.panel,
            fg=self.sub,
            font=("Segoe UI", 8),
        ).pack(anchor=tk.W, pady=(0, 6))

        u_main = tk.Frame(url_box, bg=self.panel)
        u_main.pack(fill=tk.X, pady=(0, 6))
        url_entry = tk.Entry(
            u_main,
            textvariable=self.var_obs_url,
            state="readonly",
            readonlybackground=self.input_bg,
            fg=self.accent,
            relief=tk.FLAT,
            font=("Consolas", 9),
        )
        url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 8), ipady=4)
        self._btn(
            u_main, textvariable=self.var_copy_btn, command=self.on_copy_url, bg=self.blue, fg="#000", bold=True
        ).pack(side=tk.LEFT, padx=(0, 6))
        self._btn(u_main, "Open in Browser", self.on_open_preview).pack(side=tk.LEFT)

        tk.Checkbutton(
            url_box,
            text="Build a custom URL for an extra OBS source (override Account / Time Control / Style)",
            variable=self.var_custom_url_enabled,
            command=self._toggle_custom_url_builder,
            bg=self.panel,
            fg=self.sub,
            selectcolor=self.input_bg,
            activebackground=self.panel,
            activeforeground=self.fg,
            font=("Segoe UI", 8),
        ).pack(anchor=tk.W)

        self.custom_url_frame = tk.Frame(url_box, bg=self.panel, pady=6)
        tk.Label(self.custom_url_frame, text="Account:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self.cb_url_acc = ttk.Combobox(
            self.custom_url_frame, textvariable=self.var_url_account, state="readonly", width=16
        )
        self.cb_url_acc.pack(side=tk.LEFT, padx=(5, 10))
        self.cb_url_acc.bind("<<ComboboxSelected>>", lambda _e: self._update_obs_url())

        tk.Label(self.custom_url_frame, text="TC:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        cb_utc = ttk.Combobox(
            self.custom_url_frame,
            textvariable=self.var_url_tc,
            values=["Session Default", *VALID_TIME_CONTROLS],
            state="readonly",
            width=14,
        )
        cb_utc.pack(side=tk.LEFT, padx=(5, 10))
        cb_utc.bind("<<ComboboxSelected>>", lambda _e: self._update_obs_url())

        tk.Label(self.custom_url_frame, text="Style:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        cb_usty = ttk.Combobox(
            self.custom_url_frame,
            textvariable=self.var_url_style,
            values=["Use Active", *[p.name for p in self.all_presets]],
            state="readonly",
            width=22,
        )
        cb_usty.pack(side=tk.LEFT, padx=5)
        cb_usty.bind("<<ComboboxSelected>>", lambda _e: self._update_obs_url())

    def _build_tab_monitor(self) -> None:
        # Live monitor readout
        mon_box = tk.Frame(self.tab_monitor, bg=self.panel, padx=12, pady=10)
        mon_box.pack(fill=tk.BOTH, expand=True, pady=(0, 8))
        self._section_label(mon_box, "LIVE TRACKING MONITOR").pack(anchor=tk.W, pady=(0, 6))

        self.txt_monitor = tk.Text(
            mon_box,
            height=8,
            bg=self.input_bg,
            fg=self.fg,
            relief=tk.FLAT,
            font=("Consolas", 9),
            state=tk.DISABLED,
        )
        self.txt_monitor.pack(fill=tk.BOTH, expand=True)

        # API Pulls & TOS Compliance Card
        api_box = tk.Frame(self.tab_monitor, bg=self.panel, padx=12, pady=10)
        api_box.pack(fill=tk.X, pady=(0, 8))
        self._section_label(api_box, "API PULLS & CHESS.COM TOS COMPLIANCE").pack(anchor=tk.W, pady=(0, 6))

        metrics = tk.Frame(api_box, bg=self.input_bg, padx=10, pady=8)
        metrics.pack(fill=tk.X, pady=(0, 6))
        for col in (1, 3):
            metrics.columnconfigure(col, weight=1)

        metric_rows = [
            (0, 0, "Total API Pulls:", self.var_m_pulls, None),
            (0, 2, "Pulls (Last 60s):", self.var_m_rpm, None),
            (1, 0, "Local Cache Saved:", self.var_m_local, None),
            (1, 2, "Rate Limits (429):", self.var_m_429, "m429"),
            (2, 0, "Last Sync:", self.var_m_sync, None),
            (2, 2, "Next Auto-Check:", self.var_m_next, None),
        ]
        self._lbl_m429: Optional[tk.Label] = None
        for r, c_idx, title_txt, var, tag in metric_rows:
            tk.Label(
                metrics,
                text=title_txt,
                bg=self.input_bg,
                fg=self.sub,
                font=("Segoe UI", 9, "bold"),
            ).grid(row=r, column=c_idx, sticky=tk.W, padx=(0, 6), pady=2)
            val_lbl = tk.Label(
                metrics,
                textvariable=var,
                bg=self.input_bg,
                fg=self.fg,
                font=("Consolas", 9, "bold"),
            )
            val_lbl.grid(row=r, column=c_idx + 1, sticky=tk.W, padx=(0, 16), pady=2)
            if tag == "m429":
                self._lbl_m429 = val_lbl

        tk.Label(
            api_box,
            text=(
                "Chess.com PubAPI Limit: Unlimited serial requests (1 at a time, ≥0.35s apart). "
                "Parallel requests trigger HTTP 429 throttling."
            ),
            bg=self.panel,
            fg=self.sub,
            font=("Segoe UI", 8),
        ).pack(anchor=tk.W, pady=(0, 6))

        pills = tk.Frame(api_box, bg=self.panel)
        pills.pack(fill=tk.X, pady=(0, 8))
        for txt in ("✓ Serial Requests", "✓ ETag/304 Cache", "✓ 429 Backoff"):
            tk.Label(
                pills,
                text=txt,
                bg=self.input_bg,
                fg=self.accent,
                font=("Segoe UI", 8, "bold"),
                padx=8,
                pady=3,
            ).pack(side=tk.LEFT, padx=(0, 6))

        self.lbl_contact_pill = tk.Label(
            pills,
            text="⚠ Contact Recommended",
            bg=self.input_bg,
            fg=self.warn,
            font=("Segoe UI", 8, "bold"),
            padx=8,
            pady=3,
        )
        self.lbl_contact_pill.pack(side=tk.LEFT)

        s1 = tk.Frame(api_box, bg=self.panel)
        s1.pack(fill=tk.X, pady=(0, 6))
        tk.Label(s1, text="User-Agent Contact (Email or Chess.com user):", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self._entry(s1, self.var_contact, width=32).pack(side=tk.LEFT, padx=8, ipady=3, fill=tk.X, expand=True)

        s2 = tk.Frame(api_box, bg=self.panel)
        s2.pack(fill=tk.X, pady=(0, 8))
        tk.Label(s2, text="Poll Interval (s, min 10):", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self._entry(s2, self.var_poll_interval, width=6).pack(side=tk.LEFT, padx=(6, 16), ipady=3)
        tk.Label(s2, text="HTTP Port:", bg=self.panel, fg=self.sub).pack(side=tk.LEFT)
        self._entry(s2, self.var_port, width=7).pack(side=tk.LEFT, padx=(6, 16), ipady=3)
        tk.Checkbutton(
            s2,
            text="Auto-open browser on start",
            variable=self.var_auto_open,
            command=lambda: self._auto_apply_quiet(trigger_sync=False),
            bg=self.panel,
            fg=self.fg,
            selectcolor=self.input_bg,
            activebackground=self.panel,
        ).pack(side=tk.LEFT)

        s3 = tk.Frame(api_box, bg=self.panel)
        s3.pack(fill=tk.X)
        self._btn(s3, "Clear API Cache", self.on_clear_cache).pack(side=tk.LEFT, padx=(0, 8))
        self._btn(s3, "Open Data Folder", self.on_open_data_dir).pack(side=tk.LEFT, padx=(0, 8))
        self._btn(s3, "Reset Settings", self.on_reset_settings, bg="#4a1d1d").pack(side=tk.LEFT)

        # Disclaimer footer
        tk.Label(
            self.tab_monitor,
            text=(
                "Independent open-source tool. Not affiliated with or endorsed by Chess.com. "
                "Uses strict serial requests, User-Agent identification, ETag/304 caching & 429 backoff."
            ),
            bg=self.bg,
            fg=self.sub,
            font=("Segoe UI", 8),
            wraplength=670,
            justify=tk.LEFT,
        ).pack(anchor=tk.W, pady=(2, 0))

    def on_open_calendar(self) -> None:
        if self._calendar_popup is not None and self._calendar_popup.winfo_exists():
            self._calendar_popup.close()
            self._calendar_popup = None
            return

        def _picked(formatted: str) -> None:
            self.var_start_dt.set(formatted)
            self._auto_apply_quiet(trigger_sync=True)

        self._calendar_popup = CalendarPopup(
            self.root,
            initial_value=self.var_start_dt.get(),
            on_select=_picked,
            anchor=self.ent_start_dt,
        )

    def _set_quick_start(self, kind: str) -> None:
        now = datetime.now()
        if kind == "now":
            dt = now
        elif kind == "today":
            dt = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif kind == "7d":
            dt = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            dt = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        self.var_start_dt.set(dt.strftime("%Y-%m-%d %H:%M"))
        self._auto_apply_quiet(trigger_sync=True)

    def _sync_account_pickers(self) -> None:
        """Keep Treeview, Header badge, Goal dropdown, and Custom URL dropdown in lockstep."""
        for row in self.tree_accounts.get_children():
            self.tree_accounts.delete(row)

        snap = self.tracker.get_snapshot()
        live_by_user = {
            a.get("username", "").lower(): a for a in snap.get("accounts", [])
        }
        for idx, acc in enumerate(self.accounts_list):
            info = live_by_user.get(acc.username.lower())
            if info:
                if info.get("error"):
                    live_txt = f"Error: {info['error']}"
                else:
                    tc = str(info.get("active_tc") or "").upper()
                    rtg = info.get("rating") or 0
                    chg = info.get("rating_change") or 0
                    live_txt = f"{tc} {rtg} ({chg:+d})" if rtg > 0 else "No games yet"
            else:
                live_txt = "Pending sync" if acc.enabled else "Disabled"
            self.tree_accounts.insert(
                "",
                tk.END,
                iid=str(idx),
                values=("✓" if acc.enabled else "✗", acc.username, acc.label or "-", live_txt),
            )

        enabled_accs = [a for a in self.accounts_list if a.enabled]
        if not enabled_accs:
            self.var_header_accounts.set("No active accounts")
            self.lbl_accounts_pill.config(fg=self.warn)
        elif len(enabled_accs) == 1:
            disp = enabled_accs[0].label or enabled_accs[0].username
            self.var_header_accounts.set(f"Tracking: {disp}")
            self.lbl_accounts_pill.config(fg=self.blue)
        else:
            first = enabled_accs[0].label or enabled_accs[0].username
            self.var_header_accounts.set(f"Tracking: {first} +{len(enabled_accs) - 1} ({len(enabled_accs)})")
            self.lbl_accounts_pill.config(fg=self.blue)

        goal_opts = [GOAL_AUTO_LABEL, *[a.username for a in enabled_accs]]
        self.cb_goal_account["values"] = goal_opts
        cur_goal_acc = self.var_goal_account_choice.get().strip()
        if cur_goal_acc != GOAL_AUTO_LABEL and not any(
            a.username.lower() == cur_goal_acc.lower() for a in enabled_accs
        ):
            self.var_goal_account_choice.set(GOAL_AUTO_LABEL)

        url_acc_opts = ["All Enabled", *[a.username for a in enabled_accs]]
        self.cb_url_acc["values"] = url_acc_opts
        if self.var_url_account.get() not in url_acc_opts:
            self.var_url_account.set("All Enabled")

    def on_add_account(self) -> None:
        u = self.var_new_user.get().strip()
        lbl = self.var_new_label.get().strip()
        if not u:
            messagebox.showerror("Error", "Please enter a Chess.com username.")
            return
        if any(a.username.lower() == u.lower() for a in self.accounts_list):
            messagebox.showinfo("Info", f"'{u}' is already in the account list.")
            return
        self.accounts_list.append(AccountConfig(username=u, label=lbl, enabled=True))
        self.var_new_user.set("")
        self.var_new_label.set("")
        self._sync_account_pickers()
        self._update_obs_url()
        self._auto_apply_quiet(trigger_sync=True)

    def on_toggle_account(self) -> None:
        sel = self.tree_accounts.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.accounts_list):
            self.accounts_list[idx].enabled = not self.accounts_list[idx].enabled
            self._sync_account_pickers()
            self._update_obs_url()
            self._auto_apply_quiet(trigger_sync=True)

    def on_remove_account(self) -> None:
        sel = self.tree_accounts.selection()
        if not sel:
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.accounts_list):
            self.accounts_list.pop(idx)
            self._sync_account_pickers()
            self._update_obs_url()
            self._auto_apply_quiet(trigger_sync=True)

    def _refresh_preset_dropdown(self) -> None:
        self.all_presets = self.registry.list_presets()
        cat = self.var_category.get()
        filtered = [p for p in self.all_presets if cat == "All" or p.category == cat]
        names = [p.name for p in filtered]
        self.cb_preset["values"] = names
        if names and self.var_preset_name.get() not in names:
            self.var_preset_name.set(names[0])
        self._on_preset_combo_changed(auto_apply=False)

    def _selected_preset_info(self) -> Optional[PresetInfo]:
        name = self.var_preset_name.get().strip()
        for p in self.all_presets:
            if p.name == name:
                return p
        return self.registry.get_preset(name)

    def _on_preset_combo_changed(self, auto_apply: bool = False) -> None:
        info = self._selected_preset_info()
        if info:
            self.lbl_preset_desc.config(text=f"[{info.category}] {info.description}")
        else:
            self.lbl_preset_desc.config(text="")
        if auto_apply:
            self._auto_apply_quiet(trigger_sync=False)

    def _on_toggle_goal_enabled(self) -> None:
        if self.var_goal_enabled.get():
            self.var_show_goal.set(True)
        self._auto_apply_quiet(trigger_sync=False)

    def _on_goal_entry_commit(self, _event: Optional[tk.Event] = None) -> None:
        if self._stopped:
            return
        new_cfg = self._build_config_from_ui(strict_date=False)
        if new_cfg is None:
            return
        if new_cfg.goal != self.config.goal:
            self._auto_apply_quiet(trigger_sync=False)

    def _on_toggle_tc(self, tc: str) -> None:
        if self.tc_selected.get(tc) and sum(1 for v in self.tc_selected.values() if v) <= 1:
            self._show_toast("Keep at least 1 time control active", color=self.warn)
            return
        self.tc_selected[tc] = not self.tc_selected.get(tc, False)
        self._refresh_tc_mode_ui()
        self._auto_apply_quiet(trigger_sync=False)

    def _apply_tc_preset(self, tcs: tuple[str, ...]) -> None:
        chosen = set(tcs)
        for tc in VALID_TIME_CONTROLS:
            self.tc_selected[tc] = tc in chosen
        self._refresh_tc_mode_ui()
        self._auto_apply_quiet(trigger_sync=False)

    def _on_select_multi_mode(self, mode: str) -> None:
        active_count = sum(1 for v in self.tc_selected.values() if v)
        if active_count < 2:
            return
        self._selected_multi_mode = mode
        if mode == "separate":
            self.var_show_tc.set(True)
        self._refresh_tc_mode_ui()
        self._auto_apply_quiet(trigger_sync=False)

    def _on_filter_change(self) -> None:
        self._refresh_tc_mode_ui()
        self._auto_apply_quiet(trigger_sync=False)

    def _refresh_tc_mode_ui(self) -> None:
        active_tcs = [tc for tc in VALID_TIME_CONTROLS if self.tc_selected.get(tc)]
        if not active_tcs:
            self.tc_selected["blitz"] = True
            active_tcs = ["blitz"]

        for tc, btn in self.tc_buttons.items():
            is_on = self.tc_selected.get(tc, False)
            btn.config(
                bg=self.accent if is_on else self.input_bg,
                fg="#031a10" if is_on else self.sub,
                activebackground=self.accent if is_on else self.blue,
                activeforeground="#031a10",
            )

        is_single = len(active_tcs) == 1
        desc_map = {k: d for k, _lbl, d in MULTI_MODE_SPECS}
        name_map = {k: lbl for k, lbl, _d in MULTI_MODE_SPECS}

        if is_single:
            for btn in self.mode_buttons.values():
                btn.config(
                    state=tk.DISABLED,
                    bg="#1a1f26",
                    fg="#555e68",
                    disabledforeground="#555e68",
                    cursor="arrow",
                )
            tc_title = active_tcs[0].title()
            self.var_mode_hint.set(
                f"Single time control active: showing {tc_title} only (W-D-L, rating & streaks)."
            )
            mode_summary = f"{tc_title} only"
        else:
            for mk, btn in self.mode_buttons.items():
                selected = mk == self._selected_multi_mode
                btn.config(
                    state=tk.NORMAL,
                    bg=self.blue if selected else self.input_bg,
                    fg="#041529" if selected else self.fg,
                    activebackground=self.blue,
                    activeforeground="#041529",
                    cursor="hand2",
                )
            self.var_mode_hint.set(desc_map.get(self._selected_multi_mode, ""))
            tc_joined = " + ".join(tc.title() for tc in active_tcs)
            mode_summary = f"{tc_joined} · {name_map.get(self._selected_multi_mode, 'Combined Total')}"

        parts = [
            mode_summary,
            "Rated" if self.var_rated_only.get() else "Rated + Unrated",
            "Standard" if self.var_standard_only.get() else "All Variants",
        ]
        self.var_filter_summary.set(" · ".join(parts))

    def _build_config_from_ui(self, *, strict_date: bool = True) -> Optional[AppConfig]:
        start_raw = self.var_start_dt.get().strip()
        try:
            parse_start_datetime(start_raw)
        except Exception:
            if strict_date:
                messagebox.showerror(
                    "Invalid Date/Time",
                    "Use YYYY-MM-DD HH:MM or YYYY-MM-DD (e.g. 2026-12-11 19:30).",
                )
            return None

        selected_tcs = [tc for tc in VALID_TIME_CONTROLS if self.tc_selected.get(tc)]
        if not selected_tcs:
            selected_tcs = ["blitz"]

        if len(selected_tcs) == 1:
            mode = "single"
            single_tc = selected_tcs[0]
        else:
            mode = self._selected_multi_mode
            single_tc = selected_tcs[0]
        preset_info = self._selected_preset_info()
        preset_slug = preset_info.slug if preset_info else "default_glass"

        goal_acc_sel = self.var_goal_account_choice.get().strip()
        goal_acc = "" if (not goal_acc_sel or goal_acc_sel == GOAL_AUTO_LABEL) else goal_acc_sel

        try:
            goal_start = (
                int(self.var_goal_start.get().strip())
                if self.var_goal_start.get().strip()
                else None
            )
        except ValueError:
            goal_start = None
        try:
            goal_target = int(self.var_goal_target.get().strip())
        except ValueError:
            goal_target = 2000

        try:
            poll_int = int(self.var_poll_interval.get().strip())
        except ValueError:
            poll_int = 15
        try:
            port = int(self.var_port.get().strip())
        except ValueError:
            port = 8001

        return AppConfig(
            accounts=[AccountConfig(a.username, a.label, a.enabled) for a in self.accounts_list],
            start_datetime=start_raw,
            filters=FilterConfig(
                time_controls=selected_tcs,
                tracking_mode=mode,
                single_tc=single_tc,
                rated_only=self.var_rated_only.get(),
                standard_only=self.var_standard_only.get(),
            ),
            goal=GoalConfig(
                enabled=self.var_goal_enabled.get(),
                title=self.var_goal_title.get(),
                time_control=self.var_goal_tc.get(),
                account=goal_acc,
                start_rating=goal_start,
                target_rating=goal_target,
            ),
            display=DisplayConfig(
                preset=preset_slug,
                scale=float(self.var_scale.get()),
                show_header=self.var_show_header.get(),
                show_streak=self.var_show_streak.get(),
                show_form=self.var_show_form.get(),
                show_tc_breakdown=self.var_show_tc.get(),
                show_goal=self.var_show_goal.get(),
                show_accuracy=self.var_show_accuracy.get(),
                show_winrate=self.var_show_winrate.get(),
                show_updated=self.var_show_updated.get(),
            ),
            api=ApiConfig(
                contact=self.var_contact.get(),
                poll_interval=poll_int,
                min_request_gap=self.config.api.min_request_gap,
            ),
            port=port,
            auto_open_browser=self.var_auto_open.get(),
            session_baselines=dict(self.tracker.get_config().session_baselines),
        ).normalized()

    def _auto_apply_quiet(self, *, trigger_sync: bool = False) -> None:
        """Persist and push widget/dropdown changes live to tracker and OBS without popups."""
        new_cfg = self._build_config_from_ui(strict_date=False)
        if new_cfg is None:
            return
        self.config = save_config(new_cfg)
        self.tracker.update_config(self.config, bump_version=True)
        self.server.sync_legacy_html(self.config.display.preset)
        if trigger_sync and any(a.enabled for a in self.config.accounts):
            self.tracker.trigger_refresh()
        self._update_obs_url()
        self._sync_account_pickers()
        self._show_toast("✓ Updated OBS")

    def _toggle_custom_url_builder(self) -> None:
        if self.var_custom_url_enabled.get():
            self.custom_url_frame.pack(fill=tk.X)
        else:
            self.custom_url_frame.pack_forget()
        self._update_obs_url()

    def _update_obs_url(self) -> None:
        base = f"{self.server.base_url()}/overlay"
        if not self.var_custom_url_enabled.get():
            self.var_obs_url.set(base)
            return

        query: dict[str, str] = {}
        acc = self.var_url_account.get()
        if acc and acc != "All Enabled":
            query["account"] = acc
        tc = self.var_url_tc.get()
        if tc and tc != "Session Default":
            query["tc"] = tc
        sty_name = self.var_url_style.get()
        if sty_name and sty_name != "Use Active":
            p_info = self.registry.get_preset(sty_name)
            query["style"] = p_info.slug if p_info else sty_name
        self.var_obs_url.set(f"{base}?{urlencode(query)}" if query else base)

    def on_apply(self) -> None:
        pending_user = self.var_new_user.get().strip()
        if pending_user:
            u = pending_user
            lbl = self.var_new_label.get().strip()
            if not any(a.username.lower() == u.lower() for a in self.accounts_list):
                self.accounts_list.append(AccountConfig(username=u, label=lbl, enabled=True))
            self.var_new_user.set("")
            self.var_new_label.set("")

        new_cfg = self._build_config_from_ui(strict_date=True)
        if new_cfg is None:
            return
        if not any(a.enabled for a in new_cfg.accounts):
            messagebox.showwarning("No Active Account", "Add and enable at least one Chess.com username.")
            return

        self.config = save_config(new_cfg)
        self.tracker.update_config(self.config, bump_version=True)
        self.server.sync_legacy_html(self.config.display.preset)
        self.tracker.trigger_refresh()
        self._update_obs_url()
        self._sync_account_pickers()
        self._show_toast("✓ Saved & updated OBS")

    def on_refresh(self) -> None:
        self.tracker.trigger_refresh()
        self._show_toast("Checking Chess.com...", color=self.blue)

    def on_open_gallery(self) -> None:
        webbrowser.open(self.server.base_url() + "/gallery")

    def on_copy_url(self) -> None:
        self._update_obs_url()
        url = self.var_obs_url.get()
        self.root.clipboard_clear()
        self.root.clipboard_append(url)
        self.root.update_idletasks()
        self.var_copy_btn.set("✓ Copied!")
        self.root.after(1600, lambda: self.var_copy_btn.set("Copy OBS URL"))

    def on_open_preview(self) -> None:
        self._update_obs_url()
        webbrowser.open(self.var_obs_url.get())

    def on_clear_cache(self) -> None:
        count = self.tracker.clear_cache()
        messagebox.showinfo(
            "API Cache Cleared",
            f"Removed {count} cached API file(s) and triggered fresh sync.",
        )

    def on_open_data_dir(self) -> None:
        docs_dir = get_docs_dir()
        try:
            if sys.platform == "win32":
                os.startfile(docs_dir)
            else:
                webbrowser.open("file://" + docs_dir)
        except Exception as exc:
            messagebox.showinfo("Data Folder", f"Folder path:\n{docs_dir}\n({exc})")

    def on_reset_settings(self) -> None:
        if not messagebox.askyesno("Reset Settings", "Clear saved preferences and reset to defaults?"):
            return
        prefs = get_prefs_path()
        if os.path.exists(prefs):
            try:
                os.remove(prefs)
            except OSError:
                pass
        self.accounts_list.clear()
        self.var_start_dt.set(default_start_datetime_str())
        self.var_contact.set("")
        self.var_goal_enabled.set(False)
        self.var_goal_account_choice.set(GOAL_AUTO_LABEL)
        for tc in VALID_TIME_CONTROLS:
            self.tc_selected[tc] = tc in ("bullet", "blitz", "rapid")
        self._selected_multi_mode = "combined"
        self.var_rated_only.set(True)
        self.var_standard_only.set(True)
        self._refresh_tc_mode_ui()
        self.config = AppConfig().normalized()
        self.tracker.update_config(self.config, bump_version=True)
        self._sync_account_pickers()
        self._update_obs_url()

    def _poll_ui(self) -> None:
        if self._stopped:
            return

        with self._ui_lock:
            pending_slug = self._pending_preset_slug
            self._pending_preset_slug = None

        if pending_slug:
            p_info = self.registry.get_preset(pending_slug)
            if p_info:
                self.var_category.set("All")
                self._refresh_preset_dropdown()
                self.var_preset_name.set(p_info.name)
                self._on_preset_combo_changed(auto_apply=False)

        snap = self.tracker.get_snapshot()
        health = self.tracker.get_live_health()
        status = str(health.get("status") or "idle").upper()
        self.var_status_pill.set(f"{status} · :{self.server.port}")

        pill_color = self.sub
        if status == "OK":
            pill_color = self.accent
        elif status == "RATE_LIMITED":
            pill_color = self.warn
        elif status == "ERROR":
            pill_color = self.danger
        self.lbl_status_pill.config(fg=pill_color)

        # Update detailed API Pulls & TOS Compliance metrics
        total_pulls = int(health.get("requests_total", 0) or 0)
        fresh_200 = int(health.get("requests_200", 0) or 0)
        hits_304 = int(health.get("cache_hits_304", 0) or 0)
        rpm = int(health.get("requests_last_minute", 0) or 0)
        local_hits = int(health.get("cache_hits_local", 0) or 0)
        rl_hits = int(health.get("rate_limit_hits", 0) or 0)
        rl_active = bool(health.get("rate_limited"))

        self.var_m_pulls.set(f"{total_pulls} ({fresh_200} fresh · {hits_304} unchanged 304)")
        self.var_m_rpm.set(f"{rpm} / min")
        self.var_m_local.set(f"{local_hits} calls skipped")
        self.var_m_429.set(f"{rl_hits} ({'THROTTLED' if rl_active else 'Clear'})")
        if self._lbl_m429 is not None:
            self._lbl_m429.config(fg=self.warn if rl_active else (self.danger if rl_hits > 0 else self.accent))

        self.var_m_sync.set(_format_local_sync_time(health.get("last_sync_iso")))

        now_ep = time.time()
        backoff_until = health.get("backoff_until")
        next_poll_at = health.get("next_poll_at")
        if rl_active and backoff_until:
            rem = max(0, int(round(float(backoff_until) - now_ep)))
            self.var_m_next.set(f"Backoff {rem}s")
            self.var_next_check_badge.set(f"Backoff: {rem}s")
        elif next_poll_at is None:
            self.var_m_next.set("Checking now...")
            self.var_next_check_badge.set("Checking...")
        else:
            rem = max(0, int(round(float(next_poll_at) - now_ep)))
            self.var_m_next.set(f"in {rem}s")
            self.var_next_check_badge.set(f"Next check: {rem}s")

        has_contact = bool(self.var_contact.get().strip())
        if has_contact:
            self.lbl_contact_pill.config(text="✓ Contact Set", fg=self.accent)
        else:
            self.lbl_contact_pill.config(text="⚠ Contact Recommended", fg=self.warn)

        # Render live session summary
        p = snap.get("primary") or {}
        lines = [
            f"Active View : {p.get('active_account') or 'N/A'}  |  TC: {str(p.get('active_tc') or '').upper()}  |  Mode: {p.get('tracking_mode')}",
            f"Record      : {p.get('wins', 0)}W - {p.get('draws', 0)}D - {p.get('losses', 0)}L  (WR: {p.get('win_rate', 0)}%)",
            f"Rating      : {p.get('rating') or '----'}  ({p.get('rating_change', 0):+d})  |  Peak: {p.get('session_peak') or '----'}  |  Perf: {p.get('performance_rating') or '----'}",
            f"Accuracy    : {p.get('avg_accuracy') if p.get('avg_accuracy') is not None else '--'}%  |  Streak: {(p.get('current_streak') or {}).get('count', 0)} {(p.get('current_streak') or {}).get('type', 'none')}",
            "",
            "Per Time Control:",
        ]
        for tc, tinfo in (snap.get("time_controls") or {}).items():
            lines.append(
                f"  - {tc.upper():6s}: {tinfo.get('rating') or '----'} ({tinfo.get('rating_change', 0):+d}) | "
                f"{tinfo.get('wins', 0)}W-{tinfo.get('draws', 0)}D-{tinfo.get('losses', 0)}L"
            )
        if snap.get("goal", {}).get("enabled"):
            g = snap["goal"]
            lines.append("")
            lines.append(
                f"Goal        : {g.get('title')} -> {g.get('current_rating')}/{g.get('target_rating')} ({g.get('progress_pct')}%)"
            )
        if health.get("last_error"):
            lines.append("")
            lines.append(f"Last Error  : {health['last_error']}")

        self.txt_monitor.config(state=tk.NORMAL)
        self.txt_monitor.delete("1.0", tk.END)
        self.txt_monitor.insert("1.0", "\n".join(lines))
        self.txt_monitor.config(state=tk.DISABLED)

        selected = self.tree_accounts.selection()
        self._sync_account_pickers()
        for sid in selected:
            if self.tree_accounts.exists(sid):
                self.tree_accounts.selection_add(sid)

        self._after_id = self.root.after(1000, self._poll_ui)

    def on_stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        if self._after_id is not None:
            try:
                self.root.after_cancel(self._after_id)
            except Exception:
                pass
        if self._toast_after_id is not None:
            try:
                self.root.after_cancel(self._toast_after_id)
            except Exception:
                pass
        if self._calendar_popup is not None and self._calendar_popup.winfo_exists():
            self._calendar_popup.close()
        self.tracker.stop()
        self.server.stop()
        try:
            self.root.destroy()
        except Exception:
            pass
