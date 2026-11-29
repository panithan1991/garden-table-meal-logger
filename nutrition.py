"""Photo validation, Make Vision and USDA nutrition estimates."""
import base64
import io
import json
import math
import re
from functools import lru_cache

import requests
from PIL import Image, ImageOps


NUTRIENTS = {"total_calories": (1008, "KCAL"), "protein_g": (1003, "G"),
             "carbs_g": (1005, "G"), "fat_g": (1004, "G")}
BANANA = {"total_calories": 89.0, "protein_g": 1.09, "carbs_g": 22.84, "fat_g": 0.33}
APPLE = {"total_calories": 52.0, "protein_g": 0.26, "carbs_g": 13.81, "fat_g": 0.17}
FDC = "https://api.nal.usda.gov/fdc/v1"


class NutritionReferenceError(ValueError):
    """A nutrition reference could not be retrieved or matched."""


class ImageInputError(ValueError):
    """A photo validation message that can be shown directly in the journal."""


# จัดภาพให้มีขนาดและรูปแบบเดียวกันก่อนส่งไป Make
def prepare_image(raw):
    unreadable_message = "เปิดรูปนี้ไม่ได้ กรุณาเลือกไฟล์ JPG หรือ PNG ที่เปิดดูได้ในเครื่อง"
    if not raw:
        raise ImageInputError(unreadable_message)
    if len(raw) > 8 * 1024**2:
        raise ImageInputError("รูปมีขนาดเกิน 8 MB กรุณาลดขนาดไฟล์แล้วเลือกอีกครั้ง")
    resolution_message = "รูปมีความละเอียดเกิน 20 ล้านพิกเซล กรุณาย่อความกว้างและความสูงของรูปแล้วเลือกอีกครั้ง"
    try:
        with Image.open(io.BytesIO(raw)) as original:
            if original.format not in {"JPEG", "PNG"}:
                raise ImageInputError("กรุณาแปลงรูปเป็น JPG หรือ PNG แล้วเลือกไฟล์ที่แปลงแล้ว")
            if original.width * original.height > 20_000_000:
                raise ImageInputError(resolution_message)
            image = ImageOps.exif_transpose(original).convert("RGB")
            image.thumbnail((960, 960))
            output = io.BytesIO()
            image.save(output, format="JPEG", quality=82, optimize=True)
            return output.getvalue()
    except Image.DecompressionBombError:
        raise ImageInputError(resolution_message) from None
    except (OSError, SyntaxError):
        raise ImageInputError(unreadable_message) from None


def sample_result():
    return {"menu_name": "แอปเปิล", "ingredients": [
        {"item": "แอปเปิลสดพร้อมเปลือก ส่วนที่กินได้", "grams": 100.0, "usda_query": "Apples, raw, with skin"}]}


def analyze(jpeg, settings):
    url = settings["make_url"]
    if not settings["live_enabled"] or not re.fullmatch(r"https://hook\.[a-z0-9-]+\.make\.com/[A-Za-z0-9_-]+", url):
        raise ValueError("Configure the dedicated free meal webhook first.")
    try:
        # แปลงภาพ JPEG เป็น Base64 เพื่อใส่ในคำขอ JSON
        response = requests.post(url, headers={"x-make-apikey": settings["make_key"]},
                                 json={"mime_type": "image/jpeg", "image_base64": base64.b64encode(jpeg).decode("ascii")},
                                 timeout=(8, 175), allow_redirects=False)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError):
        raise ValueError("Make has not returned a valid JSON result.") from None
    # ถ้า Make ส่งคำตอบเต็มของ Gemini ให้ดึงข้อความ JSON ข้างใน
    if isinstance(data, dict) and "candidates" in data:
        try:
            data = json.loads(data["candidates"][0]["content"]["parts"][0]["text"])
        except (KeyError, IndexError, TypeError, ValueError):
            raise ValueError("Gemini did not return a valid food analysis.") from None
    if not isinstance(data, dict) or not isinstance(data.get("menu_name"), str) or not data["menu_name"].strip():
        raise ValueError("Invalid meal response.")
    items = data.get("ingredients")
    if not isinstance(items, list) or not 1 <= len(items) <= 12:
        raise ValueError("No identifiable meal or too many ingredients for the prototype.")
    for item in items:
        if not isinstance(item, dict) or any(not isinstance(item.get(k), str) or not 0 < len(item[k].strip()) <= 160 for k in ("item","usda_query")):
            raise ValueError("Incomplete ingredient description.")
        grams = item.get("grams")
        if type(grams) not in (int, float) or not math.isfinite(grams) or not 0 < grams <= 10000:
            raise ValueError("Invalid portion estimate.")
    return {"menu_name": data["menu_name"].strip()[:160], "ingredients": items}


def _usda_get(path, key, **params):
    try:
        response = requests.get(f"{FDC}/{path}", params={**params, "api_key": key or "DEMO_KEY"},
                                timeout=(6, 20), allow_redirects=False)
        response.raise_for_status()
        return response.json()
    except requests.HTTPError as error:
        if error.response is not None and error.response.status_code == 429:
            raise NutritionReferenceError(
                "USDA จำกัดจำนวนคำขอชั่วคราว กรุณารอให้โควตากลับมา หรือให้ผู้ดูแลตั้งค่า USDA API key ฟรี"
            ) from None
        raise NutritionReferenceError("USDA ตอบกลับผิดพลาด กรุณาลองใหม่ภายหลัง") from None
    except (ValueError, requests.RequestException):
        raise NutritionReferenceError("ติดต่อข้อมูลโภชนาการของ USDA ไม่สำเร็จ กรุณาลองใหม่ภายหลัง") from None


@lru_cache(maxsize=128)
def _reference(query, key):
    words = re.findall(r"[a-z]+", query.lower())
    if set(words) & {"banana", "bananas"} and set(words) <= {"banana","bananas","raw","fresh","ripe","peeled","fruit"}:
        fdc_id = 173944
    else:
        results = _usda_get("foods/search", key, query=query, dataType="Foundation,SR Legacy", pageSize=1)
        if not results.get("foods"):
            raise NutritionReferenceError(f"ไม่พบข้อมูลอ้างอิง USDA สำหรับ {query} กรุณาตรวจรายการวัตถุดิบ")
        fdc_id = int(results["foods"][0]["fdcId"])
    food = _usda_get(f"food/{fdc_id}", key)
    per100 = {}
    for name, (nutrient_id, unit) in NUTRIENTS.items():
        ids = (nutrient_id, 2048, 2047) if name == "total_calories" else (nutrient_id,)
        for candidate in ids:
            match = next((x for x in food["foodNutrients"] if x.get("nutrient", {}).get("id") == candidate
                          and x["nutrient"].get("unitName","").upper() == unit and x.get("amount") is not None), None)
            if match is not None:
                per100[name] = float(match["amount"])
                break
        if name not in per100:
            raise NutritionReferenceError(f"ข้อมูล USDA สำหรับ {query} ไม่ครบ กรุณาตรวจรายการวัตถุดิบ")
    return fdc_id, food["description"], per100


def estimate(analysis, settings, demo=False):
    totals = dict.fromkeys(NUTRIENTS, 0.0)
    details = []
    for item in analysis["ingredients"]:
        grams = float(item["grams"])
        if not math.isfinite(grams) or not 0 < grams <= 10000:
            raise ValueError("Invalid ingredient weight.")
        if demo:
            if item["usda_query"] == "Apples, raw, with skin":
                fdc_id, description, per100 = 171688, "Apples, raw, with skin", APPLE
            elif item["usda_query"] == "Bananas, raw":
                fdc_id, description, per100 = 173944, "Bananas, raw", BANANA
            else:
                raise ValueError("This offline reference is for the sample fruit.")
        else:
            fdc_id, description, per100 = _reference(item["usda_query"], settings.get("usda_key",""))
        # ปรับค่าอ้างอิงต่อ 100 กรัมตามน้ำหนักที่กินจริง
        contribution = {k: per100[k] * grams / 100 for k in totals}
        for nutrient, value in contribution.items():
            totals[nutrient] += value
        details.append({"item": item["item"], "grams": grams, "fdc_id": fdc_id, "usda_food": description,
                        "per_100g": per100, **{k: round(v, 2) for k,v in contribution.items()}})
    return {"menu_name": analysis["menu_name"], "ingredients": details, **{k: round(v, 2) for k,v in totals.items()}}


