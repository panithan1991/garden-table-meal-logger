"""Diary insights built from the current member's recorded meals."""

from datetime import timedelta
from decimal import Decimal
from html import escape

import streamlit as st

from diary import demo_thumbnail_url
from garden import MACROS, MONTHS
from meal_store import StorageError, _photo


_STYLES = """
<style>
.gt-insights {background:white;border:1px solid var(--gt-line);border-radius:20px;
  padding:clamp(15px,3vw,32px);color:var(--gt-ink);font-family:var(--gt-thai);}
.gt-insights table {border-collapse:collapse;width:100%;table-layout:fixed;color:inherit;
  font-family:inherit;font-size:1rem;}
.gt-insights th,.gt-insights td {border:0;padding:.65rem 0;vertical-align:middle;text-align:left;}
.gt-insights thead th {font-size:.86rem;color:var(--gt-muted);font-weight:550;padding-top:0;}
.gt-insights tbody tr {border-top:1px solid #e4edef;}
.gt-insights th:first-child {width:4.5rem;}
.gt-insights .gt-result {width:7.3rem;text-align:right;font-variant-numeric:tabular-nums;}
.gt-insights .gt-day {font-size:.91rem;font-weight:600;}
.gt-insights .gt-bar {height:14px;border-radius:7px;background:#e6eff0;position:relative;}
.gt-insights .gt-bar i {display:block;height:100%;width:var(--value);background:#00746d;border-radius:7px;}
.gt-insights .gt-bar b {position:absolute;left:var(--goal);top:-3px;bottom:-3px;
  border-left:2px dashed #324b53;}
.gt-insights .gt-gap {color:#536975;font-size:.83rem;}
.gt-insights .gt-key {display:flex;align-items:center;gap:.6rem;margin:.8rem 0 0;
  color:var(--gt-muted);font-size:.85rem;}
.gt-insights .gt-key i {display:inline-block;height:.9rem;border-left:2px dashed #324b53;}
.gt-insights ol {margin:0;padding:0;list-style:none;}
.gt-insights li {display:grid;grid-template-columns:2.2rem 3.5rem minmax(0,1fr) auto;gap:.8rem;
  align-items:center;padding:.65rem 0;margin:0;border-top:1px solid #e4edef;}
.gt-insights li:first-child {padding-top:0;border-top:0;}
.gt-insights li:last-child {padding-bottom:0;}
.gt-insights .gt-place {display:grid;place-items:center;width:2.2rem;height:2.2rem;
  border-radius:50%;background:#e0f2ee;color:#005853;font-weight:700;}
.gt-insights .gt-favorite-photo {display:block;width:100%;height:2.75rem;object-fit:cover;
  border-radius:.55rem;background:#edf4f3;}
.gt-insights .gt-favorite-placeholder {display:grid;place-items:center;
  color:#50686c;font-size:.72rem;white-space:nowrap;}
.gt-insights .gt-menu {overflow-wrap:anywhere;}
.gt-insights .gt-count {white-space:nowrap;color:#425963;font-variant-numeric:tabular-nums;}
@media(max-width:480px) {
  .gt-insights th:first-child {width:3.8rem;} .gt-insights .gt-result {width:5.5rem;}
  .gt-insights td,.gt-insights .gt-day {font-size:.86rem;}
  .gt-insights li {grid-template-columns:1.8rem 3rem minmax(0,1fr) auto;gap:.5rem;}
  .gt-insights .gt-place {width:1.8rem;height:1.8rem;font-size:.88rem;}
  .gt-insights .gt-favorite-photo {height:2.4rem;}
  .gt-insights .gt-count {font-size:.88rem;}
}
</style>
"""


def weekly_totals(rows, end_day):
    """Return seven calendar days with a meal count and nullable energy total."""
    start = end_day - timedelta(days=6)
    days = [start + timedelta(days=offset) for offset in range(7)]
    totals = {day.isoformat(): [0, 0.0] for day in days}
    for row in rows:
        entry = totals.get(str(row["meal_date"]))
        if entry is not None:
            entry[0] += 1
            entry[1] += float(row["total_calories"])
    # ยอดศูนย์จากมื้อที่บันทึก กับวันที่ไม่มีรายการ เป็นคนละสถานะ
    result = []
    for day in days:
        count, kcal = totals[day.isoformat()]
        result.append((day, count, kcal if count else None))
    return result


def _short_date(day):
    return f"{day.day} {MONTHS[day.month - 1]}"


def show_week(rows, end_day, calorie_goal=None):
    days = weekly_totals(rows, end_day)
    recorded = sum(count > 0 for _, count, _ in days)
    meal_count = sum(count for _, count, _ in days)
    st.title("ย้อนหลัง 7 วัน")
    first_day = days[0][0]
    first_year = f" {first_day.year + 543}" if first_day.year != end_day.year else ""
    st.caption(f"{_short_date(first_day)}{first_year} – {_short_date(end_day)} {end_day.year + 543}"
               f" · มีบันทึก {recorded} จาก 7 วัน · {meal_count} มื้อ")
    if not recorded:
        st.info("ยังไม่มีมื้อที่บันทึกในช่วง 7 วันนี้")
        return

    goal = float(calorie_goal or 0)
    scale = max(1, goal, *(kcal or 0 for _, _, kcal in days))
    marker = (f'<b aria-hidden="true" style="--goal:{100 * goal / scale:.3f}%"></b>'
              if goal > 0 else "")
    lines = []
    for day, count, kcal in days:
        if count:
            value = f"{kcal:,.1f}".rstrip("0").rstrip(".")
            bar = (f'<div class="gt-bar" aria-hidden="true"><i style="--value:'
                   f'{100 * kcal / scale:.3f}%"></i>{marker}</div>')
            result = f"{value} kcal"
        else:
            bar = ""
            result = '<span class="gt-gap">ไม่มีบันทึก</span>'
        lines.append(f'<tr><th class="gt-day" scope="row">{_short_date(day)}</th>'
                     f'<td>{bar}</td><td class="gt-result">{result}</td></tr>')
    key = (f'<div class="gt-key"><i aria-hidden="true"></i>'
           f'เป้าหมายรายวันปัจจุบัน {goal:,.0f} kcal</div>' if goal > 0 else "")
    st.subheader("พลังงานที่บันทึกรายวัน")
    st.html(_STYLES + '<div class="gt-insights" lang="th">'
            '<table aria-label="พลังงานที่บันทึกย้อนหลัง 7 วัน"><thead><tr>'
            '<th scope="col">วันที่</th><th scope="col">พลังงาน</th>'
            '<th scope="col" class="gt-result">ยอดรวม</th></tr></thead><tbody>'
            + "".join(lines) + "</tbody></table>" + key + "</div>")


def _favorite_thumbnail(photo, example):
    src = demo_thumbnail_url(example) if example else ""
    if photo:
        try:
            src = "data:image/jpeg;base64," + _photo(photo)
        except StorageError:
            pass
    if src:
        return f'<img class="gt-favorite-photo" src="{src}" alt="" loading="lazy">'
    return '<span class="gt-favorite-photo gt-favorite-placeholder">ไม่มีรูป</span>'


def show_favorites(ranked, *, photos=None, demo_thumbnails=None):
    st.title("เมนูโปรด")
    st.caption("5 เมนูที่บันทึกบ่อยที่สุดจากประวัติทั้งหมด · นับหนึ่งครั้งต่อมื้อ")
    if not ranked:
        st.info("เมื่อบันทึกมื้อแรกแล้ว เมนูที่ทานบ่อยจะแสดงที่นี่")
        return

    items = []
    photos = photos or {}
    demo_thumbnails = demo_thumbnails or {}
    for index, (name, count) in enumerate(ranked[:5], start=1):
        thumbnail = _favorite_thumbnail(photos.get(name), demo_thumbnails.get(name))
        items.append(f'<li><span class="gt-place" aria-hidden="true">{index}</span>'
                     f'{thumbnail}'
                     f'<strong class="gt-menu">{escape(name)}</strong>'
                     f'<span class="gt-count">{int(count):,} ครั้ง</span></li>')
    st.html(_STYLES + '<div class="gt-insights" lang="th"><ol aria-label="อันดับเมนูที่บันทึกบ่อย">'
            + "".join(items) + "</ol></div>")


_PERIOD_DAYS = {"7 วัน": 7, "30 วัน": 30, "ทั้งหมด": None}
_KCAL_PER_GRAM = {"protein_g": 4, "carbs_g": 4, "fat_g": 9}
_BEHAVIOR_STYLE = """
<style>
.st-key-behavior_card {background:white;border:1px solid var(--gt-line);border-radius:20px;
  padding:clamp(15px,2vw,26px);color:var(--gt-ink);}
.st-key-behavior_filters {flex-wrap:wrap;align-items:center;gap:.5rem 1rem;}
.st-key-behavior_filters [role="radiogroup"] {display:flex;gap:.3rem;flex-wrap:wrap;}
.st-key-behavior_filters [role="radiogroup"] label {position:relative;margin:0;
  padding:.35rem .85rem;border:1px solid var(--gt-line);border-radius:.55rem;
  min-height:2.35rem;background:white;color:var(--gt-ink);cursor:pointer;}
.st-key-behavior_filters [role="radiogroup"] label > div:first-child {position:absolute;
  width:1px;height:1px;overflow:hidden;clip-path:inset(50%);}
.st-key-behavior_filters [role="radiogroup"] label:has(input:checked) {
  color:white;background:var(--gt-action);border-color:var(--gt-action);}
.st-key-behavior_filters [role="radiogroup"] label p {font-size:.92rem;color:inherit;margin:0;}
.st-key-behavior_filters [role="radiogroup"] label:has(input:checked) :is([data-testid="stMarkdownContainer"],p) {
  color:#fff;}
.st-key-behavior_filters [role="radiogroup"] label:focus-within {outline:2px solid #067e9c;outline-offset:2px;}
.gt-coverage {font-size:.85rem;color:var(--gt-muted);text-align:end;}
.gt-behavior table {width:100%;border-collapse:collapse;color:var(--gt-ink);}
.gt-behavior caption {caption-side:top;text-align:left;padding:.15rem 0 .3rem;color:var(--gt-muted);
  font-size:.94rem;font-weight:600;}
.gt-behavior th,.gt-behavior td {padding:.55rem .1rem;border:0;text-align:left;}
.gt-behavior tr+tr {border-top:1px solid var(--gt-line);}
.gt-behavior td {text-align:right;font-variant-numeric:tabular-nums;}
.gt-behavior td span,.gt-macro-mix small {color:var(--gt-muted);font-size:.86rem;}
.gt-macro-mix {display:flex;align-items:center;gap:.8rem;margin-top:.6rem;padding:.8rem;
  background:#eaf4f4;border-radius:12px;line-height:1.55;}
.gt-macro-mix i {display:block;flex:0 0 2.5rem;height:2.5rem;border-radius:50%;
  background:conic-gradient(#00746d 0 var(--carbs),#56ada7 var(--carbs) var(--carbs-fat),
  #a4d7d1 var(--carbs-fat) 100%);}
.gt-macro-mix strong,.gt-macro-mix small {display:block;}
</style>
"""


def summarize_macros(rows, start_day, end_day):
    """Sum all meals before averaging over distinct logged calendar dates."""
    first = start_day.isoformat() if start_day else ""
    last = end_day.isoformat()
    logged = set()
    grams = dict.fromkeys(_KCAL_PER_GRAM, Decimal(0))
    for row in rows:
        day = str(row["meal_date"])
        if first <= day <= last:
            logged.add(day)
            for key in grams:
                grams[key] += Decimal(str(row[key]))
    if not logged:
        return 0, {}, {}
    averages = {key: total / len(logged) for key, total in grams.items()}
    kcal = {key: total * _KCAL_PER_GRAM[key] for key, total in grams.items()}
    energy = sum(kcal.values())
    shares = {key: value * 100 / energy for key, value in kcal.items()} if energy else {}
    return len(logged), averages, shares


def _percentage_labels(shares):
    """Keep the displayed split at 100% without breaking exact nutrient ties."""
    rounded = {key: round(share) for key, share in shares.items()}
    if sum(rounded.values()) == 100:
        return {key: str(value) for key, value in rounded.items()}
    if len(set(shares.values())) == 1:
        return dict.fromkeys(shares, "33⅓")
    tenths = {key: round(share * 10) for key, share in shares.items()}
    remainder = 1000 - sum(tenths.values())
    if remainder:
        # Adjust the most under-/over-represented untied nutrient by one tenth.
        values = list(shares.values())
        singles = [key for key, share in shares.items() if values.count(share) == 1]
        adjust = max(singles, key=lambda key: remainder * (shares[key] * 10 - tenths[key]))
        tenths[adjust] += remainder
    return {key: f"{value / 10:g}" for key, value in tenths.items()}


def _energy_mix(shares):
    if not shares:
        return '<div class="gt-macro-mix">พลังงานจากสารอาหารทั้งสามเป็นศูนย์ในช่วงนี้</div>'
    names = dict(MACROS)
    highest = max(shares.values())
    leaders = [key for key, share in shares.items() if share == highest]
    labels = _percentage_labels(shares)
    lead = names[leaders[0]]
    percent = labels[leaders[0]]
    if len(leaders) > 1:
        tied = "และ".join(names[key] for key in leaders)
        headline = f'{tied}ให้พลังงานสูงสุดเท่ากัน ({percent}% ต่อชนิด)'
    elif highest > 50:
        headline = f'พลังงานส่วนใหญ่มาจาก{lead} {percent}%'
    else:
        headline = f'{lead}ให้พลังงานสูงสุด {percent}%'
    order = ("carbs_g", "fat_g", "protein_g")
    detail = " · ".join(f'{names[key]} {labels[key]}%' for key in order)
    carbs = shares["carbs_g"]
    return (f'<div class="gt-macro-mix"><i aria-hidden="true" style="--carbs:{carbs:.4f}%;'
            f'--carbs-fat:{carbs + shares["fat_g"]:.4f}%"></i><div>'
            f'<strong>{headline}</strong><small>{detail}</small></div></div>')


def show_behavior(fetch_rows, end_day, key):
    """Render the historical panel; fetch only the period chosen by this user."""
    st.html(_BEHAVIOR_STYLE + '<h2 class="gt-meals-heading" lang="th">พฤติกรรมการกิน</h2>')
    with st.container(key="behavior_card"):
        with st.container(horizontal=True, key="behavior_filters", vertical_alignment="center"):
            period = st.radio("ช่วงเวลาสำหรับค่าเฉลี่ยสารอาหาร", list(_PERIOD_DAYS),
                              horizontal=True, key=key, label_visibility="collapsed", width="content")
            coverage = st.empty()
        days = _PERIOD_DAYS[period]
        start_day = end_day - timedelta(days=days - 1) if days else None
        try:
            recorded, averages, shares = summarize_macros(fetch_rows(start_day, end_day), start_day, end_day)
        except StorageError:
            st.error("โหลดข้อมูลพฤติกรรมการกินไม่ได้ กรุณาลองอีกครั้ง")
            st.button("ลองโหลดใหม่", key=f"{key}_retry")
            return
        observed = f"มีบันทึก {recorded} จาก {days} วัน" if days else f"มีบันทึกทั้งหมด {recorded} วัน"
        coverage.html(f'<div class="gt-coverage" lang="th">{observed}</div>')
        if not recorded:
            st.info("ยังไม่มีมื้ออาหารที่บันทึกในช่วงนี้")
            return
        lines = []
        for field, label in MACROS:
            amount = f"{averages[field]:,.1f}".rstrip("0").rstrip(".")
            lines.append(f'<tr><th scope="row">{label}</th><td><b>{amount}</b> '
                         f'<span>กรัม / วัน</span></td></tr>')
        st.html('<div class="gt-behavior" lang="th"><table><caption>ค่าเฉลี่ยต่อวันที่มีการบันทึก'
                '</caption><tbody>' + "".join(lines) + '</tbody></table>' + _energy_mix(shares) + '</div>')
