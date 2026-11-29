"""Meal Logger branding and nutrition views shared by the public app and local lab."""

from base64 import b64encode
from functools import lru_cache
from pathlib import Path

import streamlit as st


APP_NAME = "Meal Logger"
ASSETS = Path(__file__).resolve().parent / "assets"
MONTHS = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
          "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")
WEEKDAYS = ("จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์")
MACROS = (("protein_g", "โปรตีน"), ("carbs_g", "คาร์บ"), ("fat_g", "ไขมัน"))


@lru_cache(maxsize=2)
def _data_url(name, mime):
    encoded = b64encode((ASSETS / name).read_bytes()).decode("ascii")
    return f"data:{mime};base64,{encoded}"


def apply_theme():
    # โหลดฟอนต์จากไฟล์ของโปรเจกต์เพื่อให้มือถือและคอมแสดงภาษาไทยในรูปแบบเดียวกัน
    font = _data_url("noto-sans-thai.ttf", "font/ttf")
    st.html(f"<style>@font-face{{font-family:'Garden Thai';font-style:normal;font-weight:100 900;"
            f"font-display:swap;src:url('{font}') format('truetype');}}</style>")
    st.html(ASSETS / "garden.css")


def thai_date(day):
    return f"วัน{WEEKDAYS[day.weekday()]}ที่ {day.day} {MONTHS[day.month - 1]} {day.year + 543}"


def brand():
    leaves = _data_url("meal-leaves.webp", "image/webp")
    st.html(f'<div class="gt-brand"><img src="{leaves}" alt=""><span lang="en">{APP_NAME}</span></div>')


def profile_initial(name):
    # CSS accepts a numeric Unicode escape. An account name never becomes raw CSS.
    first = name.strip()[:1].upper()[:1] or "•"
    st.html(f'<style>:root{{--gt-initial:"\\{ord(first):x} ";}}</style>')


def masthead(day, demo):
    brand()
    st.caption(f'{thai_date(day)} · {"ข้อมูลตัวอย่าง" if demo else "สมุดมื้ออาหารส่วนตัว"}')


def _number(value):
    return f"{value:,.1f}".rstrip("0").rstrip(".")


def summary(totals, goals):
    # จำนวนและร้อยละมาจากมื้อรวมของวันที่เลือก ค่าจริงยังแสดงได้แม้เกินเป้าหมาย
    energy, target = totals["total_calories"], goals["total_calories"]
    fraction = 100 * energy / target
    rows = []
    for key, label in MACROS:
        amount, goal = totals[key], goals[key]
        percent = 100 * amount / goal
        rows.append(f"""
          <div class="gt-macro gt-{key}">
            <b>{label}</b>
            <progress class="gt-track" max="100" value="{max(0, min(100, percent)):.4f}"
                      aria-label="{label}" aria-valuetext="{_number(amount)} จาก {_number(goal)} กรัม"></progress>
            <span class="gt-value">{_number(amount)} / {_number(goal)} g</span>
            <span class="gt-percent">{percent:.0f}%</span>
          </div>""")
    st.html(f"""
      <section class="gt-nutrition" aria-label="พลังงานและสารอาหารเทียบกับเป้าหมาย" lang="th">
        <div class="gt-energy"><div class="gt-ring" style="--pct:{max(0, min(100, fraction)):.4f}%">
          <div class="gt-ring-core">
            <span>พลังงาน</span><strong>{_number(energy)}</strong><small>/ {_number(target)} kcal</small>
            <em>{fraction:.0f}%</em>
          </div>
        </div></div>
        <div class="gt-macros">{''.join(rows)}</div>
      </section>""")


def meal_heading(day, today):
    title = "มื้ออาหารวันนี้" if day == today else "มื้ออาหารที่บันทึก"
    st.html(f'<h2 class="gt-meals-heading" lang="th">{title}</h2>')
