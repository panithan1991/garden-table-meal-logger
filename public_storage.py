"""Authenticated summaries in Supabase and owner-scoped details in MongoDB Atlas."""
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

from pymongo import MongoClient
from pymongo.errors import PyMongoError

from accounts import AccountError, verified_user
from meal_store import StorageError, attach_photo, read_day, save_record


DATABASE = "dads5001_meal_logger"
USER_CALLS_PER_DAY = 2
APP_CALLS_PER_MONTH = 40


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

    def reserve(self):
        """Reserve each attempted Make invocation atomically before transmitting the photo."""
        if not self.settings.get("live_enabled"):
            raise StorageError("การวิเคราะห์ภาพยังไม่เปิดใช้งาน")
        owner = self._require_owner()
        today = datetime.now(ZoneInfo("Asia/Bangkok")).date()
        month, field = today.strftime("%Y-%m"), f"members.{today.day:02d}.{owner}"
        try:
            with atlas_client(self.settings["atlas_uri"]) as client:
                quotas = client[DATABASE].vision_usage
                quotas.update_one({"_id": month}, {"$setOnInsert": {"total": 0}}, upsert=True)
                reserved = quotas.update_one(
                    {"_id": month, "total": {"$lt": APP_CALLS_PER_MONTH},
                     "$or": [{field: {"$exists": False}}, {field: {"$lt": USER_CALLS_PER_DAY}}]},
                    {"$inc": {"total": 1, field: 1}},
                )
        except PyMongoError:
            raise StorageError("ตรวจโควตาฟรีไม่ได้ กรุณาลองใหม่ภายหลัง") from None
        if not reserved.modified_count:
            raise StorageError("ใช้สิทธิ์วิเคราะห์ครบแล้ว คุณยังเปิดประวัติมื้ออาหารได้")
