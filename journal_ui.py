"""Meal Logger meal journal and its offline demonstration."""
import base64
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from html import escape
from pathlib import Path
from typing import Callable
from uuid import uuid4
from zoneinfo import ZoneInfo

import streamlit as st
from PIL import Image

import garden
from diary import example_meals, recommendation_picture, show_meals
from meal_insights import show_behavior, show_favorites, show_week
from meal_store import StorageError, top_menus
from next_meal import recommend_meals
from nutrition import ImageInputError, NutritionReferenceError, analyze, estimate, prepare_image, sample_result
from public_storage import MonthlyQuota, MonthlyQuotaExceeded
from quota_budget import LINE_AI_RESERVE, MAKE_FREE_CREDITS


@dataclass(repr=False)
class JournalAccount:
    user_id: str
    settings: dict
    save: Callable
    read: Callable
    reserve: Callable
    add_photo: Callable | None = None
    monthly_quota: Callable[[], MonthlyQuota] | None = None
    display_name: str = ""
    edit_profile: Callable[[str], None] | None = None
    logout: Callable[[], None] | None = None
    weekly_rows: Callable | None = None
    favorite_menus: Callable | None = None
    behavior_rows: Callable | None = None
    recommendation_rows: Callable | None = None
    recommendation_photos: Callable | None = None
    line_page: Callable[[], None] | None = None
    quota_info: Callable | None = None


def escape_markdown(value):
    return re.sub(r"([\\`*_{}\[\]()<>#!|~])", r"\\\1", str(value))


ROOT = Path(__file__).resolve().parent
SAMPLE = ROOT / "assets" / "apple.png"


def meal_photo(jpeg):
    """Create a bounded thumbnail for the owner's private meal history."""
    with Image.open(io.BytesIO(jpeg)) as image:
        image.thumbnail((512, 512))
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=75, optimize=True)
    return base64.b64encode(output.getvalue()).decode("ascii")


def today_bangkok():
    return datetime.now(ZoneInfo("Asia/Bangkok")).date()


def earliest_diary_day(selected):
    # The old form allowed ten years before the earliest dashboard date (2000-01-01).
    return min(date(1990, 1, 1), selected)


MEAL_TYPES = ["มื้อเช้า", "มื้อกลางวัน", "มื้อเย็น", "ของว่าง"]
NUTRIENTS = [
    ("total_calories", "พลังงาน", "kcal", 2000),
    ("protein_g", "โปรตีน", "g", 75),
    ("carbs_g", "คาร์โบไฮเดรต", "g", 250),
    ("fat_g", "ไขมัน", "g", 65),
]


def selected_photo(demo, scope, state):
    album = "อัปโหลดจากอัลบั้ม"
    camera = "ถ่ายรูปจากกล้อง"
    source = st.radio(
        "เลือกรูปอาหารจาก", [album, camera],
        horizontal=True, key=f"photo_source_{scope}",
    )
    if source != state.get("photo_source"):
        state.update(photo_source=source, sample_selected=False, ignored_upload=None)
    if source == camera:
        st.caption("อนุญาตให้เบราว์เซอร์ใช้กล้องเมื่อมีข้อความถาม หากเปิดกล้องไม่ได้ ให้เลือกอัปโหลดจากอัลบั้ม")
        upload = st.camera_input("ถ่ายรูปอาหาร", key=f"camera_{scope}")
    else:
        upload = st.file_uploader(
            "อัปโหลดรูปอาหาร", type=["jpg", "jpeg", "png"],
            help="เลือกรูป JPG หรือ PNG ขนาดไม่เกิน 8 MB และความละเอียดไม่เกิน 20 ล้านพิกเซล", key=f"photo_{scope}",
        )
    if st.button("ใช้ภาพแอปเปิลตัวอย่าง", key=f"sample_{scope}", disabled=not SAMPLE.is_file()):
        state["sample_selected"] = True
        state["ignored_upload"] = upload.file_id if upload else None
    if upload is not None and upload.file_id != state.get("ignored_upload"):
        raw = upload.getvalue()
        is_sample = SAMPLE.is_file() and raw == SAMPLE.read_bytes()
    elif state.get("sample_selected") and SAMPLE.is_file():
        raw, is_sample = SAMPLE.read_bytes(), True
    else:
        return None
    try:
        jpeg = prepare_image(raw)
    except ImageInputError as error:
        st.error(str(error))
        return None
    except (ValueError, OSError):
        st.error("เปิดภาพนี้ไม่ได้ กรุณาเลือกรูป JPG หรือ PNG ที่อ่านได้")
        return None
    if is_sample:
        st.image(jpeg, width=300)
    else:
        encoded = base64.b64encode(jpeg).decode("ascii")
        st.html(f'<img alt="รูปมื้ออาหารที่เลือก" style="max-width:100%;width:300px;height:auto" src="data:image/jpeg;base64,{encoded}">')
    if is_sample:
        st.caption("ภาพแอปเปิลตัวอย่างสร้างด้วย AI")
    if demo and not is_sample:
        st.info("โหมดสาธิตใช้ภาพแอปเปิลตัวอย่าง ส่วนการวิเคราะห์รูปของคุณใช้ได้ในโหมดเชื่อมต่อจริง")
        return None
    return jpeg


def show_monthly_quota(panel, quota):
    summary = (
        f"**โควตาวิเคราะห์รูปฟรีเดือนนี้ของทั้งแอป** · "
        f"ใช้ไป **{quota.used:,} จาก {quota.limit:,} ครั้ง** · เหลือ **{quota.remaining:,} ครั้ง**"
    )
    if quota.remaining == 0:
        panel.warning(summary + f"\n\nโควตาวิเคราะห์รูปรายเดือนของ {garden.APP_NAME} หมดแล้ว "
                      "คุณยังบันทึกมื้อที่วิเคราะห์แล้วและเปิดประวัติมื้ออาหารได้")
    else:
        panel.info(summary)


def record_meal(demo, user_id, state, account):
    scope = f"{user_id}_{state.setdefault('generation', 0)}"
    st.subheader("บันทึกมื้ออาหาร")
    if state.get("pending"):
        st.warning("มื้อนี้รอยืนยันการบันทึก กดอีกครั้งเพื่อใช้ข้อมูลและรหัสมื้อเดิม")
        if st.button("ลองบันทึกมื้อเดิมอีกครั้ง", key=f"retry_{scope}", type="primary"):
            persist(demo, state, account)
        return
    if state.get("saved"):
        saved = state["saved"]
        st.success(f"บันทึก {escape_markdown(saved['menu_name'])} แล้ว · ประมาณ {saved['total_calories']:,.0f} kcal")
        if not demo:
            st.caption("ตรวจพบยอดสรุปใน Supabase และรายละเอียดใน MongoDB แล้ว")
        st.button("ดูสรุปของวันที่บันทึก", type="primary", on_click=open_diary,
                  args=(user_id, saved["meal_date"]), key=f"view_{scope}")
        if st.button("เริ่มบันทึกมื้อใหม่", key=f"again_{scope}"):
            open_record(user_id)
            st.rerun()
        return
    left, right = st.columns([4, 6], gap="large")
    with left:
        jpeg = selected_photo(demo, scope, state)
    with right:
        st.markdown("#### ตรวจรูปอาหาร")
        quota_panel = None
        quota = None
        if not demo:
            st.caption("เมื่อกดวิเคราะห์ รูปที่ลดขนาดแล้วจะถูกส่งไปยัง Make และผู้ให้บริการ Vision AI และรูปย่อจะเก็บในประวัติมื้อส่วนตัว")
            if account.settings.get("live_enabled") and account.monthly_quota is not None:
                quota_panel = st.empty()
                st.caption(
                    f"โควตารูปใช้ร่วมกันทุกบัญชีและเริ่มใหม่วันที่ 1 ของเดือน (เวลาไทย) "
                    f"เผื่องบ Make ไว้ {LINE_AI_RESERVE:,} เครดิตสำหรับ AI สรุปทาง LINE"
                )
                make, line_quota = account.quota_info() if account.quota_info else (None, None)
                if make and make.checked_on <= today_bangkok() < make.resets_on:
                    st.markdown(
                        f"**Make Free** · เหลือ **{make.credits:,.2f} / {MAKE_FREE_CREDITS:,} เครดิต** "
                        f"ตามยอดที่ตรวจเมื่อ {make.checked_on:%d/%m/%Y}"
                    )
                else:
                    st.caption("เครดิต Make Free คงเหลือดูได้ในหน้า Organization ของ Make")
                if line_quota:
                    st.markdown(
                        f"**LINE OA ฟรี** · เหลือ **{line_quota['remaining']:,} / {line_quota['limit']:,} ข้อความ** ในเดือนนี้"
                    )
                elif account.quota_info:
                    st.caption("LINE OA · ยังตรวจยอดข้อความคงเหลือไม่ได้")
                try:
                    quota = account.monthly_quota()
                except StorageError as error:
                    quota_panel.warning(str(error))
                else:
                    show_monthly_quota(quota_panel, quota)
                if quota is None or quota.remaining == 0:
                    st.button("ตรวจโควตาอีกครั้ง", key=f"quota_refresh_{scope}")
        if jpeg is None:
            st.info("เลือกรูปก่อน เพื่อดูรายการอาหารและปรับปริมาณที่กิน")
            return
        photo_hash = hashlib.sha256(jpeg).hexdigest()
        if state.get("hash") != photo_hash:
            state.pop("analysis", None)
            state.update(hash=photo_hash, meal_id=str(uuid4()))
        if "analysis" not in state:
            if not demo and not account.settings.get("live_enabled"):
                st.warning("ยังไม่ได้เปิดการวิเคราะห์ภาพในโควตาฟรี คุณยังเปิดประวัติที่เคยบันทึกได้")
                return
            label = "ดูผลตัวอย่าง" if demo else "ส่งรูปให้ Make วิเคราะห์"
            consent = True
            if not demo:
                consent_key = f"consent_{scope}_{photo_hash}"
                if account.settings.get("auth_ready"):
                    st.caption("เมื่อส่งรูป คุณยืนยันว่ามีอายุ 18 ปีขึ้นไปและใช้งานจากประเทศไทยตามเงื่อนไขของช่วงทดลอง")
                    # ขอความยินยอมตามข้อความใหม่ แม้ผู้ใช้จะเปิดรูปนี้ค้างไว้ก่อนอัปเดต
                    consent_key = f"pilot_consent_{scope}_{photo_hash}"
                consent = st.checkbox(
                    "ฉันยินยอมส่งรูปอาหารจานนี้ให้ Make และ Gemini เพื่อประมาณรายการวัตถุดิบ",
                    key=consent_key,
                    help="ใช้รูปที่มีแต่อาหาร งดส่งใบหน้า ชื่อ หรือข้อมูลสุขภาพส่วนตัว ผู้ให้บริการ Gemini Free อาจตรวจรูปและใช้ปรับปรุงบริการ",
                )
            has_quota = quota_panel is None or (quota is not None and quota.remaining > 0)
            if st.button(label, key=f"analyze_{scope}", type="primary", disabled=not (consent and has_quota)):
                try:
                    with st.spinner("กำลังอ่านรายการอาหารจากรูป…"):
                        if demo:
                            state["analysis"] = sample_result()
                        else:
                            reserved = account.reserve()
                            if quota_panel is not None:
                                show_monthly_quota(quota_panel, reserved)
                            state["analysis"] = analyze(jpeg, account.settings)
                except MonthlyQuotaExceeded:
                    # อ่านยอดล่าสุดเมื่อผู้ใช้อื่นส่งรูปตัดหน้า
                    st.rerun()
                except StorageError as error:
                    st.error(str(error))
                except Exception:
                    st.error("ยังไม่ได้ผลวิเคราะห์ กรุณาตรวจการเชื่อมต่อ Make และประวัติการทำงานก่อนลองอีกครั้ง")
            if "analysis" not in state:
                return
        analysis = state["analysis"]
        st.html(f"<h4>{escape(analysis['menu_name'])}</h4>")
        st.caption("ตรวจน้ำหนักของวัตถุดิบทั้งจาน แล้วเลือกสัดส่วนที่คุณกินจริง")
        meal_id = state["meal_id"]
        with st.form(f"review_{meal_id}"):
            meal_type = st.selectbox("ประเภทมื้อ", MEAL_TYPES, index=3)
            selected_day = preferences(user_id)["day"]
            meal_date = st.date_input("วันที่กิน", value=selected_day,
                                      min_value=earliest_diary_day(selected_day), max_value=today_bangkok())
            ingredients = []
            for index, ingredient in enumerate(analysis["ingredients"]):
                grams = st.number_input(
                    f"{escape_markdown(ingredient['item'])} (กรัม)", min_value=0.0, max_value=10000.0,
                    value=float(ingredient["grams"]), step=1.0, key=f"{meal_id}_g{index}",
                )
                ingredients.append({**ingredient, "grams": grams})
            portion = st.slider("ปริมาณที่กินจากจานนี้ (%)", 1, 100, 100)
            submitted = st.form_submit_button("ยืนยันและบันทึกมื้อนี้", type="primary")
        if submitted:
            if meal_date is None:
                st.error("กรุณาเลือกวันที่กินก่อนบันทึก")
                return
            # ใช้สัดส่วนที่กินจริงกับน้ำหนักของวัตถุดิบทั้งจาน
            scaled = [{**item, "grams": round(item["grams"] * portion / 100, 2)}
                      for item in ingredients if item["grams"] > 0]
            if not scaled:
                st.error("กรุณาใส่น้ำหนักที่กินอย่างน้อยหนึ่งรายการ")
                return
            try:
                with st.spinner("กำลังคำนวณสารอาหาร…"):
                    nutrition = estimate({**analysis, "ingredients": scaled}, {} if demo else account.settings, demo=demo)
            except NutritionReferenceError as error:
                st.error(str(error))
                return
            except Exception:
                st.error("ยังคำนวณสารอาหารไม่ได้ กรุณาตรวจรายการวัตถุดิบและข้อมูล USDA")
                return
            # เก็บร่างมื้อพร้อมรหัสเดิมไว้เผื่อบันทึกซ้ำ
            state["pending"] = {**nutrition, "id": meal_id, "user_id": user_id,
                                "meal_date": meal_date.isoformat(), "meal_type": meal_type}
            if not demo:
                state["pending"]["photo_jpeg"] = meal_photo(jpeg)
            persist(demo, state, account)


def persist(demo, state, account):
    meal = state["pending"]
    if demo:
        saved = {**meal, "thumbnail": "apple.png"}
        st.session_state.demo_meals[meal["id"]] = saved
    else:
        try:
            with st.spinner("กำลังบันทึกและอ่านกลับจากฐานข้อมูล…"):
                saved = account.save(meal)
        except StorageError:
            st.error("ยังยืนยันการบันทึกทั้งสองฐานไม่ได้ ข้อมูลมื้อนี้ยังรอให้ลองบันทึกอีกครั้ง")
            return
        st.session_state.live_days.pop((account.user_id, meal["meal_date"]), None)
        st.session_state.reload_day = (account.user_id, meal["meal_date"])
    state.pop("pending")
    state["saved"] = saved
    st.rerun()


def preferences(user_id):
    # Keep the selected day and goals when Streamlit removes the overview widgets on navigation.
    return st.session_state.setdefault(f"journal_prefs_{user_id}", {
        "day": today_bangkok(),
        "goals": {field: target for field, _, _, target in NUTRIENTS},
    })


def select_day(user_id):
    chosen = st.session_state[f"day_{user_id}"]
    if chosen:
        preferences(user_id)["day"] = chosen


def set_goal(user_id, field):
    preferences(user_id)["goals"][field] = st.session_state[f"goal_{user_id}_{field}"]


def open_diary(user_id, meal_date=None):
    if meal_date is not None:
        preferences(user_id)["day"] = date.fromisoformat(meal_date)
        st.session_state.pop(f"day_{user_id}", None)
    st.session_state.journal_page = "daily"


def open_record(user_id):
    draft = st.session_state.setdefault(f"draft_{user_id}", {})
    if draft.get("saved"):
        generation = draft["generation"] + 1
        draft.clear()
        draft["generation"] = generation
    st.session_state.journal_page = "record"


def demo_history(user_id, today):
    rows = [row for row in st.session_state.demo_meals.values() if row["user_id"] == user_id]
    return rows or [{**row, "meal_date": today.isoformat()} for row in example_meals()]


def daily_dashboard(demo, user_id, account, goals, chosen):
    day = chosen.isoformat()
    today = today_bangkok()
    preview = False
    if demo:
        history = demo_history(user_id, today)
        rows = [row for row in history if row["meal_date"] == day]
        preview = chosen == today and not st.session_state.demo_meals
    else:
        cache_key = (user_id, day)
        if st.session_state.get("reload_day") == cache_key or (account.settings.get("auth_ready") and cache_key not in st.session_state.live_days):
            st.session_state.pop("reload_day", None)
            try:
                st.session_state.live_days[cache_key] = account.read(day)
            except StorageError:
                st.session_state.live_days.pop(cache_key, None)
                st.error("อ่านข้อมูลมื้อนี้ไม่ได้ กรุณาตรวจการเชื่อมต่อฐานข้อมูลแล้วลองอีกครั้ง")
                return
        if cache_key not in st.session_state.live_days:
            st.info("กดอ่านข้อมูลจากฐานข้อมูลเพื่อดูมื้อที่บันทึกจริงของวันที่เลือก")
            return
        rows = st.session_state.live_days[cache_key]
    totals = {k: sum(float(row[k]) for row in rows) for k, *_ in NUTRIENTS}
    garden.summary(totals, goals)
    if chosen == today and (demo or account.recommendation_rows):
        if st.toggle("แนะนำมื้อถัดไป", key=f"next_meal_{user_id}"):
            if demo:
                # Illustrative dashboard meals are not the visitor's saved history.
                saved = [row for row in st.session_state.demo_meals.values() if row["user_id"] == user_id]
                thumbnails = {row["id"]: row["thumbnail"] for row in saved if row.get("id") and row.get("thumbnail")}
                show_next_meals(saved, goals, today, demo_thumbnails=thumbnails)
            else:
                show_next_meals(account.recommendation_rows(today), goals, today,
                                fetch_photos=account.recommendation_photos)
    if demo or account.behavior_rows:
        with st.container(key="meal_behavior_layout"):
            meals, behavior = st.columns([1, 1.05], gap="medium")
            with meals:
                meal_list(demo, user_id, account, rows, chosen, today, preview)
            with behavior:
                # The date picker selects the diary page; rolling averages end today.
                fetch = (lambda start, end: history) if demo else account.behavior_rows
                show_behavior(fetch, today, key=f"behavior_{user_id}")
    else:
        meal_list(demo, user_id, account, rows, chosen, today, preview)


def show_next_meals(history, goals, today, *, fetch_photos=None, demo_thumbnails=None):
    try:
        options = recommend_meals(history, goals, today)
    except StorageError:
        st.warning("ยังอ่านประวัติของคุณไม่ได้ จึงแสดงไอเดียจากเมนูเริ่มต้นให้ก่อน")
        st.button("ลองอ่านประวัติอีกครั้ง", key="retry_next_meals")
        options = recommend_meals([], goals, today)
    else:
        if all(item["source"] == "starter" for item in options):
            st.caption("เริ่มจาก 3 ไอเดียนี้ เมื่อคุณบันทึกมื้ออาหารแล้ว ระบบจะเลือกจากเมนูที่เคยกินก่อน")
    photo_ids = {item["menu_name"]: item["photo_meal_ids"] for item in options if item.get("photo_meal_ids")}
    photos = {}
    if fetch_photos and photo_ids:
        try:
            photos = fetch_photos(photo_ids)
        except StorageError:
            st.caption("โหลดรูปจากบันทึกไม่ได้ในขณะนี้")
    cards = []
    for item in options:
        starter = item["source"] == "starter"
        badge = "ไอเดียให้ลอง" if starter else "เคยบันทึก"
        css = "next-meal-source is-starter" if starter else "next-meal-source"
        calories = item["total_calories"]
        serving = escape(item["portion"])
        if calories is not None:
            serving += f" · ประมาณ {calories:,.0f} kcal"
        name = item["menu_name"]
        demo_filename = None
        if demo_thumbnails:
            demo_filename = next((demo_thumbnails[mid] for mid in photo_ids.get(name, ()) if mid in demo_thumbnails), None)
        picture = recommendation_picture(name, saved_jpeg=photos.get(name), demo_filename=demo_filename)
        cards.append(
            f'<article class="next-meal-option">{picture}<span class="{css}">{badge}</span>'
            f'<h4>{escape(item["menu_name"])}</h4><p class="next-meal-portion">{serving}</p>'
            f'<p class="next-meal-reason">{escape(item["reason"])}</p></article>'
        )
    st.html('<div class="next-meal-grid" role="region" aria-label="สามเมนูสำหรับมื้อถัดไป" lang="th">'
            + "".join(cards) + "</div>")


def meal_list(demo, user_id, account, rows, chosen, today, preview):
    garden.meal_heading(chosen, today)
    if rows:
        show_meals(rows, demo=demo)
        missing_photos = [row for row in rows if not row.get("photo_jpeg")]
        if not demo and account.add_photo and missing_photos:
            with st.expander("เพิ่มรูปให้มื้อที่บันทึกแล้ว"):
                selected = st.selectbox("เลือกมื้ออาหาร", missing_photos,
                                        format_func=lambda row: f"{row['meal_type']} · {row['menu_name']}")
                upload = st.file_uploader("เลือกรูปอาหารของมื้อนี้", type=["jpg", "jpeg", "png"],
                                          help="เลือกรูป JPG หรือ PNG ขนาดไม่เกิน 8 MB และความละเอียดไม่เกิน 20 ล้านพิกเซล", key=f"existing_photo_{selected['id']}")
                if upload and st.button("บันทึกรูปมื้อนี้", key=f"save_photo_{selected['id']}"):
                    try:
                        photo = meal_photo(prepare_image(upload.getvalue()))
                        account.add_photo(selected["id"], photo)
                        st.session_state.reload_day = (user_id, chosen.isoformat())
                        st.rerun()
                    except (StorageError, ValueError, OSError) as error:
                        st.error(str(error) if isinstance(error, (StorageError, ImageInputError)) else "เปิดรูปอาหารไม่ได้ กรุณาเลือกรูปใหม่")
    else:
        st.info("ยังไม่มีมื้ออาหารในวันที่เลือก กด “บันทึกมื้ออาหาร” เพื่อเพิ่มมื้อแรก")
    if preview:
        st.caption("สองมื้อนี้เป็นตัวอย่าง เมื่อคุณบันทึกมื้อแรก หน้านี้จะแสดงเฉพาะมื้อที่คุณทดลองบันทึก")


def account_menu(account, label, surface):
    key = "mobile_profile" if surface == "mobile" else "profile"
    with st.container(key=key), st.popover(escape_markdown(label), width="stretch"):
        if account and account.edit_profile:
            account.edit_profile(surface)
            if surface == "mobile":
                st.button("ออกจากระบบ / Sign out", key="mobile_signout", icon=":material/logout:",
                          on_click=account.logout)
        else:
            st.caption("สมุดสาธิตเก็บข้อมูลชั่วคราวในเซสชันนี้" if not account else "สมุดอาหารสำหรับแล็บบนเครื่อง")


def open_mobile_page(user_id):
    destination = st.session_state.mobile_destination
    if destination == "record":
        open_record(user_id)
    else:
        st.session_state.journal_page = destination


def insights_page(demo, user_id, account, page):
    end_day = today_bangkok()
    if demo:
        rows = demo_history(user_id, end_day)
        if not st.session_state.demo_meals:
            st.caption("แสดงมื้อตัวอย่างของวันนี้ เมื่อบันทึกมื้อแรกจะใช้ข้อมูลจากสมุดสาธิตของคุณ")
    try:
        if page == "week":
            weekly = rows if demo else account.weekly_rows(end_day)
            show_week(weekly, end_day, preferences(user_id)["goals"]["total_calories"])
        else:
            ranked = top_menus(rows) if demo else account.favorite_menus()
            show_favorites(ranked)
    except StorageError:
        st.error("โหลดประวัติมื้ออาหารไม่ได้ กรุณาลองอีกครั้ง")
        st.button("ลองโหลดใหม่", key="retry_insights")


def navigation(account, user_id):
    label = (account.display_name or ("ตั้งชื่อที่แสดง" if account.edit_profile else "สมุดบนเครื่อง")) if account else "สมุดสาธิต"
    garden.profile_initial(label)
    page = st.session_state.journal_page
    destinations = {"daily": "ภาพรวม", "record": "บันทึกมื้ออาหาร"}
    if account is None or (account.weekly_rows and account.favorite_menus):
        destinations.update(week="ย้อนหลัง 7 วัน", favorites="เมนูโปรด")
    if account and account.line_page:
        destinations["line"] = "LINE"
    with st.sidebar:
        garden.brand()
        account_menu(account, label, "desktop")
        st.button("ภาพรวม", key="nav_overview", icon=":material/home:", width="stretch",
                  type="primary" if page == "daily" else "tertiary", on_click=open_diary, args=(user_id,))
        st.button("บันทึกมื้ออาหาร", key="nav_add", icon=":material/restaurant:", width="stretch",
                  type="primary" if page == "record" else "tertiary", on_click=open_record, args=(user_id,))
        for target, icon in (("week", ":material/bar_chart:"), ("favorites", ":material/favorite:"),
                             ("line", ":material/chat_bubble:")):
            if target in destinations:
                st.button(destinations[target], key=f"nav_{target}", icon=icon, width="stretch",
                          type="primary" if page == target else "tertiary", on_click=st.session_state.update,
                          kwargs={"journal_page": target})
        if account and account.logout:
            st.button("ออกจากระบบ / Sign out", key="signout", icon=":material/logout:", width="stretch",
                      type="tertiary", on_click=account.logout)
    # มือถือใช้เมนูบัญชีด้านบน จึงเข้าถึงการแก้ชื่อและออกจากระบบได้แม้แถบข้างพับอยู่
    with st.container(key="mobile_head"):
        brand, profile = st.columns([1.2, 1], vertical_alignment="center")
        with brand:
            garden.brand()
        with profile:
            account_menu(account, label, "mobile")
        st.session_state.mobile_destination = page if page in destinations else "daily"
        st.selectbox("หน้าสมุดมื้ออาหาร", list(destinations), format_func=destinations.get,
                     key="mobile_destination", on_change=open_mobile_page, args=(user_id,))


def overview_tools(user_id, demo):
    current = preferences(user_id)
    chosen = current["day"]
    with st.container(key="page_head"):
        title, goal = st.columns([3, 1], vertical_alignment="center")
        title.title("โภชนาการวันนี้" if chosen == today_bangkok() else "โภชนาการรายวัน")
        with goal.container(key="goals"), st.popover("เป้าหมายรายวัน", icon=":material/tune:", width="stretch"):
            for field, label, unit, _ in NUTRIENTS:
                st.number_input(f"เป้าหมาย{label} ({unit})", min_value=1, value=current["goals"][field],
                                key=f"goal_{user_id}_{field}", on_change=set_goal, args=(user_id, field))
    with st.container(key="controls"):
        calendar, add, _ = st.columns([1.3, 1.15, .8])
        with calendar.container(key="date_pop"), st.popover(garden.thai_date(chosen), icon=":material/calendar_today:", width="stretch"):
            st.date_input("เลือกวันที่", value=chosen, max_value=today_bangkok(), min_value=earliest_diary_day(chosen),
                          format="DD/MM/YYYY", key=f"day_{user_id}", on_change=select_day, args=(user_id,))
            if not demo:
                if st.button("อ่านข้อมูลจากฐานข้อมูล", key="live_refresh", icon=":material/refresh:"):
                    st.session_state.reload_day = (user_id, chosen.isoformat())
        add.button("บันทึกมื้ออาหาร", key="add_top", icon=":material/add:", type="primary",
                   width="stretch", on_click=open_record, args=(user_id,))
    return chosen, current["goals"]


def show_journal(connect, *, public=False, on_mode_change=None):
    garden.apply_theme()
    st.session_state.setdefault("demo_meals", {})
    st.session_state.setdefault("live_days", {})
    st.session_state.setdefault("journal_page", "daily")
    st.session_state.setdefault("journal_mode", "สาธิต")
    page = st.container()
    if not public:
        st.radio("โหมดใช้งาน", ["สาธิต", "เชื่อมต่อจริง"], horizontal=True, key="journal_mode", on_change=on_mode_change)
    demo = st.session_state.journal_mode == "สาธิต"
    # ยืนยันบัญชีก่อนอ่านประวัติหรือแสดงเมนูสมาชิกทุกครั้ง
    account = None if demo else connect(page)
    user_id = "demo-user" if demo else account.user_id
    with page:
        navigation(account, user_id)
        if public and demo:
            with st.container(key="personal_journal_entry"):
                message, action = st.columns([3, 2], vertical_alignment="center")
                message.html(
                    '<div class="gt-journal-invite" lang="th"><strong>คุณกำลังใช้สมุดสาธิต</strong>'
                    '<p>เข้าสู่ระบบด้วย Google เพื่อเก็บประวัติมื้ออาหารของคุณไว้ดูย้อนหลัง</p></div>'
                )
                action.button("เปิดสมุดมื้ออาหารส่วนตัว", key="personal_journal_link", icon=":material/menu_book:",
                              type="primary", width="stretch", on_click=st.session_state.update,
                              kwargs={"journal_mode": "เชื่อมต่อจริง"})
        if st.session_state.journal_page == "record":
            st.button("กลับไปหน้าสรุป", on_click=open_diary, args=(user_id,), icon=":material/arrow_back:")
            state = st.session_state.setdefault(f"draft_{user_id}", {})
            record_meal(demo, user_id, state, account)
        elif st.session_state.journal_page in ("week", "favorites") and (demo or (account.weekly_rows and account.favorite_menus)):
            insights_page(demo, user_id, account, st.session_state.journal_page)
        elif st.session_state.journal_page == "line" and account and account.line_page:
            account.line_page()
        else:
            chosen, goals = overview_tools(user_id, demo)
            daily_dashboard(demo, user_id, account, goals, chosen)
    with st.expander("การทำงานของระบบ"):
        st.subheader("จากรูปหนึ่งจานสู่ยอดรวมรายวัน")
        for title, body in [
            ("Streamlit", "เลือกภาพอาหาร ระบุวันที่และประเภทมื้อ"),
            ("Make และ Vision AI", "อ่านภาพและเสนอรายการวัตถุดิบพร้อมน้ำหนักโดยประมาณ"),
            ("USDA FoodData Central", "เทียบค่าต่อ 100 กรัม แล้วคำนวณตามปริมาณที่ยืนยัน"),
            ("MongoDB และ Supabase", "MongoDB เก็บวัตถุดิบ ส่วน Supabase เก็บยอดรายมื้อ ทั้งสองรายการเชื่อมด้วยรหัสมื้อเดียวกัน"),
            ("Dashboard", "อ่านยอดสรุปและรายละเอียดกลับมาให้ดูตามวัน"),
        ]:
            st.markdown(f"**{title}** · {body}")
        st.caption("ค่าที่ได้เป็นค่าประมาณ โดยเฉพาะจานที่มีน้ำมันหรือเครื่องปรุงซ่อนอยู่")
