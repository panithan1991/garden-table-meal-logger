"""Editorial layout for the meal journal, using locally bundled photography."""

from base64 import b64encode
from functools import lru_cache
from pathlib import Path

import streamlit as st


ASSETS = Path(__file__).resolve().parent / "assets"
MONTHS = ("ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.",
          "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค.")
MACROS = (
    ("protein_g", "โปรตีน", "gj-protein"),
    ("carbs_g", "คาร์บ", "gj-carbs"),
    ("fat_g", "ไขมัน", "gj-fat"),
)


@lru_cache(maxsize=2)
def _webp(name):
    encoded = b64encode((ASSETS / name).read_bytes()).decode("ascii")
    return "data:image/webp;base64," + encoded


def apply_theme():
    st.html(ASSETS / "garden.css")
    photo = _webp("meal-journal-hero.webp")
    st.html(f"<style>.st-key-garden_hero {{ background-image: url('{photo}'); }}</style>")


def masthead(day, demo):
    date_label = f"{day.day} {MONTHS[day.month - 1]} {day.year + 543}"
    mode = "ข้อมูลตัวอย่าง" if demo else "ข้อมูลจริง"
    leaves = _webp("meal-leaves.webp")
    st.html(f"""
        <header class="gj-masthead" lang="th">
          <div class="gj-brand"><img src="{leaves}" alt="">
            <span lang="en">AI Meal Logger</span></div>
          <span class="gj-rule" aria-hidden="true"></span>
          <time datetime="{day.isoformat()}">{date_label}</time>
          <span class="gj-mode">{mode}</span>
        </header>
    """)


def hero(day, today, on_record):
    title = "โภชนาการวันนี้" if day == today else "โภชนาการรายวัน"
    with st.container(key="garden_hero", gap="small"):
        st.html(f'<h1 class="gj-hero-title" lang="th">{title}</h1>')
        st.button("บันทึกมื้ออาหาร", icon=":material/add:", key="garden_record_button",
                  on_click=on_record)


def _number(value):
    return f"{value:,.1f}".rstrip("0").rstrip(".")


def _bar(label, value, goal, unit, style):
    portion = min(max(value / goal, 0), 1)
    readable = f"{label} {_number(value)} จาก {_number(goal)} {unit}"
    return (f'<progress class="gj-bar {style}" max="1" value="{portion:.6f}" '
            f'aria-label="{readable}" aria-valuetext="{readable}"></progress>')


def summary(totals, goals):
    value, target = totals["total_calories"], goals["total_calories"]
    macro_rows = []
    for key, label, style in MACROS:
        amount, goal = totals[key], goals[key]
        macro_rows.append(f"""
            <div class="gj-macro">
              <span class="gj-macro-label">{label}</span>
              {_bar(label, amount, goal, "กรัม", style)}
              <span class="gj-macro-amount">{_number(amount)} / {_number(goal)} g</span>
            </div>
        """)
    st.html(f"""
        <section class="gj-summary" aria-label="พลังงานและสารอาหารเทียบกับเป้าหมาย" lang="th">
          <div class="gj-energy">
            <div class="gj-energy-value">
              <strong>{_number(value)}</strong><span>/ {_number(target)} kcal</span>
            </div>
            {_bar("พลังงาน", value, target, "กิโลแคลอรี", "gj-calories")}
          </div>
          <div class="gj-macros">{''.join(macro_rows)}</div>
        </section>
    """)


def meal_heading(day, today):
    title = "มื้ออาหารวันนี้" if day == today else "มื้ออาหารที่บันทึก"
    st.html(f'<h2 class="gj-meal-heading" lang="th">{title}<span class="gj-rule"></span></h2>')
