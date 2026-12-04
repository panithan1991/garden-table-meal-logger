"""Authenticated summaries in Supabase and owner-scoped details in MongoDB Atlas."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

from pymongo import MongoClient, ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from accounts import AccountError, DEFAULT_ANALYSIS_MONTHLY_LIMIT, verified_user
from meal_store import NUTRIENTS, StorageError, _photo, _request, attach_photo, read_day, save_record, top_menus
from quota_budget import photo_limit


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


def _latest_menu_photo(collection, owner, meal_ids):
    # IDs come from saved SQL summaries, ordered newest first. Old meals may have no photo.
    for start in range(0, len(meal_ids), 100):
        query = {"_id": {"$in": meal_ids[start:start + 100]}, "summary.user_id": owner,
                 "details.photo_jpeg": {"$type": "string"}}
        with collection.find(query, {"_id": 0, "details.photo_jpeg": 1},
                             sort=[("summary.meal_date", -1), ("_id", -1)], batch_size=1) as matches:
            for document in matches:
                try:
                    return _photo(document["details"]["photo_jpeg"])
                except StorageError:
                    continue  # A damaged thumbnail should not hide an older valid one.
    return None


class PersonalStore:
    def __init__(self, settings, session, *, quota_info=None):
        self.settings = settings
        self.session = session
        self.monthly_limit = settings.get("analysis_monthly_limit", DEFAULT_ANALYSIS_MONTHLY_LIMIT)
        self.quota_info = quota_info

    def _photo_limit(self, month):
        make, _ = self.quota_info() if self.quota_info else (None, None)
        return photo_limit(self.monthly_limit, month, make)

    def _require_owner(self):
        try:
            owner, _ = verified_user(self.settings, self.session.access)
        except AccountError:
            raise StorageError("ยืนยันบัญชีไม่สำเร็จ กรุณาเข้าสู่ระบบอีกครั้ง") from None
        if owner != self.session.user_id:
            raise StorageError("ยืนยันเจ้าของสมุดมื้ออาหารไม่ได้")
        return owner

    def _sql_connection(self):
        endpoint = self.settings["supabase_url"] + "/rest/v1/personal_meal_logs"
        # ส่งโทเคนของผู้ใช้เพื่อให้ Supabase ตรวจสิทธิ์ระดับแถว
        headers = {"apikey": self.settings["publishable_key"],
                   "Authorization": "Bearer " + self.session.access}
        return endpoint, headers

    def _connections(self):
        endpoint, headers = self._sql_connection()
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

    def _analytics_rows(self, fields, filters=None):
        owner = self._require_owner()
        endpoint, headers = self._sql_connection()
        params = {"user_id": f"eq.{owner}", "select": ",".join(dict.fromkeys(("id", *fields))),
                  "order": "id.asc", "limit": 500, **(filters or {})}
        # อ่านเฉพาะฟิลด์สรุป เลื่อนหน้าด้วยรหัสมื้อเพื่อให้นับประวัติได้ครบ
        while True:
            rows = _request("GET", endpoint, headers, params=dict(params))
            if not rows:
                return
            for row in rows:
                yield {field: row[field] for field in fields}
            params["id"] = f"gt.{rows[-1]['id']}"

    def weekly_rows(self, end_day):
        end = date.fromisoformat(str(end_day))
        start = end - timedelta(days=6)
        return list(self._analytics_rows(
            ("meal_date", *NUTRIENTS),
            {"and": f"(meal_date.gte.{start},meal_date.lte.{end})"},
        ))

    def favorite_menus(self):
        return top_menus(self._analytics_rows(("menu_name",)))

    def recommendation_rows(self, end_day: date):
        """Rank using lightweight owner summaries; use their IDs to fetch selected photos."""
        return self._analytics_rows(("id", "meal_date", "menu_name", *NUTRIENTS),
                                    {"meal_date": f"lte.{end_day.isoformat()}"})

    def recommendation_photos(self, meal_ids_by_name):
        """Return at most one valid saved JPEG for each recommended historical dish."""
        if len(meal_ids_by_name) > 3:
            raise ValueError("Expected at most three recommended dishes")
        groups = {name: [value for value in ids if isinstance(value, str) and value]
                  for name, ids in meal_ids_by_name.items() if ids}
        if not any(groups.values()):
            return {}
        owner = self._require_owner()
        photos = {}
        try:
            with atlas_client(self.settings["atlas_uri"]) as client:
                for name, ids in groups.items():
                    photo = _latest_menu_photo(client[DATABASE].meal_details, owner, ids)
                    if photo:
                        photos[name] = photo
        except PyMongoError:
            raise StorageError("ยังอ่านรูปเมนูที่เคยบันทึกไม่ได้") from None
        return photos

    def behavior_rows(self, start_day: date | None, end_day: date):
        """Stream saved macros through the end date; no lower bound for all time."""
        end = end_day.isoformat()
        if start_day is None:
            filters = {"meal_date": f"lte.{end}"}
        else:
            filters = {"and": f"(meal_date.gte.{start_day.isoformat()},meal_date.lte.{end})"}
        return self._analytics_rows(("meal_date", "protein_g", "carbs_g", "fat_g"), filters)

    def add_photo(self, meal_id, photo):
        return attach_photo(meal_id, self._require_owner(), photo, self._connections, DATABASE)

    def monthly_quota(self):
        self._require_owner()
        month = _quota_month()
        try:
            with atlas_client(self.settings["atlas_uri"]) as client:
                record = client[DATABASE].vision_usage.find_one(
                    {"_id": month}, {"_id": 0, "total": 1}
                )
        except PyMongoError:
            raise StorageError("ตรวจโควตารายเดือนไม่ได้ กรุณาลองอีกครั้ง") from None
        return MonthlyQuota(limit=self._photo_limit(month), used=record["total"] if record else 0)

    def reserve(self):
        """Reserve each attempted Make invocation atomically before transmitting the photo."""
        if not self.settings.get("live_enabled"):
            raise StorageError("การวิเคราะห์ภาพยังไม่เปิดใช้งาน")
        self._require_owner()
        month = _quota_month()
        limit = self._photo_limit(month)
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
                    {"_id": month, "total": {"$lt": limit}},
                    {"$inc": {"total": 1}},
                    projection={"_id": 0, "total": 1},
                    return_document=ReturnDocument.AFTER,
                )
        except PyMongoError:
            raise StorageError("ตรวจโควตารายเดือนไม่ได้ กรุณาลองอีกครั้ง") from None
        if reserved is None:
            raise MonthlyQuotaExceeded("โควตาวิเคราะห์รูปรายเดือนหมดแล้ว")
        return MonthlyQuota(limit=limit, used=reserved["total"])
