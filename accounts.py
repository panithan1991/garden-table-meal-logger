"""Supabase Auth and server-only configuration for the personal journal."""
import os
import re
import time
from dataclasses import dataclass, field, replace
from uuid import UUID

import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


DEFAULT_ANALYSIS_MONTHLY_LIMIT = 333
DISPLAY_NAME_MAX_LENGTH = 40
DISPLAY_NAME_KEY = "garden_display_name"


class AccountError(RuntimeError):
    """Safe user-facing auth error; never include HTTP response bodies."""


class SessionEnded(AccountError):
    pass


@dataclass(frozen=True, repr=False)
class Session:
    user_id: str
    email: str
    access: str = field(repr=False)
    refresh: str = field(repr=False)
    expires_at: float
    display_name: str = ""


def public_settings():
    try:
        section = st.secrets.get("meal", {})
    except (StreamlitSecretNotFoundError, FileNotFoundError):
        section = {}
    result = {}
    # Only these names may be read; the lab's privileged Supabase key is excluded.
    for name in ("supabase_url", "publishable_key", "atlas_uri", "make_url", "make_key",
                 "usda_key", "free_confirmed"):
        value = section.get(name) or os.getenv(f"MEAL_{name.upper()}", "")
        if not value and os.name == "nt":
            try:
                import keyring
                value = keyring.get_password("DADS5001.MealLogger", name)
            except Exception:
                value = None
        result[name] = str(value or "").strip()
    raw_limit = str(section.get("analysis_monthly_limit") or os.getenv("MEAL_ANALYSIS_MONTHLY_LIMIT", "")).strip()
    result["analysis_monthly_limit"] = (
        int(raw_limit) if re.fullmatch(r"[1-9][0-9]{0,17}", raw_limit) else DEFAULT_ANALYSIS_MONTHLY_LIMIT
    )
    raw_line = section.get("line_notifications_enabled", os.getenv("MEAL_LINE_NOTIFICATIONS_ENABLED", ""))
    result["line_notifications_enabled"] = str(raw_line).strip().lower() in {"true", "1"}
    result["supabase_url"] = result["supabase_url"].rstrip("/")
    result["auth_ready"] = bool(
        re.fullmatch(r"https://[a-z0-9]{20}\.supabase\.co", result["supabase_url"])
        and re.fullmatch(r"sb_publishable_[A-Za-z0-9_.-]{10,}", result["publishable_key"])
    )
    result["live_enabled"] = bool(result["auth_ready"] and result["atlas_uri"] and
        result["make_key"] and re.fullmatch(r"https://hook\.[a-z0-9-]+\.make\.com/[a-zA-Z0-9_-]+", result["make_url"])
        and result["free_confirmed"].lower() in {"true", "1"})
    return result


def _auth(settings, method, route, *, body=None, token=None, params=None):
    if not settings["auth_ready"]:
        raise AccountError("ยังไม่ได้ตั้งค่าระบบบัญชีของแอป")
    headers = {"apikey": settings["publishable_key"]}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = requests.request(method, settings["supabase_url"] + "/auth/v1/" + route,
                                    headers=headers, json=body, params=params, timeout=(5, 15),
                                    allow_redirects=False)
    except requests.RequestException:
        raise AccountError("ติดต่อระบบบัญชีไม่ได้ กรุณาลองอีกครั้ง") from None
    if response.status_code == 429:
        raise AccountError("มีคำขอเข้าระบบหลายครั้ง กรุณารอสักครู่แล้วลองอีกครั้ง")
    if response.status_code in (400, 401, 403) and (token or (params or {}).get("grant_type") == "refresh_token"):
        raise SessionEnded("เซสชันสิ้นสุดแล้ว กรุณาเข้าสู่ระบบอีกครั้ง")
    if not 200 <= response.status_code < 300:
        if route == "token" and response.status_code in (400, 401, 403):
            raise AccountError("เข้าสู่ระบบไม่ได้ กรุณาเริ่มเข้าสู่ระบบอีกครั้ง")
        raise AccountError("ระบบบัญชีทำรายการไม่สำเร็จ กรุณาลองใหม่หรือติดต่อผู้ดูแล")
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        raise AccountError("ระบบบัญชีตอบกลับไม่สมบูรณ์") from None


def _clean_display_name(value):
    name = " ".join(value.split()) if isinstance(value, str) else ""
    return name if 0 < len(name) <= DISPLAY_NAME_MAX_LENGTH and name.isprintable() else ""


def _verified_profile(user):
    if not user.get("email_confirmed_at") or not user.get("email") or user.get("is_anonymous"):
        raise SessionEnded("กรุณายืนยันอีเมลก่อนเปิดประวัติมื้ออาหาร")
    try:
        uid = str(UUID(user["id"]))
    except (KeyError, ValueError, TypeError, AttributeError):
        raise SessionEnded("กรุณาเข้าสู่ระบบอีกครั้ง") from None
    metadata = user.get("user_metadata")
    name = _clean_display_name(metadata.get(DISPLAY_NAME_KEY)) if isinstance(metadata, dict) else ""
    return uid, user["email"], name


def verified_user(settings, token):
    uid, email, _ = _verified_profile(_auth(settings, "GET", "user", token=token))
    return uid, email


def _session(settings, data):
    try:
        access, refresh = data["access_token"], data["refresh_token"]
        expires = time.time() + int(data["expires_in"])
        if not access or not refresh:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise SessionEnded("กรุณาเข้าสู่ระบบอีกครั้ง") from None
    uid, email, name = _verified_profile(_auth(settings, "GET", "user", token=access))
    return Session(uid, email, access, refresh, expires, name)


def active_session(settings, current):
    if time.time() >= current.expires_at - 90:
        data = _auth(settings, "POST", "token", params={"grant_type": "refresh_token"},
                     body={"refresh_token": current.refresh})
        fresh = _session(settings, data)
        if fresh.user_id != current.user_id:
            raise SessionEnded("บัญชีเปลี่ยนไป กรุณาเข้าสู่ระบบอีกครั้ง")
        return fresh
    uid, email, name = _verified_profile(_auth(settings, "GET", "user", token=current.access))
    if uid != current.user_id:
        raise SessionEnded("บัญชีเปลี่ยนไป กรุณาเข้าสู่ระบบอีกครั้ง")
    return replace(current, email=email, display_name=name)


def save_display_name(settings, current, value):
    name = _clean_display_name(value)
    if not name:
        raise AccountError(f"กรุณาใส่ชื่อที่แสดงที่อ่านได้ ความยาวไม่เกิน {DISPLAY_NAME_MAX_LENGTH} ตัวอักษร")
    # เก็บเฉพาะชื่อที่แสดงในโปรไฟล์ของบัญชีที่กำลังเข้าสู่ระบบ
    updated = _auth(settings, "PUT", "user", token=current.access, body={"data": {DISPLAY_NAME_KEY: name}})
    uid, email, saved_name = _verified_profile(updated)
    if uid != current.user_id:
        raise SessionEnded("บัญชีเปลี่ยนไป กรุณาเข้าสู่ระบบอีกครั้ง")
    if saved_name != name:
        raise AccountError("ยังยืนยันการบันทึกชื่อไม่ได้ กรุณาลองอีกครั้ง")
    return replace(current, email=email, display_name=saved_name)


def sign_out(settings, current):
    try:
        _auth(settings, "POST", "logout", token=current.access, params={"scope": "local"})
    except AccountError:
        pass  # Discard this app session even if the provider is temporarily unreachable.
