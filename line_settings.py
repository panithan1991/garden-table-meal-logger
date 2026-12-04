"""Self-service LINE preferences for the signed-in Meal Logger account."""
from time import monotonic
from datetime import datetime
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
import streamlit as st

from meal_store import StorageError
from quota_budget import MakeSnapshot


class LinePreferencesError(Exception):
    """The current request could not be applied."""


DELIVERY_HOURS = (18, 19, 20, 21)
LOGIN_LINK_LIFETIME = 9 * 60  # Supabase allows 10 minutes to complete the LINE login.


def _request(settings, member, action, payload=None, *, timeout=16):
    try:
        response = requests.request(
            "GET" if action in {"status", "quota"} else "POST",
            settings["supabase_url"] + "/functions/v1/meal-line-daily",
            params={"action": action},
            headers={
                "apikey": settings["publishable_key"],
                "Authorization": "Bearer " + member.access,
            },
            json=payload,
            timeout=timeout,
            allow_redirects=False,
        )
        if action == "accept" and response.status_code == 409:
            raise LinePreferencesError(
                "คำขอหมดอายุ หรือ LINE นี้เชื่อมกับสมุดอื่นอยู่ ลองตรวจสอบแล้วเชื่อมอีกครั้งครับ"
            )
        if response.status_code == 403:
            raise LinePreferencesError("ตอนนี้ฟีเจอร์ LINE เปิดให้เฉพาะบัญชีทดสอบครับ")
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Invalid preferences response")
        return data
    except (requests.RequestException, ValueError):
        raise LinePreferencesError("ติดต่อระบบแจ้งเตือน LINE ไม่ได้ กรุณาลองอีกครั้งครับ") from None


def read_make_balance(settings, member):
    """Read the most recently checked Make balance."""
    if not settings.get("supabase_url") or not settings.get("publishable_key"):
        return None
    key = f"make_balance_{member.user_id}"
    now = monotonic()
    cached = st.session_state.get(key)
    if cached is not None and now < cached[0]:
        return cached[1]
    try:
        payload = _request(settings, member, "quota", timeout=8)
    except LinePreferencesError:
        balance = cached[1] if cached is not None else None
        st.session_state[key] = (now + 30, balance)
        return balance
    balance = MakeSnapshot.from_payload(payload.get("make"))
    st.session_state[key] = (now + 120, balance)
    return balance


def line_page_available(settings, member):
    """Show the LINE destination after the server verifies access."""
    if not settings.get("supabase_url") or not settings.get("publishable_key"):
        return False
    key = f"line_access_{member.user_id}"
    now = monotonic()
    cached = st.session_state.get(key)
    if cached is not None and now < cached[0]:
        return cached[1]
    try:
        status = _request(settings, member, "status", timeout=4)
    except LinePreferencesError:
        st.session_state[key] = (now + 45, False)
        return False
    available = "sent_today" in status
    st.session_state[key] = (now + 45, available)
    if available:
        preferences = st.session_state.setdefault(f"line_preferences_{member.user_id}", {})
        preferences.setdefault("status", status)
    return available


def _line_login_url(settings, member, state):
    url, expires_at = state.get("login_link", ("", 0))
    now = monotonic()
    if url and now < expires_at:
        return url

    result = _request(settings, member, "start")
    try:
        url = urlsplit(result.get("url") or "")
        if (url.scheme, url.netloc, url.path) != (
            "https", "access.line.me", "/oauth2/v2.1/authorize"
        ):
            raise ValueError("Unexpected LINE Login URL")
    except (AttributeError, ValueError):
        raise LinePreferencesError("เปิดหน้าที่ LINE ใช้ยืนยันบัญชีไม่ได้ครับ") from None

    state["login_link"] = (url.geturl(), now + LOGIN_LINK_LIFETIME)
    return url.geturl()


def show_line_preferences(settings, member, save_sample=None):
    st.title("รับสรุปทาง LINE")
    st.write("ส่งยอดโภชนาการของวันนี้เข้าแชตส่วนตัวของคุณ")
    st.caption("สรุปพร้อมคำแนะนำ AI ใช้ Make ประมาณ 3 เครดิตต่อครั้ง (ทดสอบได้ 3.02 เครดิต) "
               "สรุปที่ไม่ได้เรียก AI ใช้ 0 เครดิต Make")
    key = f"line_preferences_{member.user_id}"
    state = st.session_state.setdefault(key, {})
    controls, preview = st.columns([3, 2], gap="large")
    try:
        if "status" not in state:
            state["status"] = _request(settings, member, "status")
        with controls:
            show_line_controls(settings, member, state)
        with preview, st.container(border=True):
            st.subheader("ตัวอย่างข้อความ")
            st.caption("Meal Logger · สรุปจากสมุดของคุณวันนี้")
            totals = state["status"].get("today")
            if totals and totals.get("meal_count"):
                st.write(f"บันทึกแล้ว {totals['meal_count']} มื้อ")
                st.write(f"**{totals['calories']:,.2f} kcal**")
                st.text(
                    f"โปรตีน {totals['protein']:g} กรัม · คาร์บ {totals['carbs']:g} กรัม · "
                    f"ไขมัน {totals['fat']:g} กรัม"
                )
            else:
                st.write("วันนี้ยังไม่มีมื้ออาหารที่บันทึก")
                if save_sample is not None:
                    st.caption("ลองบันทึกมื้อตัวอย่างเพื่อดูยอดก่อนส่งเข้า LINE")
            if save_sample is not None:
                today = datetime.now(ZoneInfo("Asia/Bangkok")).date().isoformat()
                saved_today = state.get("sample_saved_on") == today
                if st.button("บันทึกแอปเปิลตัวอย่าง 1 มื้อ", disabled=saved_today):
                    try:
                        save_sample()
                    except (StorageError, ValueError, OSError):
                        st.error("ยังบันทึกมื้อตัวอย่างไม่ได้ กรุณาลองใหม่ครับ")
                    else:
                        state["sample_saved_on"] = today
                        state["status"] = _request(settings, member, "status")
                        st.rerun()
                if saved_today:
                    st.success("บันทึกแอปเปิลตัวอย่างในสมุดแล้ว")
    except LinePreferencesError as error:
        st.error(str(error))
        st.button("ลองโหลดใหม่", key="line_reload")


def show_line_controls(settings, member, state):
    status = state["status"]
    active = status.get("active_name")
    pending = status.get("pending_name")
    with st.container(border=True):
        st.subheader("บัญชี LINE")
        if active:
            st.text(f"เชื่อมแล้ว · {active}")
            if st.button("ยกเลิกการเชื่อม"):
                state["status"] = _request(settings, member, "stop", {})
                state.pop("login_link", None)
                state.pop("send_request_id", None)
                st.rerun()
        elif pending and status.get("pending_version"):
            st.text(f"บัญชี LINE ที่ยืนยันแล้ว · {pending}")
            if st.button("อนุญาตให้ส่งสรุปเข้า LINE ของฉัน", type="primary"):
                state["status"] = _request(settings, member, "accept", {
                    "confirmed": True, "version": status["pending_version"],
                })
                state.pop("login_link", None)
                st.rerun()
        else:
            st.caption("เชื่อม LINE และเพิ่มเพื่อน Meal Logger เพื่อรับข้อความส่วนตัว")
            if status.get("login_ready") is True:
                if state.get("login_link") and monotonic() >= state["login_link"][1]:
                    # The user may already have finished OAuth in a different tab.
                    fresh = _request(settings, member, "status")
                    if fresh != status:
                        state["status"] = fresh
                        st.rerun()
                st.link_button("เชื่อม LINE ของฉัน", _line_login_url(settings, member, state), type="primary")
                st.caption("ยืนยันบัญชีและเพิ่มเพื่อน Meal Logger ใน LINE แล้วกลับมากดอนุญาต หากยังไม่เห็นปุ่ม "
                           "ให้กลับมาแท็บ Chrome เดิมแล้วกดตรวจสถานะและยอดวันนี้")
                if st.button("สร้างลิงก์ยืนยันใหม่", type="tertiary"):
                    state["status"] = _request(settings, member, "status")
                    state.pop("login_link", None)
                    st.rerun()
            else:
                st.caption("กำลังตั้งค่า LINE Login คุณบันทึกมื้อตัวอย่างก่อนได้")
                st.button("เชื่อม LINE ของฉัน", type="primary", disabled=True)
        if st.button("ตรวจสถานะและยอดวันนี้"):
            state["status"] = _request(settings, member, "status")
            st.rerun()
    if not active:
        return

    if status.get("can_schedule", True):
        hour = status.get("send_hour")
        if hour not in DELIVERY_HOURS:
            hour = 20
        with st.container(border=True):
            st.subheader("สรุปประจำวัน")
            with st.form("line_daily_schedule"):
                enabled = st.checkbox("เปิดรับสรุปทุกวัน", value=status.get("daily_enabled") is True)
                selected_hour = st.selectbox(
                    "เวลาส่ง (เวลาไทย)", DELIVERY_HOURS, index=DELIVERY_HOURS.index(hour),
                    format_func=lambda value: f"{value:02d}:00 น.",
                )
                if st.form_submit_button("บันทึกเวลา"):
                    state["status"] = _request(settings, member, "preferences", {
                        "daily_enabled": enabled, "send_hour": selected_hour,
                    })
                    state["notice"] = "บันทึกการตั้งค่าแล้ว"
                    st.rerun()
            st.caption(
                f"ตั้งไว้วันละ 1 รอบ เวลา {hour:02d}:00 น."
                if status.get("daily_enabled") else "ปิดรับสรุปประจำวันอยู่"
            )

    with st.container(border=True):
        st.subheader("ส่งสรุปทันที")
        st.caption("ส่งยอดล่าสุดได้หลายครั้งตามโควตาข้อความ LINE OA")
        label = "ลองส่งคำขอเดิมอีกครั้ง" if state.get("send_request_id") else "ส่งตอนนี้"
        if st.button(label, key="line_send_now", type="primary", icon=":material/send:"):
            if "send_request_id" not in state:
                state["send_request_id"] = str(uuid4())
            with st.spinner("กำลังส่งสรุปเข้า LINE…"):
                result = _request(settings, member, "send_now", {"request_id": state["send_request_id"]}, timeout=35)
            state["status"] = result["preferences"]
            delivery = result["delivery"]
            outcome = delivery["status"]
            retry = outcome == "in_progress" or delivery.get("retry", 0) > 0
            if not retry:
                state.pop("send_request_id", None)
            if delivery.get("accepted", 0) > 0 or outcome == "already_sent":
                state["notice"] = "LINE รับคำขอส่งสรุปแล้ว เปิดแชต Meal Logger เพื่อตรวจข้อความได้ครับ"
            elif outcome in ("line_quota_exhausted", "unverified_free_quota"):
                state["warning"] = "โควตา LINE ไม่พอ หรือยังตรวจสอบโควตาฟรีไม่ได้"
            elif outcome == "sending_disabled":
                state["warning"] = "ยังไม่ได้เปิดระบบส่งข้อความจริง"
            elif retry:
                state["warning"] = "LINE ยังไม่ยืนยันการส่ง รอสักครู่แล้วกดลองส่งคำขอเดิมอีกครั้งครับ"
            else:
                state["warning"] = "ส่งสรุปไม่สำเร็จ ลองตรวจการเชื่อม LINE แล้วกดส่งอีกครั้งครับ"
            st.rerun()
        if notice := state.pop("notice", None):
            st.success(notice)
        if warning := state.pop("warning", None):
            st.warning(warning)
