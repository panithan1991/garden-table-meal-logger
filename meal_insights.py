"""Two diary views built from the signed-in member's saved meal summaries."""

from datetime import timedelta
from html import escape

import streamlit as st

from garden import MONTHS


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
.gt-insights li {display:grid;grid-template-columns:2.4rem minmax(0,1fr) auto;gap:.8rem;
  align-items:center;padding:.9rem 0;margin:0;border-top:1px solid #e4edef;}
.gt-insights li:first-child {padding-top:0;border-top:0;}
.gt-insights li:last-child {padding-bottom:0;}
.gt-insights .gt-place {display:grid;place-items:center;width:2.2rem;height:2.2rem;
  border-radius:50%;background:#e0f2ee;color:#005853;font-weight:700;}
.gt-insights .gt-menu {overflow-wrap:anywhere;}
.gt-insights .gt-count {white-space:nowrap;color:#425963;font-variant-numeric:tabular-nums;}
@media(max-width:480px) {
  .gt-insights th:first-child {width:3.8rem;} .gt-insights .gt-result {width:5.5rem;}
  .gt-insights td,.gt-insights .gt-day {font-size:.86rem;}
  .gt-insights li {gap:.55rem;}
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


def show_favorites(ranked):
    st.title("เมนูโปรด")
    st.caption("5 เมนูที่บันทึกบ่อยที่สุดจากประวัติทั้งหมด · นับหนึ่งครั้งต่อมื้อ")
    if not ranked:
        st.info("เมื่อบันทึกมื้อแรกแล้ว เมนูที่ทานบ่อยจะแสดงที่นี่")
        return

    items = []
    for index, (name, count) in enumerate(ranked[:5], start=1):
        items.append(f'<li><span class="gt-place" aria-hidden="true">{index}</span>'
                     f'<strong class="gt-menu">{escape(name)}</strong>'
                     f'<span class="gt-count">{int(count):,} ครั้ง</span></li>')
    st.html(_STYLES + '<div class="gt-insights" lang="th"><ol aria-label="อันดับเมนูที่บันทึกบ่อย">'
            + "".join(items) + "</ol></div>")
