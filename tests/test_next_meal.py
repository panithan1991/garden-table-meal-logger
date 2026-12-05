from datetime import date, timedelta
from math import isfinite
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from next_meal import STARTER_MENUS, recommend_meals


DAY = date(2026, 11, 29)
YESTERDAY = DAY - timedelta(days=1)
GOALS = dict(total_calories=2000, protein_g=75, carbs_g=250, fat_g=65)


def meal(name, day=YESTERDAY, kcal=490, protein=25, carbs=55, fat=19):
    return dict(menu_name=name, meal_date=day.isoformat(), total_calories=kcal,
                protein_g=protein, carbs_g=carbs, fat_g=fat)


def test_starter_catalog_has_twelve_distinct_portioned_menus_with_nutrients():
    assert len(STARTER_MENUS) == len({entry["menu_name"] for entry in STARTER_MENUS}) == 12
    for entry in STARTER_MENUS:
        assert entry["menu_name"].strip() and entry["portion"].strip()
        assert entry["total_calories"] > 0
        assert all(isfinite(entry[key]) and entry[key] >= 0 for key in GOALS)


@pytest.mark.parametrize("history_count", [0, 1, 2, 3, 5])
def test_history_slots_are_filled_before_starters(history_count):
    rows = [meal(f"เมนูประวัติ {i}") for i in range(history_count)]
    picks = recommend_meals(iter(rows), GOALS, DAY)
    used = min(3, history_count)
    assert [pick["source"] for pick in picks] == ["history"] * used + ["starter"] * (3 - used)
    assert len({pick["menu_name"] for pick in picks}) == 3
    assert all(pick["reason"].strip() for pick in picks)
    assert {pick["menu_name"] for pick in picks[:used]} <= {row["menu_name"] for row in rows}
    assert {pick["menu_name"] for pick in picks[used:]} <= {row["menu_name"] for row in STARTER_MENUS}


def test_matching_history_and_starter_contribute_only_one_suggestion():
    first_starter = recommend_meals([], GOALS, DAY)[0]["menu_name"]
    picks = recommend_meals([meal(f"  {first_starter}  ")], GOALS, DAY)
    assert picks[0]["source"] == "history" and picks[0]["menu_name"] == first_starter
    assert len({pick["menu_name"] for pick in picks}) == 3


def test_no_meal_today_prefers_frequently_logged_dish_and_averages_servings():
    rows = [
        meal("Thai   Curry", protein=20),
        meal("thai curry", protein=40),
        meal("ต้มยำเห็ด"),
        meal("ปลานึ่งมะนาว", day=DAY + timedelta(days=1)),
    ]
    picks = recommend_meals(rows, GOALS, DAY)
    assert [p["source"] for p in picks] == ["history", "history", "starter"]
    assert " ".join(picks[0]["menu_name"].lower().split()) == "thai curry"
    assert picks[0]["protein_g"] == 30
    assert picks[1]["menu_name"] == "ต้มยำเห็ด"


def test_logged_day_ranks_close_protein_fit_above_a_starchy_dish():
    rows = [
        meal("อาหารที่บันทึกวันนี้", day=DAY, kcal=1600, protein=45, carbs=240, fat=63),
        meal("ปลากับผัก", kcal=170, protein=30, carbs=8, fat=2),
        meal("มันอบ", kcal=180, protein=2, carbs=32, fat=4),
    ]
    picks = [p["menu_name"] for p in recommend_meals(rows, GOALS, DAY)]
    assert picks.index("ปลากับผัก") < picks.index("มันอบ")


@pytest.mark.parametrize("fat", [30, 34])
def test_all_daily_goals_at_or_above_target_suppress_recommendations(fat):
    rows = [
        meal("มื้อแรก", day=DAY, kcal=900, protein=35, carbs=120, fat=fat),
        meal("มื้อที่สอง", day=DAY, kcal=1100, protein=40, carbs=130, fat=35),
    ]
    assert recommend_meals(iter(rows), GOALS, DAY) == []


@pytest.mark.parametrize("field", GOALS)
@pytest.mark.parametrize("invalid", [False, True])
def test_each_goal_needs_a_complete_total_at_target(field, invalid):
    row = meal("วันนี้", day=DAY, kcal=2000, protein=75, carbs=250, fat=65)
    row[field] = None if invalid else GOALS[field] - 1
    earlier = meal("เมื่อวาน", day=YESTERDAY, kcal=3000, protein=120, carbs=300, fat=90)
    assert len(recommend_meals([row, earlier], GOALS, DAY)) == 3


def test_missing_daily_goal_does_not_count_as_met():
    row = meal("วันนี้", day=DAY, kcal=2000, protein=75, carbs=250, fat=65)
    goals = {field: value for field, value in GOALS.items() if field != "fat_g"}
    assert len(recommend_meals([row], goals, DAY)) == 3


def test_missing_nutrition_is_not_presented_as_an_estimated_zero():
    rows = [dict(menu_name="แกงเห็ด", meal_date=YESTERDAY.isoformat(), total_calories="210")]
    pick = recommend_meals(rows, GOALS, DAY)[0]
    assert pick["source"] == "history" and pick["menu_name"] == "แกงเห็ด"
    assert pick["total_calories"] == 210
    assert all(pick[key] is None for key in ("protein_g", "carbs_g", "fat_g"))


def test_photo_references_follow_the_dish_and_exclude_future_or_missing_ids():
    rows = [
        dict(meal("Thai Curry", DAY), id="a"),
        dict(meal("Thai Curry", YESTERDAY), id="older", photo_jpeg="not returned"),
        dict(meal("thai   curry", DAY), id="z"),
        dict(meal("Thai Curry", DAY + timedelta(days=1)), id="future"),
        dict(meal("Thai Curry", YESTERDAY), id="older"),
        meal("Thai Curry"),
        meal("ข้าวต้มเห็ด"),
    ]
    picks = recommend_meals(rows, GOALS, DAY)
    curry = next(pick for pick in picks if pick["menu_name"] == "Thai Curry")
    assert curry["photo_meal_ids"] == ("z", "a", "older")
    assert "photo_jpeg" not in curry
    assert next(p for p in picks if p["menu_name"] == "ข้าวต้มเห็ด")["photo_meal_ids"] == ()
    assert "photo_meal_ids" not in next(p for p in picks if p["source"] == "starter")
