"""Google OAuth via the app's dedicated Supabase project and PKCE."""
import re
from pathlib import Path

import requests
import streamlit as st
from streamlit.components.v2 import component

from accounts import AccountError, _auth, _session

_BRIDGE = component(
    "garden_google_login",
    html="""
        <button type="button" data-google-login>เข้าสู่ระบบด้วย Google</button>
        <span role="status" aria-live="polite"></span>
        <details data-browser-help>
            <summary>เปิดใน Chrome หรือ Safari</summary>
            <p>ถ้าเปิดจาก Messenger หรือแอปแชต ให้แตะเมนู ⋯ แล้วเลือก
            <strong>เปิดในเบราว์เซอร์</strong> หรือนำลิงก์ด้านล่างไปวางใน Chrome หรือ Safari โดยตรง</p>
            <div class="browser-link">
                <input type="text" data-browser-url aria-label="ลิงก์เข้าสู่ระบบ Garden Table" readonly>
                <button type="button" data-copy-link>คัดลอกลิงก์</button>
            </div>
            <small data-copy-status aria-live="polite"></small>
        </details>
    """,
    css="""button { background:#fff; color:#173520; border:1px solid #688773; border-radius:.65rem;
                   padding:.7em 1.25em; font:600 1rem system-ui; cursor:pointer; }
           button:hover {background:#f0f5ef} button:focus-visible {outline:3px solid #285b38}
           button:disabled {opacity:.65} span:not(:empty) {display:block; margin-top:.5rem;}
           details {margin-top:.7rem; font-size:.95rem;}
           details p {margin:.6rem 0;}
           summary {cursor:pointer; font-weight:600;}
           .browser-link {display:flex; flex-wrap:wrap; align-items:center; gap:.45rem;}
           input {width:min(100%,28rem); box-sizing:border-box; padding:.55rem; color:inherit;
                  background:var(--st-background-color); border:1px solid #688773; border-radius:.55rem;}
           small {display:block; margin-top:.3rem;}""",
    js=(Path(__file__).resolve().parent / "assets" / "google-auth.js").read_text(encoding="utf-8"),
)


def exchange(settings, code, verifier):
    if (not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_.~-]{16,512}", code)
            or not isinstance(verifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", verifier)):
        raise AccountError("ลิงก์เข้าสู่ระบบหมดอายุ กรุณาเริ่มใหม่ในแท็บนี้")
    # ใช้รหัสจาก Google พร้อมตัวตรวจ PKCE เพื่อรับเซสชันจาก Supabase
    result = _auth(settings, "POST", "token", params={"grant_type": "pkce"},
                   body={"auth_code": code, "code_verifier": verifier})
    return _session(settings, result)


@st.cache_data(ttl=30, max_entries=4, show_spinner=False)
def provider_ready(project, publishable):
    # /settings exposes enabled providers without reading any user's session.
    try:
        response = requests.get(project + "/auth/v1/settings", headers={"apikey": publishable},
                                timeout=(4, 6), allow_redirects=False)
        return response.status_code == 200 and response.json().get("external", {}).get("google") is True
    except (requests.RequestException, ValueError, AttributeError):
        return False


def google_entry(settings, code=None):
    if not code and not provider_ready(settings["supabase_url"], settings["publishable_key"]):
        st.info("การเข้าสู่ระบบด้วย Google ยังไม่พร้อมใช้งาน คุณลองบันทึกมื้อในโหมดสาธิตได้")
        return None
    event = _BRIDGE(data={"project": settings["supabase_url"], "callback": bool(code)},
                    key="garden_google_callback" if code else "garden_google_start",
                    on_proof_change=lambda: None)
    proof = getattr(event, "proof", None)
    return exchange(settings, code, proof) if code and proof else None
