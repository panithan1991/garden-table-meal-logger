"""Exercise the live dashboard paths with local Supabase/Atlas responses."""

import sys
from contextlib import nullcontext
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accounts import Session
from journal_ui import meal_photo, today_bangkok


def test_removed_mobile_navigation_widget_does_not_interrupt_current_page():
    app = AppTest.from_string(
        '''
import streamlit as st
from journal_ui import open_mobile_page

st.session_state["journal_page"] = "week"
open_mobile_page("demo")
'''
    ).run()

    assert not app.exception
    assert app.session_state["journal_page"] == "week"


@pytest.mark.parametrize(("record_button", "logout_button"), [
    ("nav_add", "signout"),
    ("add_top", "mobile_signout"),
])
def test_owner_history_photo_date_and_goal_survive_navigation_and_logout(monkeypatch, record_button, logout_button):
    today = today_bangkok()
    yesterday = today - timedelta(days=1)
    members = {
        name: Session(str(uuid4()), f"{name}@example.invalid", name, "", 4102444800, name)
        for name in ("Rose", "Basil")
    }
    photo = meal_photo((ROOT / "assets/banana.jpg").read_bytes())
    rows, docs = [], {}
    for handle, day, menu, calories, has_photo in [
        ("Rose", today, "ซุปเห็ด", 124, False),
        ("Rose", yesterday, "ข้าวเต้าหู้", 400, True),
        ("Basil", today, "สลัดฟักทอง", 285, False),
    ]:
        meal_id = str(uuid4())
        summary = dict(id=meal_id, user_id=members[handle].user_id, meal_date=day.isoformat(),
                       meal_type="มื้อเย็น", menu_name=menu, total_calories=calories,
                       protein_g=10, carbs_g=23, fat_g=5)
        rows.append({**summary, "mongo_detail_id": meal_id})
        detail = {"ingredients": [{"item": "ผักสด", "grams": 75}]}
        if has_photo:
            detail["photo_jpeg"] = photo
        docs[meal_id] = dict(_id=meal_id, summary=summary, details=detail)

    def query_sql(method, endpoint, headers, params):
        assert method == "GET"
        handle = headers["Authorization"].removeprefix("Bearer ")
        owner = members[handle].user_id
        assert params["user_id"] == f"eq.{owner}"
        return [r for r in rows if r["user_id"] == owner and params["meal_date"] == f"eq.{r['meal_date']}"]

    def query_mongo(query, projection=None, **options):
        matching = [docs[key] for key in query["_id"]["$in"]
                    if docs[key]["summary"]["user_id"] == query["summary.user_id"]]
        if projection is None:
            return matching
        assert query["details.photo_jpeg"] == {"$type": "string"}
        return nullcontext([doc for doc in matching if "photo_jpeg" in doc["details"]])

    def query_insights(method, endpoint, headers, params):
        owner = members[headers["Authorization"].removeprefix("Bearer ")].user_id
        assert params["user_id"] == f"eq.{owner}"
        if "id" in params:
            return []
        return sorted((row for row in rows if row["user_id"] == owner), key=lambda row: row["id"])

    atlas = MagicMock()
    atlas.__enter__.return_value = atlas
    atlas.__getitem__.return_value.meal_details.find.side_effect = query_mongo
    settings = {"auth_ready": True, "live_enabled": False, "atlas_uri": "",
                "supabase_url": "https://fixture.invalid", "publishable_key": "fixture"}
    monkeypatch.setattr("accounts.public_settings", lambda: settings)
    monkeypatch.setattr("accounts.active_session", lambda settings, session: session)
    monkeypatch.setattr("accounts.sign_out", lambda settings, session: None)
    monkeypatch.setattr("google_auth.google_entry", lambda settings, code: members.get(code))
    monkeypatch.setattr("public_storage.verified_user", lambda settings, key: (members[key].user_id, members[key].email))
    monkeypatch.setattr("public_storage.atlas_client", lambda uri: atlas)
    monkeypatch.setattr("meal_store._request", query_sql)
    monkeypatch.setattr("public_storage._request", query_insights)

    app = AppTest.from_file(str(ROOT / "app.py"))

    def log_in(handle):
        app.query_params["code"] = handle
        app.run()
        assert not app.exception

    def output():
        return "".join(element.proto.body for element in app.get("html"))

    def click(label):
        next(button for button in app.button if button.label == label).click().run()
        assert not app.exception

    log_in("Rose")
    assert "ซุปเห็ด" in output() and "สลัดฟักทอง" not in output()
    app.button(key="nav_week").click().run()
    assert not app.exception and "124 kcal" in output() and "400 kcal" in output()
    assert "285 kcal" not in output()
    app.selectbox(key="mobile_destination").set_value("favorites").run()
    assert not app.exception and "ซุปเห็ด" in output() and "สลัดฟักทอง" not in output()
    assert photo in output()
    app.button(key="nav_overview").click().run()
    assert any(x.label == "เพิ่มรูปให้มื้อที่บันทึกแล้ว" for x in app.expander)
    owner = members["Rose"].user_id
    app.date_input(key=f"day_{owner}").set_value(yesterday - timedelta(days=1)).run()
    assert not app.exception and any("ยังไม่มีมื้ออาหาร" in notice.value for notice in app.info)
    assert "ซุปเห็ด" not in output()
    app.date_input(key=f"day_{owner}").set_value(yesterday).run()
    assert not app.exception
    assert "ข้าวเต้าหู้" in output() and "ซุปเห็ด" not in output()
    assert "<details" in output() and "ผักสด" in output() and photo in output()
    app.number_input(key=f"goal_{owner}_total_calories").set_value(1000).run()
    assert "40%" in output()  # Yesterday's 400 kcal divided by the updated 1,000 kcal goal.
    app.button(key=record_button).click().run()
    assert not app.exception
    click("กลับไปหน้าสรุป")
    assert app.date_input(key=f"day_{owner}").value == yesterday
    assert app.number_input(key=f"goal_{owner}_total_calories").value == 1000
    assert "ข้าวเต้าหู้" in output()

    app.button(key=logout_button).click().run()
    assert not app.exception
    assert not app.session_state["live_days"]
    assert "ข้าวเต้าหู้" not in output() and photo not in output()
    log_in("Basil")
    assert "สลัดฟักทอง" in output()
    assert not any(menu in output() for menu in ("ซุปเห็ด", "ข้าวเต้าหู้"))
    assert photo not in output()
    assert app.number_input(key=f"goal_{members['Basil'].user_id}_total_calories").value == 2000
    app.button(key="nav_favorites").click().run()
    assert not app.exception and "สลัดฟักทอง" in output() and "ซุปเห็ด" not in output()
    assert photo not in output()
