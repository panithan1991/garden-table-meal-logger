from datetime import date
from decimal import Decimal
from pathlib import Path
import sys
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from diary import example_meals
from meal_insights import _energy_mix, _percentage_labels, show_favorites, summarize_macros, weekly_totals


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
    from journal_ui import meal_photo

    saved = meal_photo((Path(__file__).resolve().parents[1] / "assets/banana.jpg").read_bytes())
    name = "ข้าว <b>ไข่</b> & ผัก"
    with patch("meal_insights.st") as view:
        show_favorites([(name, 3), ("แอปเปิล", 2), ("ต้มจืด", 1)],
                       photos={name: saved, "ต้มจืด": "invalid"},
                       demo_thumbnails={"แอปเปิล": "apple.png"})
    html = view.html.call_args.args[0]
    assert "ข้าว &lt;b&gt;ไข่&lt;/b&gt; &amp; ผัก" in html
    assert "3 ครั้ง" in html
    assert f'src="data:image/jpeg;base64,{saved}"' in html
    assert 'src="data:image/png;base64,' in html
    assert 'gt-favorite-placeholder">ไม่มีรูป' in html


def test_behavior_means_count_distinct_logged_dates_and_use_macro_energy():
    rows = [
        dict(meal_date="2026-11-01", protein_g=900, carbs_g=900, fat_g=900),
        dict(meal_date="2026-11-23", protein_g="20.2", carbs_g=40, fat_g=10),
        dict(meal_date="2026-11-23", protein_g="19.8", carbs_g=100, fat_g=30),
        dict(meal_date="2026-11-29", protein_g=80, carbs_g=280, fat_g=80),
        dict(meal_date="2026-11-30", protein_g=900, carbs_g=900, fat_g=900),
    ]
    count, means, shares = summarize_macros(iter(rows), date(2026, 11, 23), date(2026, 11, 29))
    assert count == 2
    assert means == {"protein_g": 60, "carbs_g": 210, "fat_g": 60}
    assert {key: round(value) for key, value in shares.items()} == {"protein_g": 15, "carbs_g": 52, "fat_g": 33}
    assert "พลังงานส่วนใหญ่มาจากคาร์บ 52%" in _energy_mix(shares)
    assert summarize_macros(rows, None, date(2026, 11, 29))[0] == 3


def test_behavior_distinguishes_empty_history_zero_energy_and_equal_maxima():
    today = date(2026, 11, 29)
    assert summarize_macros([], None, today) == (0, {}, {})
    zero = dict(meal_date=today, protein_g=0, carbs_g=0, fat_g=0)
    count, means, shares = summarize_macros([zero], None, today)
    assert count == 1 and all(value == 0 for value in means.values()) and not shares
    assert "เป็นศูนย์" in _energy_mix(shares)
    count, means, shares = summarize_macros([zero, dict(zero, meal_date="2026-11-28", protein_g=2.5, carbs_g=2.5)], None, today)
    assert count == 2 and means["protein_g"] == Decimal("1.25")
    assert "โปรตีนและคาร์บให้พลังงานสูงสุดเท่ากัน (50% ต่อชนิด)" in _energy_mix(shares)


def test_behavior_range_widget_reloads_selected_dates_and_can_retry():
    def app():
        from datetime import date
        import streamlit as st
        from meal_insights import show_behavior
        from meal_store import StorageError

        def fetch(start, end):
            st.session_state.bounds = (start, end)
            if st.session_state.get("fail_once", True):
                st.session_state.fail_once = False
                raise StorageError("unavailable")
            return []

        show_behavior(fetch, date(2026, 1, 3), "period")

    screen = AppTest.from_function(app).run()
    assert not screen.exception and len(screen.error) == 1
    screen.button(key="period_retry").click().run()
    assert not screen.exception and not screen.error and len(screen.info) == 1
    assert screen.session_state.bounds == (date(2025, 12, 28), date(2026, 1, 3))
    screen.radio(key="period").set_value("30 วัน").run()
    assert screen.session_state.bounds == (date(2025, 12, 5), date(2026, 1, 3))
    screen.radio(key="period").set_value("ทั้งหมด").run()
    assert screen.session_state.bounds == (None, date(2026, 1, 3))


def test_energy_shares_of_real_demo_add_up_to_100_and_preserve_three_way_ties():
    today = date(2026, 11, 29)
    rows = [dict(row, meal_date=today) for row in example_meals()]
    _, _, shares = summarize_macros(rows, today, today)
    labels = _percentage_labels(shares)
    assert labels == {"protein_g": "24.5", "carbs_g": "50.9", "fat_g": "24.6"}
    assert sum(map(Decimal, labels.values())) == 100
    assert "พลังงานส่วนใหญ่มาจากคาร์บ 50.9%" in _energy_mix(shares)
    tied = dict(meal_date=today, protein_g=9, carbs_g=9, fat_g=4)
    _, _, shares = summarize_macros([tied], None, today)
    assert set(_percentage_labels(shares).values()) == {"33⅓"}
