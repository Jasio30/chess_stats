"""Tests for pure-Tkinter dropdown calendar date picker."""

from __future__ import annotations

import tkinter as tk
import unittest

from chess_stats_app.date_picker import (
    CalendarPopup,
    format_date_time,
    parse_date_time_parts,
)


class TestDatePicker(unittest.TestCase):
    def test_parse_and_format_helpers(self) -> None:
        self.assertEqual(parse_date_time_parts("2026-12-11 19:45"), (2026, 12, 11, 19, 45))
        self.assertEqual(parse_date_time_parts("2026-02-03"), (2026, 2, 3, 0, 0))
        self.assertEqual(format_date_time(2026, 2, 31, 25, -3), "2026-02-28 23:00")

    def test_calendar_popup_selection_smoke(self) -> None:
        root = tk.Tk()
        root.withdraw()
        try:
            picked: list[str] = []
            popup = CalendarPopup(
                root,
                initial_value="2026-12-01 18:30",
                on_select=picked.append,
            )
            root.update()
            self.assertIn(15, popup._day_buttons)
            popup.select_day(15)
            root.update()
            self.assertEqual(picked, ["2026-12-15 18:30"])
            self.assertFalse(popup.winfo_exists())
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
