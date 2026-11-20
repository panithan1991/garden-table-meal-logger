"""Daily journal rows, plus a read-only spread for the first visit in demo mode."""

import base64
from functools import lru_cache
from html import escape
from pathlib import Path

import streamlit as st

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


@lru_cache(maxsize=2)
def _thumbnail(filename):
    mime = {"demo-chicken.webp": "image/webp", "banana.jpg": "image/jpeg", "apple.png": "image/png"}[filename]
    encoded = base64.b64encode((ASSETS / filename).read_bytes()).decode("ascii")
    return f'<img class="gj-thumb" alt="" src="data:{mime};base64,{encoded}">'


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
        photo = _thumbnail(thumbnail) if thumbnail in {"banana.jpg", "apple.png", "demo-chicken.webp"} else ""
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
