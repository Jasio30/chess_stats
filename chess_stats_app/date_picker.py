"""Pure-Tkinter dropdown calendar and time picker for session start date selection."""

from __future__ import annotations

import calendar
import tkinter as tk
from datetime import datetime
from typing import Callable, Optional

from chess_stats_app.config import parse_start_datetime


def parse_date_time_parts(value: str) -> tuple[int, int, int, int, int]:
    """Parse a date/time string into (year, month, day, hour, minute)."""
    raw = (value or "").strip()
    if raw:
        try:
            dt = parse_start_datetime(raw)
            return dt.year, dt.month, dt.day, dt.hour, dt.minute
        except Exception:
            pass
    now = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    return now.year, now.month, now.day, now.hour, now.minute


def format_date_time(year: int, month: int, day: int, hour: int, minute: int) -> str:
    """Format date/time components into YYYY-MM-DD HH:MM."""
    h = max(0, min(23, int(hour)))
    m = max(0, min(59, int(minute)))
    _, max_day = calendar.monthrange(int(year), int(month))
    d = max(1, min(max_day, int(day)))
    return f"{int(year):04d}-{int(month):02d}-{d:02d} {h:02d}:{m:02d}"


class CalendarPopup(tk.Toplevel):
    """Dark-themed dropdown calendar + hour/minute picker anchored to a widget."""

    def __init__(
        self,
        parent: tk.Misc,
        initial_value: str,
        on_select: Callable[[str], None],
        anchor: Optional[tk.Widget] = None,
    ) -> None:
        super().__init__(parent)
        self._on_select = on_select

        self.bg = "#161b22"
        self.cell_bg = "#21262d"
        self.fg = "#f0f6fc"
        self.sub = "#8b949e"
        self.accent = "#00fa9a"
        self.blue = "#58a6ff"

        self.overrideredirect(True)
        self.configure(bg=self.bg, highlightthickness=1, highlightbackground="#30363d")

        y, m, d, hh, mm = parse_date_time_parts(initial_value)
        self.view_year = y
        self.view_month = m
        self.selected_year = y
        self.selected_month = m
        self.selected_day = d

        self.var_hour = tk.StringVar(value=f"{hh:02d}")
        self.var_minute = tk.StringVar(value=f"{mm:02d}")

        self._day_buttons: dict[int, tk.Button] = {}
        self._build_widgets()
        self._render_days()
        self._position_near(anchor or parent)

        self.bind("<Escape>", lambda _e: self.close())
        self.bind("<FocusOut>", self._handle_focus_out)
        self.focus_set()

    def _build_widgets(self) -> None:
        wrap = tk.Frame(self, bg=self.bg, padx=10, pady=10)
        wrap.pack(fill=tk.BOTH, expand=True)

        # Month / Year navigation header
        hdr = tk.Frame(wrap, bg=self.bg)
        hdr.pack(fill=tk.X, pady=(0, 6))

        nav_style = dict(
            bg=self.cell_bg,
            fg=self.fg,
            activebackground=self.blue,
            activeforeground="#000000",
            relief=tk.FLAT,
            width=3,
            cursor="hand2",
            font=("Segoe UI", 9, "bold"),
        )
        tk.Button(hdr, text="«", command=lambda: self._shift_month(-12), **nav_style).pack(side=tk.LEFT, padx=(0, 2))
        tk.Button(hdr, text="◀", command=lambda: self._shift_month(-1), **nav_style).pack(side=tk.LEFT)

        self.lbl_month = tk.Label(
            hdr,
            text="",
            bg=self.bg,
            fg=self.fg,
            font=("Segoe UI", 10, "bold"),
            width=15,
        )
        self.lbl_month.pack(side=tk.LEFT, expand=True)

        tk.Button(hdr, text="▶", command=lambda: self._shift_month(1), **nav_style).pack(side=tk.RIGHT)
        tk.Button(hdr, text="»", command=lambda: self._shift_month(12), **nav_style).pack(side=tk.RIGHT, padx=(0, 2))

        # Weekday header
        grid_hdr = tk.Frame(wrap, bg=self.bg)
        grid_hdr.pack(fill=tk.X)
        for col, name in enumerate(("Mo", "Tu", "We", "Th", "Fr", "Sa", "Su")):
            tk.Label(
                grid_hdr,
                text=name,
                bg=self.bg,
                fg=self.sub,
                width=4,
                font=("Segoe UI", 8, "bold"),
            ).grid(row=0, column=col, padx=1, pady=1)

        self.days_frame = tk.Frame(wrap, bg=self.bg)
        self.days_frame.pack(fill=tk.X, pady=(2, 8))

        # Time row (HH:MM)
        t_row = tk.Frame(wrap, bg=self.bg)
        t_row.pack(fill=tk.X, pady=(0, 8))
        tk.Label(t_row, text="Start Time:", bg=self.bg, fg=self.sub, font=("Segoe UI", 9)).pack(side=tk.LEFT)

        spin_cfg = dict(
            bg=self.cell_bg,
            fg=self.fg,
            buttonbackground=self.cell_bg,
            insertbackground=self.fg,
            relief=tk.FLAT,
            width=3,
            font=("Consolas", 10, "bold"),
            wrap=True,
        )
        self.spin_hour = tk.Spinbox(t_row, from_=0, to=23, format="%02.0f", textvariable=self.var_hour, **spin_cfg)
        self.spin_hour.pack(side=tk.LEFT, padx=(8, 2))
        tk.Label(t_row, text=":", bg=self.bg, fg=self.fg, font=("Consolas", 10, "bold")).pack(side=tk.LEFT)
        self.spin_minute = tk.Spinbox(t_row, from_=0, to=59, format="%02.0f", textvariable=self.var_minute, **spin_cfg)
        self.spin_minute.pack(side=tk.LEFT, padx=(2, 0))

        # Quick footer actions
        foot = tk.Frame(wrap, bg=self.bg)
        foot.pack(fill=tk.X)
        btn_cfg = dict(
            bg=self.cell_bg,
            fg=self.fg,
            activebackground=self.accent,
            activeforeground="#000000",
            relief=tk.FLAT,
            padx=8,
            pady=3,
            cursor="hand2",
            font=("Segoe UI", 8, "bold"),
        )
        tk.Button(foot, text="Today 00:00", command=self._pick_today_midnight, **btn_cfg).pack(side=tk.LEFT, padx=(0, 4))
        tk.Button(foot, text="Now", command=self._pick_now, **btn_cfg).pack(side=tk.LEFT)
        tk.Button(foot, text="Close", command=self.close, **btn_cfg).pack(side=tk.RIGHT)

    def _position_near(self, anchor: tk.Misc) -> None:
        self.update_idletasks()
        try:
            ax = anchor.winfo_rootx()
            ay = anchor.winfo_rooty() + anchor.winfo_height() + 2
        except Exception:
            ax, ay = 100, 100

        w = self.winfo_reqwidth()
        h = self.winfo_reqheight()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        x = max(0, min(ax, sw - w - 8))
        y = max(0, min(ay, sh - h - 8))
        self.geometry(f"+{x}+{y}")

    def _handle_focus_out(self, _event: tk.Event) -> None:
        self.after_idle(self._check_focus_close)

    def _check_focus_close(self) -> None:
        if not self.winfo_exists():
            return
        focused = self.focus_get()
        if focused is None:
            self.close()
            return
        if focused.winfo_toplevel() is not self:
            self.close()

    def _shift_month(self, delta: int) -> None:
        total = (self.view_year * 12 + (self.view_month - 1)) + delta
        self.view_year = total // 12
        self.view_month = (total % 12) + 1
        self._render_days()

    def _render_days(self) -> None:
        for child in self.days_frame.winfo_children():
            child.destroy()
        self._day_buttons.clear()

        month_name = calendar.month_name[self.view_month]
        self.lbl_month.config(text=f"{month_name} {self.view_year}")

        today = datetime.now()
        weeks = calendar.monthcalendar(self.view_year, self.view_month)

        for r_idx, week in enumerate(weeks):
            for c_idx, day in enumerate(week):
                if day == 0:
                    tk.Label(self.days_frame, text="", bg=self.bg, width=4).grid(row=r_idx, column=c_idx, padx=1, pady=1)
                    continue

                is_selected = (
                    self.view_year == self.selected_year
                    and self.view_month == self.selected_month
                    and day == self.selected_day
                )
                is_today = (
                    self.view_year == today.year
                    and self.view_month == today.month
                    and day == today.day
                )

                bg = self.accent if is_selected else self.cell_bg
                fg = "#031a10" if is_selected else (self.blue if is_today else self.fg)

                btn = tk.Button(
                    self.days_frame,
                    text=str(day),
                    width=4,
                    bg=bg,
                    fg=fg,
                    activebackground=self.accent,
                    activeforeground="#000000",
                    relief=tk.FLAT,
                    cursor="hand2",
                    font=("Segoe UI", 9, "bold" if (is_selected or is_today) else "normal"),
                    command=lambda d=day: self.select_day(d),
                )
                btn.grid(row=r_idx, column=c_idx, padx=1, pady=1)
                self._day_buttons[day] = btn

    def _safe_hm(self) -> tuple[int, int]:
        try:
            hh = int(self.var_hour.get())
        except ValueError:
            hh = 0
        try:
            mm = int(self.var_minute.get())
        except ValueError:
            mm = 0
        return max(0, min(23, hh)), max(0, min(59, mm))

    def select_day(self, day: int) -> None:
        hh, mm = self._safe_hm()
        formatted = format_date_time(self.view_year, self.view_month, day, hh, mm)
        self._on_select(formatted)
        self.close()

    def _pick_today_midnight(self) -> None:
        now = datetime.now()
        self._on_select(format_date_time(now.year, now.month, now.day, 0, 0))
        self.close()

    def _pick_now(self) -> None:
        now = datetime.now()
        self._on_select(format_date_time(now.year, now.month, now.day, now.hour, now.minute))
        self.close()

    def close(self) -> None:
        if self.winfo_exists():
            self.destroy()
