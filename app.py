"""Meal Logger: an offline demo and a separate, authenticated personal journal."""
from functools import partial
from secrets import token_hex
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

import streamlit as st

import garden
from accounts import (
    DISPLAY_NAME_MAX_LENGTH, AccountError, SessionEnded, active_session,
    public_settings, save_display_name, sign_out,
)
import browser_session as browser
from google_auth import google_entry
from line_settings import line_page_available, read_make_balance, show_line_preferences
from journal_ui import ROOT, SAMPLE, JournalAccount, meal_photo, show_journal, today_bangkok
from nutrition import estimate, prepare_image, sample_result
from public_storage import PersonalStore


def reset_view(mode="สาธิต", *, session=None, notice=None):
    # A browser tab can change hands. Remove pending meals, photos, cached days and tokens together.
    st.session_state.clear()
    st.session_state.journal_mode = mode
    if session is not None:
        st.session_state.member = session
    if notice:
        st.session_state.account_notice = notice


def browser_command(op, marker):
    st.session_state.browser_command = {"op": op, "marker": marker, "id": token_hex(12)}


def end_session(settings, mode, notice, *, logout=False):
    current = st.session_state.get("member")
    marker = st.session_state.get("browser_marker")
    if marker:
        try:
            browser.forget_browser(settings, marker)
        except AccountError:
            notice = "ออกจากแท็บนี้แล้ว แต่ยังยืนยันการล้างเซสชันที่จำไว้ไม่ได้"
    if logout and current:
        sign_out(settings, current)
    reset_view(mode, notice=notice)
    if marker:
        browser_command("clear", marker)


def logout():
    end_session(public_settings(), "สาธิต", "ออกจากระบบแล้ว", logout=True)


def on_mode_change():
    if st.session_state.get("journal_mode") == "สาธิต" and st.session_state.get("member"):
        logout()


def login_screen(settings):
    garden.masthead(today_bangkok(), False)
    st.title("สมุดมื้ออาหารของคุณ")
    st.write("เข้าสู่ระบบเพื่อบันทึกมื้ออาหาร แล้วกลับมาดูประวัติของคุณตามวันที่")
    if not settings["auth_ready"]:
        st.info("กำลังเตรียมระบบสมาชิก ระหว่างนี้คุณลองบันทึกมื้อในโหมดสาธิตได้")
    else:
        st.write("ใช้บัญชี Google เพื่อเปิดสมุดมื้ออาหารของคุณ")
        st.caption("ช่วงทดลองนี้ การวิเคราะห์รูปอาหารเปิดให้ผู้ที่มีอายุ 18 ปีขึ้นไปและใช้งานจากประเทศไทย")
        if browser.enabled(settings):
            st.caption(f"แอปจะจำการเข้าสู่ระบบในเบราว์เซอร์นี้สูงสุด {browser.SESSION_DAYS} วัน กดออกจากระบบเมื่อใช้เครื่องร่วมกัน")
        code = st.query_params.get("code")
        sign_in_error = st.query_params.get("error") or st.query_params.get("error_code")
        if sign_in_error:
            st.query_params.clear()
            st.info("เข้าสู่ระบบไม่สำเร็จ กรุณาลองใหม่ หรือติดต่อผู้ดูแลหากยังพบปัญหา")
            code = None
        try:
            member = google_entry(settings, code)
            if member:
                st.query_params.clear()
                st.session_state.next_member = member
                st.rerun()
        except AccountError:
            st.query_params.clear()
            st.error("ยืนยันการเข้าสู่ระบบไม่ได้ กรุณาเริ่มใหม่ในแท็บนี้")
            st.button("เริ่มเข้าสู่ระบบใหม่", on_click=lambda: None)
    st.button("กลับไปลองโหมดสาธิต", on_click=reset_view)


def profile_form(settings, current, surface):
    if current.display_name:
        st.text(f"ผู้ใช้ · {current.display_name}")
    st.caption("ใช้ชื่อเล่นหรือชื่อที่อยากเห็นในสมุดมื้ออาหารส่วนตัว")
    with st.form(f"garden_display_name_{surface}"):
        name = st.text_input("ชื่อที่แสดง", value=current.display_name, max_chars=DISPLAY_NAME_MAX_LENGTH)
        submitted = st.form_submit_button("บันทึกชื่อ")
    if submitted:
        try:
            st.session_state.member = save_display_name(settings, current, name)
        except SessionEnded:
            st.session_state.session_ended = True
            st.rerun()
        except AccountError as error:
            st.error(str(error))
        else:
            st.session_state.account_notice = "บันทึกชื่อที่แสดงแล้ว"
            st.rerun()


def save_line_sample(store):
    owner = store.session.user_id
    project = urlsplit(store.settings["supabase_url"]).hostname.split(".", 1)[0]
    today = today_bangkok().isoformat()
    meal = estimate(sample_result(), {}, demo=True)
    meal.update(
        id=str(uuid5(NAMESPACE_URL, f"meal-logger-line-demo:{project}:{owner}:{today}")),
        user_id=owner, meal_date=today, meal_type="ของว่าง",
        menu_name="แอปเปิล (มื้อตัวอย่าง LINE)",
        photo_jpeg=meal_photo(prepare_image(SAMPLE.read_bytes())),
    )
    return store.save(meal)


def connect(page, settings):
    current = st.session_state.get("member")
    marker = st.session_state.get("browser_marker")
    if current is None and not marker:
        with page:
            login_screen(settings)
        st.stop()
    try:
        current = browser.restore_browser(settings, marker) if marker else active_session(settings, current)
    except SessionEnded:
        st.session_state.session_ended = True
        st.rerun()
    except AccountError as error:
        with page:
            st.warning(str(error))
            st.button("ตรวจบัญชีอีกครั้ง")
            st.button("ออกจากระบบ / Sign out", on_click=logout)
        st.stop()
    st.session_state.member = current
    # ผูกการอ่านและบันทึกมื้อกับบัญชีที่ผ่านการยืนยัน
    store = PersonalStore(settings, current)
    return JournalAccount(current.user_id, settings, store.save, store.read, add_photo=store.add_photo,
                          display_name=current.display_name,
                          edit_profile=partial(profile_form, settings, current), logout=logout,
                          weekly_rows=store.weekly_rows, favorite_menus=store.favorite_menus,
                          behavior_rows=store.behavior_rows, recommendation_rows=store.recommendation_rows,
                          recommendation_photos=store.recommendation_photos,
                          make_balance=partial(read_make_balance, settings, current),
                          line_page=partial(show_line_preferences, settings, current, partial(save_line_sample, store))
                          if line_page_available(settings, current) else None)


def finish_sign_in(settings, member):
    return_to_line = st.session_state.get("line_return_after_sign_in", False)
    reset_view("เชื่อมต่อจริง", session=member)
    if return_to_line:
        st.session_state.journal_page = "line"
    if browser.enabled(settings):
        try:
            marker = browser.remember_browser(settings, member)
        except AccountError:
            st.session_state.account_notice = "เข้าสู่ระบบแล้ว แต่ขณะนี้จำการเข้าสู่ระบบให้เปิดกลับมาไม่ได้"
        else:
            st.session_state.browser_marker = marker
            browser_command("save", marker)


def sync_browser(settings, callback):
    if not browser.enabled(settings):
        return
    command = st.session_state.get("browser_command")
    result = browser.browser_sync(settings, command)
    if result is None:
        return
    marker = result.get("marker", "")
    known = st.session_state.get("browser_marker")
    if command:
        if result.get("receipt") != command["id"]:
            return
        st.session_state.pop("browser_command")
        if command["op"] == "save" and (not result.get("ok") or marker != known):
            st.session_state.pop("browser_marker", None)
            try:
                browser.forget_browser(settings, command["marker"])
            except AccountError:
                pass
            st.session_state.account_notice = "เบราว์เซอร์นี้บันทึกการเข้าสู่ระบบไม่ได้"
        return
    if callback:
        return
    if known and known != marker:
        reset_view(notice="การเข้าสู่ระบบในเบราว์เซอร์นี้สิ้นสุดแล้ว")
    elif marker and not st.session_state.get("member"):
        st.session_state.browser_marker = marker
        st.session_state.journal_mode = "เชื่อมต่อจริง"


def main():
    st.set_page_config(page_title=garden.APP_NAME, page_icon=ROOT / "assets" / "meal-leaves.webp",
                       layout="wide", initial_sidebar_state="expanded")
    settings = public_settings()
    callback = any(k in st.query_params for k in ("code", "error", "error_code"))
    line_verification = st.query_params.get("line_verification")
    if callback or st.query_params.get("signin") == "1" or line_verification in {"ok", "failed"}:
        st.session_state.journal_mode = "เชื่อมต่อจริง"
    if "signin" in st.query_params:
        del st.query_params["signin"]
    if st.session_state.get("session_ended"):
        end_session(settings, "เชื่อมต่อจริง", "เซสชันสิ้นสุดแล้ว กรุณาเข้าสู่ระบบอีกครั้ง")
    if st.session_state.get("next_member") is not None:
        finish_sign_in(settings, st.session_state.next_member)
    sync_browser(settings, callback)
    if line_verification in {"ok", "failed"}:
        del st.query_params["line_verification"]
        st.session_state.journal_page = "line"
        st.session_state.line_return_after_sign_in = line_verification == "ok"
        if (member := st.session_state.get("member")) is not None:
            st.session_state.pop(f"line_preferences_{member.user_id}", None)
            st.session_state.pop(f"line_access_{member.user_id}", None)
        if line_verification == "ok":
            st.info("ตรวจชื่อบัญชีในหน้า LINE แล้วกดอนุญาตเมื่อยืนยันว่าเป็นบัญชีของคุณครับ")
        else:
            st.warning("เชื่อม LINE ยังไม่สำเร็จ ตรวจว่าเพิ่มเพื่อน Meal Logger แล้วลองอีกครั้งครับ")
    if notice := st.session_state.pop("account_notice", None):
        st.info(notice)
    show_journal(lambda page: connect(page, settings), public=True, on_mode_change=on_mode_change)


if __name__ == "__main__":
    main()
