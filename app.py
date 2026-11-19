"""Garden Table: an offline demo and a separate, authenticated personal journal."""
import streamlit as st

import garden
from accounts import (
    DISPLAY_NAME_MAX_LENGTH, AccountError, SessionEnded, active_session,
    public_settings, save_display_name, sign_out,
)
from google_auth import google_entry
from journal_ui import ROOT, JournalAccount, show_journal, today_bangkok
from public_storage import PersonalStore


def reset_view(mode="สาธิต", *, session=None, notice=None):
    # A browser tab can change hands. Remove pending meals, photos, cached days and tokens together.
    st.session_state.clear()
    st.session_state.journal_mode = mode
    if session is not None:
        st.session_state.member = session
    if notice:
        st.session_state.account_notice = notice


def logout():
    current = st.session_state.get("member")
    try:
        if current:
            sign_out(public_settings(), current)
    finally:
        reset_view(notice="ออกจากระบบแล้ว")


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


def profile_form(settings, current):
    if current.display_name:
        st.text(f"ผู้ใช้ · {current.display_name}")
    label = "แก้ไขชื่อที่แสดง" if current.display_name else "ตั้งชื่อที่แสดง"
    with st.expander(label, expanded=not current.display_name):
        st.caption("ใช้ชื่อเล่นหรือชื่อที่อยากเห็นในสมุดมื้ออาหารส่วนตัว")
        with st.form("garden_display_name"):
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


def connect(page):
    settings = public_settings()
    current = st.session_state.get("member")
    if current is None:
        with page:
            login_screen(settings)
        st.stop()
    try:
        current = active_session(settings, current)
    except SessionEnded:
        st.session_state.session_ended = True
        st.rerun()
    except AccountError as error:
        with page:
            st.warning(str(error))
            st.button("ตรวจบัญชีอีกครั้ง")
            st.button("ออกจากระบบ", on_click=logout)
        st.stop()
    st.session_state.member = current
    with page:
        profile_form(settings, current)
    st.button("ออกจากระบบ", on_click=logout)
    # ผูกการอ่านและบันทึกมื้อกับบัญชีที่ผ่านการยืนยัน
    store = PersonalStore(settings, current)
    return JournalAccount(current.user_id, settings, store.save, store.read, store.reserve, store.add_photo,
                          monthly_quota=store.monthly_quota)


def main():
    st.set_page_config(page_title="AI Meal Logger · Garden Table", page_icon=ROOT / "assets" / "meal-leaves.webp",
                       layout="wide", initial_sidebar_state="collapsed")
    if any(k in st.query_params for k in ("code", "error", "error_code")):
        st.session_state.journal_mode = "เชื่อมต่อจริง"
    if st.session_state.get("session_ended"):
        reset_view("เชื่อมต่อจริง", notice="เซสชันสิ้นสุดแล้ว กรุณาเข้าสู่ระบบอีกครั้ง")
    if st.session_state.get("next_member") is not None:
        reset_view("เชื่อมต่อจริง", session=st.session_state.next_member)
    if notice := st.session_state.pop("account_notice", None):
        st.info(notice)
    show_journal(connect, public=True, on_mode_change=on_mode_change)


if __name__ == "__main__":
    main()
