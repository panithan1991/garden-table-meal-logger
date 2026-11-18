"""Google OAuth via the app's dedicated Supabase project and PKCE."""
import re
from pathlib import Path

import streamlit as st
from streamlit.components.v2 import component

from accounts import AccountError, _auth, _session

_BRIDGE = component(
    "garden_google_login",
    html='<button type="button">เข้าสู่ระบบด้วย Google</button><span role="status" aria-live="polite"></span>',
    css="""button { background:#fff; color:#173520; border:1px solid #688773; border-radius:.65rem;
                   padding:.7em 1.25em; font:600 1rem system-ui; cursor:pointer; }
           button:hover {background:#f0f5ef} button:focus-visible {outline:3px solid #285b38}
           button:disabled {opacity:.65} span {display:block; margin-top:.5em; font:1rem system-ui;}""",
    js=(Path(__file__).resolve().parent / "assets" / "google-auth.js").read_text(encoding="utf-8"),
)


def exchange(settings, code, verifier):
    if (not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_.~-]{16,512}", code)
            or not isinstance(verifier, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", verifier)):
        raise AccountError("ลิงก์เข้าสู่ระบบหมดอายุ กรุณาเริ่มใหม่ในแท็บนี้")
    result = _auth(settings, "POST", "token", params={"grant_type": "pkce"},
                   body={"auth_code": code, "code_verifier": verifier})
    return _session(settings, result)


def google_entry(settings, code=None):
    event = _BRIDGE(data={"project": settings["supabase_url"], "callback": bool(code)},
                    key="garden_google_callback" if code else "garden_google_start",
                    on_proof_change=lambda: None)
    proof = getattr(event, "proof", None)
    return exchange(settings, code, proof) if code and proof else None
