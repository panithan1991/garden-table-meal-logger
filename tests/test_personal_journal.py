import sys
import time
from contextlib import nullcontext
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from urllib.parse import urlunsplit
from uuid import uuid4

import pytest
from PIL import Image
from streamlit.testing.v1 import AppTest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from accounts import DISPLAY_NAME_KEY, Session, SessionEnded, active_session, public_settings, verified_user
import browser_session as remembered
import line_settings
from meal_store import StorageError, attach_photo, save_record, top_menus
from nutrition import estimate, prepare_image, sample_result
from public_storage import PersonalStore, atlas_client
from quota_budget import MakeSnapshot


def test_line_connect_opens_oauth_from_the_first_button_and_refreshes_expired_links(monkeypatch):
    now = [1000]
    starts = []
    status = {"sent_today": False, "login_ready": True}
    destination = "https://access.line.me/oauth2/v2.1/authorize?state="
    monkeypatch.setattr(line_settings, "monotonic", lambda: now[0])

    def request(settings, member, action, payload=None):
        if action == "status":
            return status.copy()
        assert action == "start"
        starts.append(destination + str(len(starts) + 1))
        return {"url": starts[-1]}

    def screen():
        from types import SimpleNamespace
        from line_settings import show_line_preferences

        show_line_preferences({}, SimpleNamespace(user_id="tester"))

    monkeypatch.setattr(line_settings, "_request", request)
    app = AppTest.from_function(screen).run()
    assert not app.exception
    assert any("3.02 เครดิต" in item.value and "0 เครดิต Make" in item.value for item in app.caption)
    link, = app.get("link_button")
    assert link.proto.label == "เชื่อม LINE ของฉัน"
    assert link.proto.type == "primary"
    assert link.proto.url == destination + "1"
    assert not any(button.label == link.proto.label for button in app.button)

    app.run()
    assert starts == [destination + "1"]
    now[0] += 600
    app.run()
    assert app.get("link_button")[0].proto.url == destination + "2"

    next(button for button in app.button if button.label == "สร้างลิงก์ยืนยันใหม่").click().run()
    assert app.get("link_button")[0].proto.url == destination + "3"

    status.update(pending_name="Nat", pending_version="verified-state")
    now[0] += 600
    app.run()
    assert not app.exception
    assert not app.get("link_button")
    assert any(button.label == "อนุญาตให้ส่งสรุปเข้า LINE ของฉัน" for button in app.button)
    assert len(starts) == 3


def test_new_line_user_can_consent_and_send_manually_without_daily_controls(monkeypatch):
    calls = []
    send_count = 0
    status = {"pending_name": "เพื่อนใหม่", "pending_version": "verified-version",
              "can_schedule": False, "sent_today": False}

    def request(settings, member, action, payload=None, **options):
        nonlocal send_count
        calls.append((member.user_id, action, payload))
        if action == "accept":
            assert payload == {"confirmed": True, "version": "verified-version"}
            status.update(active_name="เพื่อนใหม่", pending_name=None)
        if action == "send_now":
            send_count += 1
            if send_count == 1:
                return {"delivery": {"status": "processed", "retry": 1}, "preferences": status.copy()}
            status["sent_today"] = True
            return {"delivery": {"status": "processed", "accepted": 1}, "preferences": status.copy()}
        return status.copy()

    def screen():
        from types import SimpleNamespace
        from line_settings import show_line_preferences

        show_line_preferences({}, SimpleNamespace(user_id="new-owner"))

    monkeypatch.setattr(line_settings, "_request", request)
    app = AppTest.from_function(screen).run()
    assert not any(item.label == "ส่งตอนนี้" for item in app.button)
    button(app, "อนุญาตให้ส่งสรุปเข้า LINE ของฉัน").click().run()
    assert not app.checkbox
    button(app, "ส่งตอนนี้").click().run()
    button(app, "ลองส่งคำขอเดิมอีกครั้ง").click().run()
    assert not button(app, "ส่งตอนนี้").proto.disabled
    button(app, "ส่งตอนนี้").click().run()
    assert not button(app, "ส่งตอนนี้").proto.disabled
    assert not app.exception
    assert [action for _, action, _ in calls] == ["status", "accept", "send_now", "send_now", "send_now"]
    assert all(owner == "new-owner" for owner, _, _ in calls)
    first, retry, second = (payload["request_id"] for _, _, payload in calls[-3:])
    assert first == retry and first != second


def member(owner=None):
    return Session(owner or str(uuid4()), "taster@example.invalid", "session", "refresh", time.time() + 3600)


def banana(owner):
    return dict(estimate(sample_result(), {}, demo=True), user_id=owner, id=str(uuid4()),
                meal_date=date.today().isoformat(), meal_type="ของว่าง")


def button(app, label):
    return next(b for b in app.button if b.label == label)


def test_reject_unconfirmed_and_mismatched_owner():
    with patch("accounts._auth", return_value={"id": str(uuid4()), "email": "x@example.invalid"}):
        with pytest.raises(SessionEnded):
            verified_user({}, "session")
    old = member()
    another = {"id": str(uuid4()), "email": "another@example.invalid", "email_confirmed_at": "confirmed"}
    with patch("accounts._auth", return_value=another):
        with pytest.raises(SessionEnded):
            active_session({}, old)


def test_wrong_owner_cannot_connect_to_data_stores():
    old = member()
    store = PersonalStore({}, old)
    with patch("public_storage.verified_user", return_value=(str(uuid4()), old.email)), patch.object(store, "_connections") as conn:
        with pytest.raises(StorageError):
            store.read("2026-01-01")
        conn.assert_not_called()
    conn = Mock()
    with pytest.raises(StorageError):
        save_record(banana(member().user_id), old.user_id, conn, "test")
    conn.assert_not_called()


def test_insights_require_current_owner_before_read():
    current = member()
    store = PersonalStore({}, current)
    with patch("public_storage.verified_user", return_value=(str(uuid4()), current.email)), \
         patch("public_storage._request") as request:
        with pytest.raises(StorageError):
            store.weekly_rows(date(2026, 1, 2))
        with pytest.raises(StorageError):
            store.favorite_menus()
        with pytest.raises(StorageError):
            list(store.behavior_rows(None, date(2026, 1, 2)))
        with pytest.raises(StorageError):
            list(store.recommendation_rows(date(2026, 1, 2)))
        with patch("public_storage.atlas_client") as atlas:
            with pytest.raises(StorageError):
                store.recommendation_photos({"ข้าว": [str(uuid4())]})
            atlas.assert_not_called()
        request.assert_not_called()


def test_recommendations_page_over_owners_summaries_only():
    current = member()
    store = PersonalStore({"supabase_url": "https://example.invalid", "publishable_key": "public"}, current)
    meal = {"menu_name": "ข้าวไก่ย่าง", "meal_date": "2026-01-02", "total_calories": 500,
            "protein_g": 25, "carbs_g": 60, "fat_g": 12}
    with patch("public_storage.verified_user", return_value=(current.user_id, current.email)), \
         patch("public_storage._request", side_effect=[[{"id": "a", **meal}], []]) as request:
        assert list(store.recommendation_rows(date(2026, 1, 2))) == [{"id": "a", **meal}]
    for call, cursor in zip(request.call_args_list, (None, "gt.a"), strict=True):
        assert call.args[0] == "GET"
        assert call.kwargs["params"] == {
            "user_id": f"eq.{current.user_id}", "meal_date": "lte.2026-01-02",
            "select": "id,meal_date,menu_name,total_calories,protein_g,carbs_g,fat_g",
            "order": "id.asc", "limit": 500, **({"id": cursor} if cursor else {}),
        }


def test_recommended_photos_scope_reads_to_selected_owner_meals_and_skip_damaged_photo():
    from journal_ui import meal_photo
    owner = member()
    store = PersonalStore({"atlas_uri": "test"}, owner)
    photo = meal_photo(prepare_image((ROOT / "assets/banana.jpg").read_bytes()))
    ids = [str(uuid4()) for _ in range(3)]
    groups = {"ข้าวปลา": ids[:2], "เต้าหู้": ids[2:], "ไม่มีประวัติ": []}
    client = MagicMock()
    collection = client.__getitem__.return_value.meal_details
    collection.find.side_effect = [
        nullcontext([{"details": {"photo_jpeg": "broken"}}, {"details": {"photo_jpeg": photo}}]),
        nullcontext([]),
    ]
    with patch("public_storage.verified_user", return_value=(owner.user_id, owner.email)), \
         patch("public_storage.atlas_client", return_value=nullcontext(client)):
        assert store.recommendation_photos(groups) == {"ข้าวปลา": photo}
    assert collection.find.call_count == 2
    for call, expected_ids in zip(collection.find.call_args_list, [ids[:2], ids[2:]], strict=True):
        query, projection = call.args
        assert query == {"_id": {"$in": expected_ids}, "summary.user_id": owner.user_id,
                         "details.photo_jpeg": {"$type": "string"}}
        assert projection == {"_id": 0, "details.photo_jpeg": 1}
        assert call.kwargs == {"sort": [("summary.meal_date", -1), ("_id", -1)], "batch_size": 1}


def test_empty_photo_lookup_skips_databases_and_bounds_number_of_dishes():
    store = PersonalStore({}, member())
    with patch("public_storage.verified_user") as verify, patch("public_storage.atlas_client") as atlas:
        assert store.recommendation_photos({}) == {}
        assert store.recommendation_photos({"ไม่มีรูป": []}) == {}
        with pytest.raises(ValueError):
            store.recommendation_photos({str(i): [str(uuid4())] for i in range(4)})
        verify.assert_not_called()
        atlas.assert_not_called()


def test_next_meal_dashboard_uses_only_saved_demo_meals_and_never_analyzes():
    with patch("journal_ui.analyze") as analyze:
        app = AppTest.from_file(str(ROOT / "app.py")).run()
        app.toggle(key="next_meal_demo-user").set_value(True).run()
        def cards():
            assert not app.exception
            return next(el.proto.body for el in app.get("html") if "สามเมนูสำหรับมื้อถัดไป" in el.proto.body)
        html = cards()
        assert html.count(">ไอเดียให้ลอง<") == 3 and ">เคยบันทึก<" not in html
        from journal_ui import today_bangkok
        row = dict(banana("demo-user"), menu_name="Test <dish>", meal_date=today_bangkok().isoformat())
        other = dict(row, user_id="different-demo", menu_name="Other private dish")
        app.session_state["demo_meals"] = {"mine": row, "other": other}
        app.run()
        html = cards()
        assert "Test &lt;dish&gt;" in html and "Other private dish" not in html
        assert html.count(">ไอเดียให้ลอง<") == 2 and html.count(">เคยบันทึก<") == 1
        analyze.assert_not_called()


def test_next_meal_dashboard_replaces_cards_when_all_daily_goals_are_met():
    from journal_ui import today_bangkok

    today = today_bangkok().isoformat()
    row = dict(banana("demo-user"), meal_date=today, total_calories=2000,
               protein_g=75, carbs_g=250, fat_g=65)
    app = AppTest.from_file(str(ROOT / "app.py")).run()
    app.session_state["demo_meals"] = {"mine": row}
    app.toggle(key="next_meal_demo-user").set_value(True).run()
    assert not app.exception
    assert [item.value for item in app.success] == ["วันนี้ถึงเป้าครบแล้ว"]
    assert not any('class="next-meal-option"' in item.proto.body for item in app.get("html"))

    app.session_state["demo_meals"] = {"mine": dict(row, total_calories=1999)}
    app.run()
    assert not app.exception
    assert not app.success
    cards = next(item.proto.body for item in app.get("html") if "สามเมนูสำหรับมื้อถัดไป" in item.proto.body)
    assert cards.count('class="next-meal-option"') == 3


def test_weekly_summary_read_scopes_dates_and_paginates_without_photos():
    current = member()
    store = PersonalStore({"supabase_url": "https://example.invalid", "publishable_key": "public"}, current)
    first = {"id": "a", "meal_date": "2025-12-30", "total_calories": 100,
             "protein_g": 4, "carbs_g": 9, "fat_g": 3}
    second = {**first, "id": "b", "meal_date": "2026-01-02"}
    with patch("public_storage.verified_user", return_value=(current.user_id, current.email)), \
         patch("public_storage._request", side_effect=[[first], [second], []]) as request:
        result = store.weekly_rows(date(2026, 1, 2))
    assert [row["meal_date"] for row in result] == ["2025-12-30", "2026-01-02"]
    assert all("id" not in row for row in result)
    query_params = [call.kwargs["params"] for call in request.call_args_list]
    assert [params.get("id") for params in query_params] == [None, "gt.a", "gt.b"]
    for call, params in zip(request.call_args_list, query_params):
        assert call.args[2]["Authorization"] == "Bearer " + current.access
        assert params["user_id"] == "eq." + current.user_id
        assert params["and"] == "(meal_date.gte.2025-12-27,meal_date.lte.2026-01-02)"
        assert params["order"] == "id.asc"
        assert params["select"] == "id,meal_date,total_calories,protein_g,carbs_g,fat_g"


@pytest.mark.parametrize(("start", "filters"), [
    (date(2025, 12, 4), {"and": "(meal_date.gte.2025-12-04,meal_date.lte.2026-01-02)"}),
    (None, {"meal_date": "lte.2026-01-02"}),
])
def test_behavior_rows_return_all_owner_pages_with_only_selected_macros(start, filters):
    current = member()
    store = PersonalStore({"supabase_url": "https://example.invalid", "publishable_key": "public"}, current)
    meal = {"meal_date": "2026-01-02", "protein_g": 4, "carbs_g": 9, "fat_g": 3}
    pages = [[{**meal, "id": "a"}], [{**meal, "id": "b"}], []]
    with patch("public_storage.verified_user", return_value=(current.user_id, current.email)), \
         patch("public_storage._request", side_effect=pages) as request:
        assert list(store.behavior_rows(start, date(2026, 1, 2))) == [meal, meal]
    for call, cursor in zip(request.call_args_list, (None, "gt.a", "gt.b"), strict=True):
        assert call.args[0] == "GET"
        assert call.args[2]["Authorization"] == "Bearer " + current.access
        assert call.kwargs["params"] == {
            "user_id": "eq." + current.user_id, "order": "id.asc", "limit": 500,
            "select": "id,meal_date,protein_g,carbs_g,fat_g", **filters,
            **({"id": cursor} if cursor else {}),
        }


@pytest.mark.parametrize("variant", ["กระเพา", "กระเพรา"])
def test_basil_spelling_groups_only_matching_dishes(variant):
    dish = "ผัดกะเพราหมูสับราดข้าว"
    original = f"ผัด{variant}หมูสับราดข้าว"
    other_dishes = ["ผัดกะเพราไก่ราดข้าว", dish + "ไข่ดาว", "กระเพาะปลา"]
    rows = [{"menu_name": name} for name in [original, dish, *other_dishes]]
    expected = [(dish, 2)] + [(name, 1) for name in sorted(other_dishes)]
    assert top_menus(rows) == top_menus(reversed(rows)) == expected
    assert top_menus(rows[:1]) == [(dish, 1)]
    assert rows[0]["menu_name"] == original


def test_favorites_include_older_pages_and_have_deterministic_ties():
    current = member()
    store = PersonalStore({"supabase_url": "https://example.invalid", "publishable_key": "public"}, current)
    names = ["ข้าวต้ม", " Rice   Soup ", "z", "d", "b", "a", "c", "ข้าวต้ม", "rice soup"]
    rows = [{"id": str(i), "menu_name": name,
             "meal_date": "2026-11-29" if i < 6 else "2026-11-28"} for i, name in enumerate(names)]
    with patch("public_storage.verified_user", return_value=(current.user_id, current.email)), \
         patch("public_storage._request", side_effect=[rows[:6], rows[6:], []]) as request, \
         patch.object(store, "_saved_menu_photos", return_value={"Rice Soup": "saved-jpeg"}) as photos:
        favorites, pictures = store.favorite_menus()
    assert favorites == [("Rice Soup", 2), ("ข้าวต้ม", 2), ("a", 1), ("b", 1), ("c", 1)]
    assert pictures == {"Rice Soup": "saved-jpeg"}
    photos.assert_called_once_with({"Rice Soup": ["1", "8"], "ข้าวต้ม": ["0", "7"], "a": ["5"], "b": ["4"], "c": ["6"]})
    assert top_menus(reversed(rows)) == favorites
    assert top_menus([]) == []
    for call in request.call_args_list:
        assert call.kwargs["params"]["select"] == "id,menu_name,meal_date"
        assert call.kwargs["params"]["user_id"] == "eq." + current.user_id
        assert "and" not in call.kwargs["params"]


def test_settings_do_not_accept_privileged_key(monkeypatch):
    with patch("accounts.st.secrets", {"meal": {"supabase_url": "https://" + "a" * 20 + ".supabase.co",
                                                "publishable_key": "sb_secret_" + "x" * 30}}):
        assert not public_settings()["auth_ready"]
    # All parts are synthetic. Disabling TLS must be rejected before making a connection.
    tls_disabled = urlunsplit(("mongodb+srv", "sample:sample@demo.mongodb.net", "/", "tls=false", ""))
    for uri in ["mongodb://localhost", tls_disabled]:
        with pytest.raises(StorageError):
            atlas_client(uri)


def test_live_upload_shows_only_dated_make_balance_and_uses_provider_limit():
    current = member()
    balance = MakeSnapshot.from_payload({"checked_on": "2027-01-06", "resets_on": "2027-01-18", "credits": 400})
    with patch("accounts.public_settings", return_value={"auth_ready": True, "live_enabled": True}), \
         patch("google_auth.google_entry", side_effect=lambda settings, code: current if code else None), \
         patch("accounts.active_session", return_value=current), \
         patch("public_storage.PersonalStore.read", return_value=[]), \
         patch("public_storage.PersonalStore.behavior_rows", return_value=[]), \
         patch("line_settings.read_make_balance", return_value=balance), \
         patch("journal_ui.today_bangkok", return_value=date(2027, 1, 7)) as today, \
         patch("public_storage.atlas_client") as atlas, \
         patch("journal_ui.analyze", return_value=sample_result()) as analyze:
        app = AppTest.from_file(str(ROOT / "app.py")).run()
        button(app, "เปิดสมุดมื้ออาหารส่วนตัว").click().run()
        app.query_params["code"] = "one-time-test-code"
        app.run()
        button(app, "บันทึกมื้ออาหาร").click().run()
        status, = (item.value for item in app.info if "Make Free" in item.value)
        assert "400.00 จาก 1,000 เครดิต" in status and "06/01/2027" in status
        assert not any("LINE OA" in item.value or "โควตาวิเคราะห์รูป" in item.value for item in [*app.info, *app.markdown])
        button(app, "ใช้ภาพแอปเปิลตัวอย่าง").click().run()
        assert button(app, "ส่งรูปให้ Make วิเคราะห์").proto.disabled
        analyze.assert_not_called()

        today.return_value = date(2027, 1, 18)
        app.checkbox[0].check().run()
        assert not any("Make Free" in item.value for item in app.info)
        assert not button(app, "ส่งรูปให้ Make วิเคราะห์").proto.disabled
        button(app, "ส่งรูปให้ Make วิเคราะห์").click().run()
        assert not app.exception
        assert button(app, "ยืนยันและบันทึกมื้อนี้")
        atlas.assert_not_called()
        analyze.assert_called_once()


@pytest.mark.parametrize("source, widget", [
    ("ถ่ายรูปจากกล้อง", "camera_input"),
    ("อัปโหลดจากอัลบั้ม", "file_uploader"),
])
def test_live_photo_source_uses_the_shared_analysis_flow(source, widget):
    current = member()
    settings = {"auth_ready": True, "live_enabled": True}
    image = BytesIO()
    Image.new("RGB", (32, 32), "orange").save(image, format="JPEG")
    photo = Mock(file_id="selected-meal")
    photo.getvalue.return_value = image.getvalue()
    with patch("accounts.public_settings", return_value=settings), \
         patch("google_auth.google_entry", side_effect=lambda settings, code: current if code else None), \
         patch("accounts.active_session", return_value=current), \
         patch("public_storage.PersonalStore.read", return_value=[]), \
         patch("public_storage.PersonalStore.behavior_rows", return_value=[]), \
         patch(f"journal_ui.st.{widget}", return_value=None) as choose, \
         patch("journal_ui.analyze", return_value=sample_result()) as analyze:
        app = AppTest.from_file(str(ROOT / "app.py")).run()
        button(app, "เปิดสมุดมื้ออาหารส่วนตัว").click().run()
        app.query_params["code"] = "one-time-test-code"
        app.run()
        button(app, "บันทึกมื้ออาหาร").click().run()
        picker = app.radio(key=f"photo_source_{current.user_id}_0")
        assert picker.value == "อัปโหลดจากอัลบั้ม"
        if widget == "camera_input":
            button(app, "ใช้ภาพแอปเปิลตัวอย่าง").click().run()
            choose.assert_not_called()
            app.radio(key=picker.key).set_value(source).run()
            assert not any(b.label == "ส่งรูปให้ Make วิเคราะห์" for b in app.button)
        assert choose.called

        choose.return_value = photo
        app.run()
        assert not app.exception
        assert len(app.checkbox) == 1
        consent = app.checkbox[0]
        assert not consent.value
        assert "ส่งรูปอาหาร" in consent.label and "Make และ Gemini" in consent.label
        assert "อายุ" not in consent.label and "18" not in consent.label
        assert button(app, "ส่งรูปให้ Make วิเคราะห์").proto.disabled
        analyze.assert_not_called()
        consent.check().run()
        assert not button(app, "ส่งรูปให้ Make วิเคราะห์").proto.disabled

        replacement = BytesIO()
        Image.new("RGB", (32, 32), "green").save(replacement, format="JPEG")
        choose.return_value = Mock(file_id="another-meal")
        choose.return_value.getvalue.return_value = replacement.getvalue()
        app.run()
        assert len(app.checkbox) == 1 and not app.checkbox[0].value
        assert button(app, "ส่งรูปให้ Make วิเคราะห์").proto.disabled
        analyze.assert_not_called()
        app.checkbox[0].check().run()
        button(app, "ส่งรูปให้ Make วิเคราะห์").click().run()
        assert not app.exception
        analyze.assert_called_once_with(prepare_image(replacement.getvalue()), settings)


def test_public_login_demo_and_logout_clear_private_outputs():
    current = member()
    with patch("accounts.public_settings", return_value={"auth_ready": True, "live_enabled": False}), \
         patch("google_auth.google_entry", side_effect=lambda settings, code: current if code else None) as google, \
         patch("accounts.active_session", return_value=current), patch("accounts.sign_out") as signout, \
         patch("public_storage.PersonalStore.behavior_rows", return_value=[]) as history, \
         patch("public_storage.PersonalStore.read", return_value=[]) as read:
        a = AppTest.from_file(str(ROOT / "app.py")).run()
        assert not a.exception
        assert any("710" in t.proto.body for t in a.get("html"))
        button(a, "เปิดสมุดมื้ออาหารส่วนตัว").click().run()
        assert not a.exception and google.called
        read.assert_not_called()
        history.assert_not_called()
        a.query_params["code"] = "one-time-test-code"
        a.run()
        assert not a.exception and a.session_state["member"].user_id == current.user_id
        assert read.called
        assert history.called
        a.session_state["draft_" + current.user_id] = {"private": True}
        button(a, "ออกจากระบบ / Sign out").click().run()
        assert not a.exception and "member" not in a.session_state
        assert "draft_" + current.user_id not in a.session_state
        assert a.session_state["live_days"] == {}
        signout.assert_called_once()


def test_display_name_can_be_set_after_login_and_edited():
    current = member()
    user = {"id": current.user_id, "email": current.email, "email_confirmed_at": "confirmed",
            "user_metadata": {"full_name": "Name from Google"}}
    saved_names = []

    def account_api(settings, method, route, *, token, body=None):
        assert route == "user" and token == current.access
        if method == "PUT":
            name = body["data"][DISPLAY_NAME_KEY]
            saved_names.append(name)
            user["user_metadata"][DISPLAY_NAME_KEY] = name
        return user

    with patch("accounts.public_settings", return_value={"auth_ready": True, "live_enabled": False}), \
         patch("accounts._auth", side_effect=account_api), \
         patch("google_auth.google_entry", side_effect=lambda settings, code: current if code else None), \
         patch("public_storage.PersonalStore.behavior_rows", return_value=[]), \
         patch("public_storage.PersonalStore.read", return_value=[]):
        app = AppTest.from_file(str(ROOT / "app.py")).run()
        assert not app.text_input
        button(app, "เปิดสมุดมื้ออาหารส่วนตัว").click().run()
        app.query_params["code"] = "one-time-test-code"
        app.run()
        assert not app.exception
        assert app.text_input[0].value == ""
        button(app, "บันทึกชื่อ").click().run()
        assert app.error and not saved_names

        app.text_input[0].set_value("  นักชิม  ใจดี  ")
        button(app, "บันทึกชื่อ").click().run()
        assert not app.exception
        assert any(t.value == "ผู้ใช้ · นักชิม ใจดี" for t in app.text)
        assert app.session_state.member.user_id == current.user_id
        assert active_session({}, current).display_name == "นักชิม ใจดี"

        app.text_input[0].set_value("เพื่อน Garden")
        button(app, "บันทึกชื่อ").click().run()
        assert not app.exception
        assert any(t.value == "ผู้ใช้ · เพื่อน Garden" for t in app.text)
        assert saved_names == ["นักชิม ใจดี", "เพื่อน Garden"]
        assert user["user_metadata"]["full_name"] == "Name from Google"

        button(app, "บันทึกมื้ออาหาร").click().run()
        assert any(t.value == "ผู้ใช้ · เพื่อน Garden" for t in app.text)


def test_browser_record_keeps_encrypted_tokens_and_revokes_by_digest():
    settings = {"supabase_url": "https://example.invalid"}
    current = replace(member(), access="private-access-value", refresh="private-refresh-value")
    records = Mock()
    with patch("browser_session._records", return_value=nullcontext(records)), \
         patch("browser_session.active_session", return_value=current) as verify:
        marker = remembered.remember_browser(settings, current)
        doc = records.insert_one.call_args.args[0]
        assert marker != doc["_id"]
        assert marker.encode() not in doc["payload"]
        assert current.access.encode() not in doc["payload"]
        assert current.refresh.encode() not in doc["payload"]
        assert timedelta(days=6, hours=23) < doc["expires_at"] - datetime.now(UTC) <= timedelta(days=7)
        records.create_index.assert_called_once_with("expires_at", expireAfterSeconds=0)
        records.find_one.return_value = doc
        assert remembered.restore_browser(settings, marker) == current
        query = records.find_one.call_args.args[0]
        assert query["_id"] == doc["_id"] and "$gt" in query["expires_at"]
        verify.assert_called_once_with(settings, current)

        changed = bytes([doc["payload"][0] ^ 1]) + doc["payload"][1:]
        records.find_one.return_value = {**doc, "payload": changed}
        with pytest.raises(SessionEnded):
            remembered.restore_browser(settings, marker)
        records.find_one.return_value = None
        with pytest.raises(SessionEnded):
            remembered.restore_browser(settings, marker)
        remembered.forget_browser(settings, marker)
        records.delete_one.assert_called_once_with({"_id": doc["_id"]})


def test_browser_refresh_uses_locked_record_without_reviving_revoked_session():
    settings = {"supabase_url": "https://example.invalid"}
    expired = replace(member(), expires_at=0)
    fresh = replace(expired, access="new-access", refresh="new-refresh", expires_at=time.time() + 1800)
    records = Mock()
    with patch("browser_session._records", return_value=nullcontext(records)), \
         patch("browser_session.active_session", return_value=fresh) as refresh:
        marker = remembered.remember_browser(settings, expired)
        doc = records.insert_one.call_args.args[0]
        records.find_one.return_value = doc
        records.update_one.side_effect = [Mock(matched_count=1), Mock(matched_count=0), Mock()]
        with pytest.raises(SessionEnded):
            remembered.restore_browser(settings, marker)
        refresh.assert_called_once_with(settings, expired)
        lock, save, unlock = records.update_one.call_args_list
        assert lock.args[0]["payload"] == doc["payload"]
        assert save.args[0]["lease"] == lock.args[1]["$set"]["lease"]
        assert save.args[0]["_id"] == unlock.args[0]["_id"] == doc["_id"]
        assert not save.kwargs.get("upsert")


def test_browser_sign_in_survives_new_session_and_sign_out_clears_all_tabs():
    current = replace(member(), display_name="Basil")
    settings = {"auth_ready": True, "atlas_uri": "test", "live_enabled": False}
    stored = ""

    def sync(settings, command):
        nonlocal stored
        if command:
            stored = command["marker"] if command["op"] == "save" else ""
        return {"marker": stored, "receipt": command["id"] if command else "", "ok": True}

    with patch("accounts.public_settings", return_value=settings), \
         patch("accounts.sign_out") as signout, \
         patch("google_auth.google_entry", side_effect=lambda settings, code: current if code else None) as google, \
         patch("browser_session.browser_sync", side_effect=sync), \
         patch("browser_session.remember_browser", return_value="browser-proof") as remember, \
         patch("browser_session.restore_browser", return_value=current) as restore, \
         patch("browser_session.forget_browser") as forget, \
         patch("public_storage.PersonalStore.behavior_rows", return_value=[]), \
         patch("public_storage.PersonalStore.read", return_value=[]):
        first = AppTest.from_file(str(ROOT / "app.py")).run()
        first.query_params["code"] = "one-time-test-code"
        first.run()
        assert not first.exception and stored == "browser-proof"
        remember.assert_called_once_with(settings, current)
        google.reset_mock()

        reopened = AppTest.from_file(str(ROOT / "app.py")).run()
        assert not reopened.exception
        assert any(t.value == "ผู้ใช้ · Basil" for t in reopened.text)
        google.assert_not_called()
        restore.assert_called_with(settings, stored)

        button(reopened, "ออกจากระบบ / Sign out").click().run()
        assert not reopened.exception and stored == ""
        assert not any(t.value == "ผู้ใช้ · Basil" for t in reopened.text)
        forget.assert_called_once_with(settings, "browser-proof")
        signout.assert_called_once_with(settings, current)
        first.run()
        assert not any(t.value == "ผู้ใช้ · Basil" for t in first.text)
        again = AppTest.from_file(str(ROOT / "app.py")).run()
        assert button(again, "เปิดสมุดมื้ออาหารส่วนตัว")


def test_demo_apple_portion_and_save():
    a = AppTest.from_file(str(ROOT / "app.py")).run()
    button(a, "บันทึกมื้ออาหาร").click().run()
    button(a, "ใช้ภาพแอปเปิลตัวอย่าง").click().run()
    button(a, "ดูผลตัวอย่าง").click().run()
    a.slider[0].set_value(50)
    button(a, "ยืนยันและบันทึกมื้อนี้").click().run()
    assert not a.exception
    amounts = list(a.session_state["demo_meals"].values())
    assert len(amounts) == 1 and amounts[0]["total_calories"] == 26.0


def test_missing_meal_date_keeps_form_available_to_save_once():
    app = AppTest.from_file(str(ROOT / "app.py")).run()
    button(app, "บันทึกมื้ออาหาร").click().run()
    button(app, "ใช้ภาพแอปเปิลตัวอย่าง").click().run()
    button(app, "ดูผลตัวอย่าง").click().run()
    day = app.date_input[0].value - timedelta(days=1)
    app.date_input[0].set_value(None)
    with patch("journal_ui.estimate") as estimate_meal:
        button(app, "ยืนยันและบันทึกมื้อนี้").click().run()
        estimate_meal.assert_not_called()
    assert not app.exception and not app.session_state["demo_meals"]
    assert any(error.value == "กรุณาเลือกวันที่กินก่อนบันทึก" for error in app.error)
    app.date_input[0].set_value(day)
    button(app, "ยืนยันและบันทึกมื้อนี้").click().run()
    assert not app.exception
    assert [meal["meal_date"] for meal in app.session_state["demo_meals"].values()] == [day.isoformat()]


@pytest.mark.parametrize("selected", [date(2000, 2, 1), date(1999, 12, 31), date(1989, 12, 31)])
def test_review_and_overview_support_the_same_date_range(selected):
    app = AppTest.from_file(str(ROOT / "app.py")).run()
    prefs = app.session_state["journal_prefs_demo-user"]
    prefs["day"] = selected
    app.session_state["journal_prefs_demo-user"] = prefs
    button(app, "บันทึกมื้ออาหาร").click().run()
    button(app, "ใช้ภาพแอปเปิลตัวอย่าง").click().run()
    button(app, "ดูผลตัวอย่าง").click().run()
    picker = app.date_input[0]
    earliest = min(date(1990, 1, 1), selected).strftime("%Y/%m/%d")
    assert picker.value == selected and picker.proto.min == earliest
    button(app, "ยืนยันและบันทึกมื้อนี้").click().run()
    button(app, "ดูสรุปของวันที่บันทึก").click().run()
    assert not app.exception
    picker = app.date_input(key="day_demo-user")
    assert picker.value == selected and picker.proto.min == earliest


def test_browser_handoff_link_opens_login_without_changing_oauth_callback():
    with patch("accounts.public_settings", return_value={"auth_ready": True}), \
         patch("google_auth.google_entry", return_value=None) as google:
        app = AppTest.from_file(str(ROOT / "app.py"))
        app.query_params["signin"] = "1"
        app.run()
        assert not app.exception
        assert app.session_state.journal_mode == "เชื่อมต่อจริง"
        assert "signin" not in app.query_params
        google.assert_called_once_with({"auth_ready": True}, None)


def test_google_pkce_exchange_requires_browser_proof():
    from accounts import AccountError
    from google_auth import exchange
    with patch("google_auth._auth") as auth:
        with pytest.raises(AccountError):
            exchange({}, "dummy-authorization-code", "expired")
        auth.assert_not_called()
    with patch("google_auth._auth", return_value={"ok": True}) as auth, patch("google_auth._session", return_value="member"):
        proof = "v" * 64
        assert exchange({}, "dummy-authorization-code", proof) == "member"
        assert auth.call_args.kwargs == {"params": {"grant_type": "pkce"},
                                         "body": {"auth_code": "dummy-authorization-code", "code_verifier": proof}}


def test_meal_photo_adds_to_existing_owner_meal_and_is_idempotent():
    from journal_ui import meal_photo
    from meal_store import _summary
    from nutrition import prepare_image
    owner = str(uuid4())
    meal = banana(owner)
    summary = _summary(meal)
    row = {**summary, "mongo_detail_id": summary["id"]}
    document = {"_id": summary["id"], "summary": summary, "details": {"ingredients": meal["ingredients"]}}
    photo = meal_photo(prepare_image((ROOT / "assets/banana.jpg").read_bytes()))
    client = MagicMock()
    client.__enter__.return_value = client
    collection = client.__getitem__.return_value.meal_details
    collection.find_one.side_effect = lambda query: document.copy() if query["summary.user_id"] == owner else None

    def update(query, update):
        assert query["summary.user_id"] == owner
        if "photo_jpeg" not in document["details"]:
            document["details"]["photo_jpeg"] = update["$set"]["details.photo_jpeg"]
    collection.update_one.side_effect = update
    with patch("meal_store._request", return_value=[row]):
        assert attach_photo(meal["id"], owner, photo, lambda: ("endpoint", {}, client), "test")["photo_jpeg"] == photo
        assert attach_photo(meal["id"], owner, photo, lambda: ("endpoint", {}, client), "test")["photo_jpeg"] == photo
        assert document["summary"] == summary
        with pytest.raises(StorageError):
            attach_photo(meal["id"], str(uuid4()), photo, lambda: ("endpoint", {}, client), "test")


def test_meal_photo_rejects_invalid_data_before_connecting():
    conn = Mock()
    with pytest.raises(StorageError):
        attach_photo(str(uuid4()), str(uuid4()), "not an image", conn, "test")
    conn.assert_not_called()


def test_photo_is_saved_with_meal_details():
    from journal_ui import meal_photo
    from nutrition import prepare_image
    owner = str(uuid4())
    meal = banana(owner)
    meal["photo_jpeg"] = meal_photo(prepare_image((ROOT / "assets/banana.jpg").read_bytes()))
    client = MagicMock()
    client.__enter__.return_value = client
    collection = client.__getitem__.return_value.meal_details
    saved = {}
    collection.insert_one.side_effect = lambda doc: saved.update(doc)
    collection.find_one.side_effect = lambda query: saved

    def request(method, endpoint, headers, **kwargs):
        if method == "POST":
            saved["row"] = kwargs["json"]
            return None
        return [saved["row"]]

    def find_one(query):
        return {k: v for k, v in saved.items() if k != "row"}
    collection.find_one.side_effect = find_one
    with patch("meal_store._request", side_effect=request):
        result = save_record(meal, owner, lambda: ("endpoint", {}, client), "test")
    assert result["photo_jpeg"] == meal["photo_jpeg"]


def test_legacy_meal_offers_photo_attachment_on_dashboard():
    current = member()
    saved = banana(current.user_id)
    with patch("accounts.public_settings", return_value={"auth_ready": True, "live_enabled": False}), \
         patch("google_auth.google_entry", side_effect=lambda settings, code: current if code else None), \
         patch("accounts.active_session", return_value=current), \
         patch("public_storage.PersonalStore.behavior_rows", return_value=[saved]), \
         patch("public_storage.PersonalStore.read", return_value=[saved]):
        app = AppTest.from_file(str(ROOT / "app.py")).run()
        button(app, "เปิดสมุดมื้ออาหารส่วนตัว").click().run()
        app.query_params["code"] = "one-time-test-code"
        app.run()
        assert not app.exception
        assert any(exp.label == "เพิ่มรูปให้มื้อที่บันทึกแล้ว" for exp in app.expander)
        assert any(select.label == "เลือกมื้ออาหาร" for select in app.selectbox)


def test_saved_meal_photo_appears_in_dashboard():
    from journal_ui import meal_photo
    from nutrition import prepare_image
    current = member()
    saved_meal = banana(current.user_id)
    saved_meal["photo_jpeg"] = meal_photo(prepare_image((ROOT / "assets/banana.jpg").read_bytes()))
    with patch("accounts.public_settings", return_value={"auth_ready": True, "live_enabled": False}), \
         patch("google_auth.google_entry", side_effect=lambda settings, code: current if code else None), \
         patch("accounts.active_session", return_value=current), \
         patch("public_storage.PersonalStore.behavior_rows", return_value=[saved_meal]), \
         patch("public_storage.PersonalStore.read", return_value=[saved_meal]):
        app = AppTest.from_file(str(ROOT / "app.py")).run()
        button(app, "เปิดสมุดมื้ออาหารส่วนตัว").click().run()
        app.query_params["code"] = "one-time-test-code"
        app.run()
        assert not app.exception
        assert any('class="gj-thumb" alt="รูปอาหาร" src="data:image/jpeg;base64,' in item.proto.body
                   for item in app.get("html"))
