"""Immutable meal records shared by the standalone lab and authenticated journal."""
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from uuid import UUID

import requests
from pymongo.errors import DuplicateKeyError, PyMongoError


NUTRIENTS = ("total_calories", "protein_g", "carbs_g", "fat_g")
SUMMARY_FIELDS = ("id", "user_id", "meal_date", "meal_type", "menu_name", *NUTRIENTS)


class StorageError(RuntimeError):
    """A status message safe to show in the app without exposing credentials."""


def _summary(meal):
    try:
        result = {key: meal[key] for key in SUMMARY_FIELDS}
        result["id"] = str(UUID(str(result["id"])))
        result["meal_date"] = date.fromisoformat(str(result["meal_date"])).isoformat()
        for key in ("user_id", "meal_type", "menu_name"):
            if not isinstance(result[key], str) or not result[key].strip():
                raise ValueError
        for key in NUTRIENTS:
            value = Decimal(str(result[key]))
            if not value.is_finite() or value < 0 or value > Decimal("9999.99"):
                raise ValueError
            result[key] = float(value.quantize(Decimal(".01"), rounding=ROUND_HALF_UP))
        return result
    except (ValueError, KeyError, InvalidOperation, TypeError):
        raise StorageError("ข้อมูลประจำมื้อหรือยอดสารอาหารไม่ครบหรืออยู่นอกช่วงที่เก็บได้") from None


def _request(method, endpoint, headers, **kwargs):
    try:
        response = requests.request(method, endpoint, headers=headers, timeout=(5, 15),
                                    allow_redirects=False, **kwargs)
    except requests.RequestException:
        raise StorageError("ติดต่อ Supabase ไม่สำเร็จ ตรวจการเชื่อมต่อแล้วลองด้วยรหัสมื้อเดิม") from None
    if response.status_code not in (200, 201, 204):
        raise StorageError(f"Supabase ตอบ HTTP {response.status_code} กรุณาตรวจสิทธิ์และตารางสรุปมื้ออาหาร")
    if method == "GET":
        try:
            rows = response.json()
        except ValueError:
            rows = None
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise StorageError("อ่านผลลัพธ์จาก Supabase ไม่สำเร็จ")
        return rows


def _join(row, document):
    if (document is None or row.get("mongo_detail_id") != document["_id"]
            or _summary(row) != document["summary"]):
        raise StorageError("ข้อมูลมื้อในสองฐานยังไม่ตรงกัน กรุณาตรวจรหัสมื้อก่อนลองใหม่")
    meal = {**document["details"], **_summary(row)}
    if row.get("created_at"):
        meal["created_at"] = row["created_at"]
    return meal


def save_record(meal, owner, connections, database):
    """Insert immutable details first, then summary, then independently read both stores."""
    summary = _summary(meal)
    if summary["user_id"] != owner:
        raise StorageError("เจ้าของมื้อไม่ตรงกับบัญชีที่เข้าสู่ระบบ")
    items = meal.get("ingredients")
    if not isinstance(items, list) or not items or any(not isinstance(x, dict) for x in items):
        raise StorageError("กรุณาใส่รายละเอียดวัตถุดิบของมื้ออาหาร")
    details = {"ingredients": items}
    if "health_advice" in meal:
        details["health_advice"] = meal["health_advice"]
    meal_id = summary["id"]
    document = {"_id": meal_id, "summary": summary, "details": details}
    endpoint, headers, client = connections()
    try:
        with client:
            collection = client[database].meal_details
            try:
                collection.insert_one(document)
            except DuplicateKeyError:
                if collection.find_one({"_id": meal_id, "summary.user_id": owner}) != document:
                    raise StorageError("รหัสมื้อนี้มีข้อมูลอื่นอยู่แล้ว กรุณาตรวจรหัสและรายการเดิม")
            _request("POST", endpoint, {**headers, "Prefer": "resolution=ignore-duplicates,return=minimal"},
                     params={"on_conflict": "id"}, json={**summary, "mongo_detail_id": meal_id})
            rows = _request("GET", endpoint, headers, params={"id": f"eq.{meal_id}", "user_id": f"eq.{owner}", "select": "*"})
            if len(rows) != 1:
                raise StorageError("ยังไม่พบแถวที่บันทึกใน Supabase")
            return _join(rows[0], collection.find_one({"_id": meal_id, "summary.user_id": owner}))
    except PyMongoError:
        raise StorageError("ติดต่อฐานข้อมูล MongoDB สำหรับมื้อนี้ไม่ได้") from None


def read_day(user_id, meal_date, connections, database):
    """Return meals for one user/day after matching SQL totals with the Mongo documents."""
    endpoint, headers, client = connections()
    params = {"user_id": f"eq.{user_id}", "meal_date": f"eq.{meal_date}",
              "order": "created_at.asc,id.asc", "select": "*", "limit": 100}
    meals = []
    try:
        with client:
            collection = client[database].meal_details
            while True:
                rows = _request("GET", endpoint, headers, params={**params, "offset": len(meals)})
                if not rows:
                    break
                ids = [row.get("mongo_detail_id") for row in rows]
                documents = {doc["_id"]: doc for doc in collection.find({"_id": {"$in": ids}, "summary.user_id": user_id})}
                meals.extend(_join(row, documents.get(row.get("mongo_detail_id"))) for row in rows)
                if len(rows) < 100:
                    break
    except PyMongoError:
        raise StorageError("อ่านรายละเอียดมื้อจาก MongoDB ไม่ได้") from None
    return meals
