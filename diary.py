"""Daily journal rows, plus a read-only spread for the first visit in demo mode."""

import base64
import io
import json
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st
from PIL import Image

from nutrition import estimate, sample_result
from meal_store import StorageError, _photo


ASSETS = Path(__file__).resolve().parent / "assets"


def example_meals():
    """Illustrations for the dashboard only; never pass these rows to storage."""
    apple = estimate(sample_result(), {}, demo=True)
    return [
        {
            "menu_name": "ข้าวไก่ย่าง", "meal_type": "มื้อกลางวัน",
            "total_calories": 605, "protein_g": 39.71, "carbs_g": 69.05, "fat_g": 17.61,
            "illustrative_ingredients": "ข้าวกล้อง ไก่ย่าง แตงกวา กะหล่ำปลีม่วง และน้ำปรุงรส",
            "thumbnail": "demo-chicken.webp",
        },
        {**apple, "meal_type": "ของว่าง", "thumbnail": "apple.png"},
    ]


@lru_cache(maxsize=3)
def demo_thumbnail_url(filename):
    mime = {"demo-chicken.webp": "image/webp", "banana.jpg": "image/jpeg", "apple.png": "image/png"}.get(filename)
    if not mime:
        return ""
    encoded = base64.b64encode((ASSETS / filename).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


# The rows follow the physical layout of the shipped photo sheet.
MENU_PHOTO_TILES = (
    ("ข้าวไก่ย่าง", "สุกี้น้ำเต้าหู้", "ข้าวปลาเผา"),
    ("โจ๊กหมูใส่ไข่", "ข้าวกะเพราไก่", "ก๋วยเตี๋ยวน้ำไก่ฉีก"),
    ("ข้าวผัดกุ้ง", "ข้าวผัดผักรวมเต้าหู้", "ข้าวลาบไก่"),
    ("ข้าวต้มปลา", "ข้าวไข่เจียวหมูสับ", "ขนมจีนน้ำยาปลา"),
)


@lru_cache(maxsize=12)
def _catalog_photo(row, column):
    """Only public catalog tiles are cached. Each card receives its own small image."""
    with Image.open(ASSETS / "next-meal-menu.webp") as sheet:
        width, height = sheet.size
        tile = sheet.crop((column * width // 3, row * height // 4,
                           (column + 1) * width // 3, (row + 1) * height // 4))
        tile.thumbnail((640, 480))
        output = io.BytesIO()
        tile.save(output, format="WEBP", quality=85)
    return "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode("ascii")


@lru_cache(maxsize=1)
def _catalog_photo_credits():
    return json.loads((ASSETS / "next-meal-photo-credits.json").read_text(encoding="utf-8"))


def _catalog_photo_caption(name):
    credit = _catalog_photo_credits()[name]
    source = escape(credit["source"], quote=True)
    license_url = escape(credit["license_url"], quote=True)
    license_name = escape(credit["license"])
    detail = escape(
        f'{credit["title"]} · {credit["author"]} · {credit["note"]} · {credit["changes"]}',
        quote=True,
    )
    return (
        f'ภาพประกอบ · <a href="{source}" title="{detail}" aria-label="{detail}" '
        f'target="_blank" rel="noopener noreferrer">เครดิต</a> · '
        f'<a href="{license_url}" target="_blank" rel="noopener noreferrer">{license_name}</a>'
    )


def recommendation_picture(name, *, saved_jpeg=None, demo_filename=None):
    src, label = "", ""
    if saved_jpeg:
        try:
            src = "data:image/jpeg;base64," + _photo(saved_jpeg)
            label = "รูปจากบันทึก"
        except StorageError:
            pass
    if not src and demo_filename:
        src = demo_thumbnail_url(demo_filename)
        label = "ภาพจากสมุดสาธิต"
    if not src:
        for row, names in enumerate(MENU_PHOTO_TILES):
            if name in names:
                src = _catalog_photo(row, names.index(name))
                label = _catalog_photo_caption(name)
                break
    if not src:
        return '<div class="next-meal-no-photo">ยังไม่มีรูปสำหรับเมนูนี้</div>'
    return (f'<figure class="next-meal-photo"><img src="{src}" alt="{escape(name, quote=True)}">'
            f'<figcaption>{label}</figcaption></figure>')


def _ingredients(row):
    if "illustrative_ingredients" in row:
        return f'<p>{escape(row["illustrative_ingredients"])}</p><small>ค่าประมาณสำหรับแสดงตัวอย่าง</small>'
    lines = []
    for ingredient in row.get("ingredients") or []:
        name = escape(ingredient["item"])
        fdc_id = str(ingredient.get("fdc_id", ""))
        if fdc_id.isascii() and fdc_id.isdecimal():
            url = f"https://fdc.nal.usda.gov/food-details/{fdc_id}/nutrients"
            food = escape(str(ingredient.get("usda_food") or fdc_id))
            name += f' · <a href="{url}" target="_blank" rel="noopener noreferrer">USDA · {food}</a>'
        grams = float(ingredient["grams"])
        lines.append(f"<tr><td>{name}</td><td>{grams:g}</td></tr>")
    if not lines:
        return "<p>มื้อนี้ยังไม่มีรายละเอียดวัตถุดิบ</p>"
    return ("<table><thead><tr><th scope='col'>วัตถุดิบ</th><th scope='col'>ปริมาณที่กิน (กรัม)</th>"
            "</tr></thead><tbody>" + "".join(lines) + "</tbody></table>")


def show_meals(rows, *, demo):
    items = []
    for row in rows:
        thumbnail = row.get("thumbnail") if demo else None
        src = demo_thumbnail_url(thumbnail) if thumbnail else ""
        photo = f'<img class="gj-thumb" alt="" src="{src}">' if src else ""
        if not demo and row.get("photo_jpeg"):
            try:
                encoded = _photo(row["photo_jpeg"])
                photo = f'<img class="gj-thumb" alt="รูปอาหาร" src="data:image/jpeg;base64,{encoded}">'
            except StorageError:
                pass
        attribution = ""
        if thumbnail == "banana.jpg":
            attribution = ('<small><a href="https://commons.wikimedia.org/wiki/File:Banana-Single.jpg">'
                           'ภาพกล้วยโดย Evan-Amos</a> · <a href="https://creativecommons.org/licenses/by-sa/3.0/">'
                           'CC BY-SA 3.0</a></small>')
        name, kind = escape(row["menu_name"]), escape(row["meal_type"])
        kcal = float(row["total_calories"])
        items.append(
            f'<details class="gt-meal"><summary>{photo}<span class="gt-meal-title"><strong>{name}</strong>'
            f'<small>{kind}</small></span><span class="gt-meal-kcal">{kcal:,.0f} kcal</span>'
            f'<span class="gt-chevron" aria-hidden="true">›</span>'
            f'</summary><div class="gt-detail">{_ingredients(row)}{attribution}</div></details>'
        )
    st.html('<div class="gt-meals" lang="th">' + "".join(items) + '</div>')
