"""Remembered browser sessions with expiring, encrypted server-side records."""
import hashlib
import json
import re
import secrets
import time
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pymongo.errors import PyMongoError
from streamlit.components.v2 import component

from accounts import AccountError, Session, SessionEnded, active_session
from meal_store import StorageError
from public_storage import DATABASE, atlas_client


SESSION_DAYS = 7
_BRIDGE = component(
    "garden_browser_session",
    html="<span hidden></span>",
    js=(Path(__file__).resolve().parent / "assets" / "browser-session.js").read_text(encoding="utf-8"),
)


def enabled(settings):
    return bool(settings.get("auth_ready") and settings.get("atlas_uri"))


def browser_sync(settings, command):
    event = _BRIDGE(
        data={"project": settings["supabase_url"], "command": command},
        key="garden_browser_session_bridge",
        on_sync_change=lambda: None,
    )
    result = getattr(event, "sync", None)
    return result if isinstance(result, dict) else None


def _credential(settings, marker):
    if not isinstance(marker, str) or not re.fullmatch(r"[0-9a-f]{64}", marker):
        raise SessionEnded("กรุณาเข้าสู่ระบบอีกครั้ง")
    key = bytes.fromhex(marker)
    # ฐานข้อมูลเก็บเพียงค่าแฮชสำหรับค้นหา และข้อมูลที่เข้ารหัสด้วยค่าของเบราว์เซอร์
    identity = hashlib.sha256(settings["supabase_url"].encode() + b"\0" + key).hexdigest()
    return identity, AESGCM(key)


def _seal(cipher, identity, session):
    nonce = secrets.token_bytes(12)
    data = json.dumps(asdict(session), separators=(",", ":")).encode()
    return nonce + cipher.encrypt(nonce, data, identity.encode())


def _unseal(cipher, identity, payload):
    try:
        return Session(**json.loads(cipher.decrypt(payload[:12], payload[12:], identity.encode())))
    except (InvalidTag, KeyError, TypeError, ValueError, UnicodeError):
        raise SessionEnded("กรุณาเข้าสู่ระบบอีกครั้ง") from None


@contextmanager
def _records(settings):
    try:
        with atlas_client(settings["atlas_uri"]) as client:
            yield client[DATABASE].browser_sessions
    except (PyMongoError, StorageError):
        raise AccountError("ติดต่อระบบจำการเข้าสู่ระบบไม่ได้ กรุณาลองอีกครั้ง") from None


def remember_browser(settings, session):
    marker = secrets.token_hex(32)
    identity, cipher = _credential(settings, marker)
    with _records(settings) as records:
        records.create_index("expires_at", expireAfterSeconds=0)
        records.insert_one({
            "_id": identity,
            "payload": _seal(cipher, identity, session),
            "expires_at": datetime.now(UTC) + timedelta(days=SESSION_DAYS),
        })
    return marker


def restore_browser(settings, marker):
    identity, cipher = _credential(settings, marker)
    with _records(settings) as records:
        for _ in range(5):
            now = datetime.now(UTC)
            live = {"_id": identity, "expires_at": {"$gt": now}}
            record = records.find_one(live, {"payload": 1})
            if not record:
                raise SessionEnded("การเข้าสู่ระบบที่จำไว้หมดอายุแล้ว")
            session = _unseal(cipher, identity, record["payload"])
            if time.time() < session.expires_at - 90:
                return active_session(settings, session)

            # ให้แท็บเดียวต่ออายุโทเคนในแต่ละครั้ง และไม่สร้างคืนหลังออกจากระบบ
            lease = secrets.token_hex(16)
            locked = records.update_one(
                {**live, "payload": record["payload"], "$or": [
                    {"lease_until": {"$exists": False}}, {"lease_until": {"$lte": now}},
                ]},
                {"$set": {"lease": lease, "lease_until": now + timedelta(seconds=55)}},
            )
            if locked.matched_count:
                owned = {"_id": identity, "lease": lease}
                try:
                    fresh = active_session(settings, session)
                    changed = records.update_one(
                        {**owned, "expires_at": {"$gt": datetime.now(UTC)}},
                        {"$set": {"payload": _seal(cipher, identity, fresh)},
                         "$unset": {"lease": "", "lease_until": ""}},
                    )
                    if not changed.matched_count:
                        raise SessionEnded("การเข้าสู่ระบบที่จำไว้สิ้นสุดแล้ว")
                    return fresh
                finally:
                    records.update_one(owned, {"$unset": {"lease": "", "lease_until": ""}})
            time.sleep(0.25)
    raise AccountError("อีกแท็บกำลังต่ออายุการเข้าสู่ระบบ กรุณาลองอีกครั้ง")


def forget_browser(settings, marker):
    identity, _ = _credential(settings, marker)
    with _records(settings) as records:
        records.delete_one({"_id": identity})
