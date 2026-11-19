"""Authenticated summaries in Supabase and owner-scoped details in MongoDB Atlas."""
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

from pymongo import MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from accounts import AccountError, DEFAULT_ANALYSIS_MONTHLY_LIMIT, verified_user
from meal_store import StorageError, attach_photo, read_day, save_record


DATABASE = "dads5001_meal_logger"


@dataclass(frozen=True)
class MonthlyQuota:
    limit: int
    used: int

    @property
    def remaining(self):
        return max(0, self.limit - self.used)


class MonthlyQuotaExceeded(StorageError):
    """Another request may have taken the last available analysis."""


def _quota_month():
    return datetime.now(ZoneInfo("Asia/Bangkok")).strftime("%Y-%m")


def atlas_client(uri):
    try:
        parsed = urlsplit(uri)
        query = dict(parse_qsl(parsed.query, strict_parsing=True))
        if (parsed.scheme != "mongodb+srv" or not parsed.hostname
                or not parsed.hostname.endswith(".mongodb.net") or not parsed.username or not parsed.password
                or parsed.port is not None or parsed.path not in ("", "/", f"/{DATABASE}")
                or parsed.fragment or not set(query) <= {"retryWrites", "w", "appName", "authSource"}
                or query.get("authSource", "admin") != "admin"):
            raise ValueError
        return MongoClient(uri, tls=True, serverSelectionTimeoutMS=6000, connectTimeoutMS=5000,
                           socketTimeoutMS=8000)
    except (ValueError, PyMongoError, TypeError):
        raise StorageError("ยังเชื่อมฐานรายละเอียดบนคลาวด์ไม่ได้ กรุณาตรวจการตั้งค่า Atlas") from None


class PersonalStore:
    def __init__(self, settings, session):
        self.settings = settings
        self.session = session
        self.monthly_limit = settings.get("analysis_monthly_limit", DEFAULT_ANALYSIS_MONTHLY_LIMIT)

    def _require_owner(self):
        try:
            owner, _ = verified_user(self.settings, self.session.access)
        except AccountError:
            raise StorageError("ยืนยันบัญชีไม่สำเร็จ กรุณาเข้าสู่ระบบอีกครั้ง") from None
        if owner != self.session.user_id:
            raise StorageError("ยืนยันเจ้าของสมุดมื้ออาหารไม่ได้")
        return owner

    def _connections(self):
        endpoint = self.settings["supabase_url"] + "/rest/v1/personal_meal_logs"
        # ส่งโทเคนของผู้ใช้เพื่อให้ Supabase ตรวจสิทธิ์ระดับแถว
        headers = {"apikey": self.settings["publishable_key"],
                   "Authorization": "Bearer " + self.session.access}
        return endpoint, headers, atlas_client(self.settings["atlas_uri"])

    def save(self, meal):
        owner = self._require_owner()
        name = meal.get("menu_name")
        if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 160
                or meal.get("meal_type") not in {"มื้อเช้า", "มื้อกลางวัน", "มื้อเย็น", "ของว่าง"}):
            raise StorageError("กรุณาตรวจชื่อเมนูและประเภทมื้ออาหาร")
        return save_record(meal, owner, self._connections, DATABASE)

    def read(self, day):
        return read_day(self._require_owner(), day, self._connections, DATABASE)

    def add_photo(self, meal_id, photo):
        return attach_photo(meal_id, self._require_owner(), photo, self._connections, DATABASE)

    def monthly_quota(self):
        self._require_owner()
        try:
            with atlas_client(self.settings["atlas_uri"]) as client:
                record = client[DATABASE].vision_usage.find_one(
                    {"_id": _quota_month()}, {"_id": 0, "total": 1}
                )
        except PyMongoError:
            raise StorageError("ตรวจโควตารายเดือนไม่ได้ กรุณาลองอีกครั้ง") from None
        return MonthlyQuota(limit=self.monthly_limit, used=record["total"] if record else 0)

    def reserve(self):
        """Reserve each attempted Make invocation atomically before transmitting the photo."""
        if not self.settings.get("live_enabled"):
            raise StorageError("การวิเคราะห์ภาพยังไม่เปิดใช้งาน")
        self._require_owner()
        month = _quota_month()
        try:
            with atlas_client(self.settings["atlas_uri"]) as client:
                quotas = client[DATABASE].vision_usage
                try:
                    quotas.update_one({"_id": month}, {"$setOnInsert": {"total": 0}}, upsert=True)
                except DuplicateKeyError:
                    # อีกคำขอสร้างตัวนับของเดือนนี้พร้อมกัน
                    pass
                # ตรวจยอดรวมและจองสิทธิ์ในการเขียนครั้งเดียว
                reserved = quotas.find_one_and_update(
                    {"_id": month, "total": {"$lt": self.monthly_limit}},
                    {"$inc": {"total": 1}},
                    projection={"_id": 0, "total": 1},
                    return_document=ReturnDocument.AFTER,
                )
        except PyMongoError:
            raise StorageError("ตรวจโควตารายเดือนไม่ได้ กรุณาลองอีกครั้ง") from None
        if reserved is None:
            raise MonthlyQuotaExceeded("โควตาวิเคราะห์รูปรายเดือนของ Garden Table หมดแล้ว")
        return MonthlyQuota(limit=self.monthly_limit, used=reserved["total"])
