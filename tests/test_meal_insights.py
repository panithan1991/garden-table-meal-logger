from datetime import date
from pathlib import Path
import sys
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meal_insights import show_favorites, weekly_totals


def test_seven_dates_across_new_year_with_unlogged_and_zero_calorie_days():
    rows = [
        {"meal_date": "2025-12-27", "total_calories": 100},
        {"meal_date": "2025-12-28", "total_calories": 0},
        {"meal_date": "2026-01-03", "total_calories": "30.5"},
        {"meal_date": "2026-01-03", "total_calories": 150},
        {"meal_date": "2026-01-04", "total_calories": 600},
    ]
    week = weekly_totals(rows, date(2026, 1, 3))
    assert len(week) == 7
    assert week[0] == (date(2025, 12, 28), 1, 0)
    assert all(count == 0 and kcal is None for _, count, kcal in week[1:-1])
    assert week[-1] == (date(2026, 1, 3), 2, 180.5)


def test_favorite_names_are_displayed_as_text():
    with patch("meal_insights.st") as view:
        show_favorites([("ข้าว <b>ไข่</b> & ผัก", 3)])
    html = view.html.call_args.args[0]
    assert "ข้าว &lt;b&gt;ไข่&lt;/b&gt; &amp; ผัก" in html
    assert "3 ครั้ง" in html
