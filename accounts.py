"""Supabase Auth and server-only configuration for the personal journal."""
import os
import re
import time
from dataclasses import dataclass, field
from uuid import UUID

import requests
import streamlit as st
from streamlit.errors import StreamlitSecretNotFoundError


DEFAULT_ANALYSIS_MONTHLY_LIMIT = 333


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


def verified_user(settings, token):
    user = _auth(settings, "GET", "user", token=token)
    if not user.get("email_confirmed_at") or not user.get("email") or user.get("is_anonymous"):
        raise SessionEnded("กรุณายืนยันอีเมลก่อนเปิดประวัติมื้ออาหาร")
    try:
        uid = str(UUID(user["id"]))
    except (KeyError, ValueError, TypeError, AttributeError):
        raise SessionEnded("กรุณาเข้าสู่ระบบอีกครั้ง") from None
    return uid, user["email"]


def _session(settings, data):
    try:
        access, refresh = data["access_token"], data["refresh_token"]
        expires = time.time() + int(data["expires_in"])
        if not access or not refresh:
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise SessionEnded("กรุณาเข้าสู่ระบบอีกครั้ง") from None
    uid, email = verified_user(settings, access)
    return Session(uid, email, access, refresh, expires)


def active_session(settings, current):
    if time.time() >= current.expires_at - 90:
        data = _auth(settings, "POST", "token", params={"grant_type": "refresh_token"},
                     body={"refresh_token": current.refresh})
        fresh = _session(settings, data)
        if fresh.user_id != current.user_id:
            raise SessionEnded("บัญชีเปลี่ยนไป กรุณาเข้าสู่ระบบอีกครั้ง")
        return fresh
    uid, _ = verified_user(settings, current.access)
    if uid != current.user_id:
        raise SessionEnded("บัญชีเปลี่ยนไป กรุณาเข้าสู่ระบบอีกครั้ง")
    return current


def sign_out(settings, current):
    try:
        _auth(settings, "POST", "logout", token=current.access, params={"scope": "local"})
    except AccountError:
        pass  # Discard this app session even if the provider is temporarily unreachable.
