"""Rank personal meals and fill unused places from twelve offline serving examples."""
from collections import defaultdict
from datetime import date
from math import isclose, isfinite
import re
from statistics import mean
import unicodedata


MACROS = {"protein_g": "โปรตีน", "carbs_g": "คาร์บ", "fat_g": "ไขมัน"}
FIELDS = ("total_calories", *MACROS)


def _starter(name, portion, protein, carbs, fat):
    # Rounded recipe examples per serving. Energy is estimated using 4/4/9 kcal/g.
    return {"menu_name": name, "portion": portion, "source": "starter",
            "protein_g": protein, "carbs_g": carbs, "fat_g": fat,
            "total_calories": 4 * (protein + carbs) + 9 * fat}


STARTER_MENUS = (
    _starter("ข้าวไก่ย่าง", "ข้าว 1 ถ้วย + ไก่ย่าง 100 กรัมและผัก", 34, 52, 9),
    _starter("สุกี้น้ำเต้าหู้", "1 ชาม ใส่เต้าหู้ 100 กรัม วุ้นเส้น ไข่ และผัก", 18, 43, 10),
    _starter("ข้าวปลาเผา", "ข้าว 1 ถ้วย + ปลาเผา 100 กรัมและผัก", 29, 52, 6),
    _starter("โจ๊กหมูใส่ไข่", "1 ชาม ใส่หมูสับและไข่ 1 ฟอง", 20, 37, 11),
    _starter("ข้าวกะเพราไก่", "1 จาน ข้าว 1 ถ้วยและกะเพราไก่", 27, 54, 14),
    _starter("ก๋วยเตี๋ยวน้ำไก่ฉีก", "1 ชาม ใส่เส้นหมี่ ไก่ฉีก และถั่วงอก", 22, 49, 7),
    _starter("ข้าวผัดกุ้ง", "1 จาน ข้าว 1 ถ้วยผัดกับกุ้ง ไข่ และผัก", 24, 54, 15),
    _starter("ข้าวผัดผักรวมเต้าหู้", "ข้าว 1 ถ้วย + ผัดผักรวมกับเต้าหู้ 100 กรัม", 15, 57, 12),
    _starter("ข้าวลาบไก่", "ข้าว 1 ถ้วย + ลาบไก่ 1 จานเล็กและผักสด", 29, 55, 9),
    _starter("ข้าวต้มปลา", "1 ชาม ใส่ข้าวต้มและเนื้อปลา 80 กรัม", 20, 35, 4),
    _starter("ข้าวไข่เจียวหมูสับ", "ข้าว 1 ถ้วย + ไข่เจียวหมูสับ 1 ฟอง", 18, 49, 19),
    _starter("ขนมจีนน้ำยาปลา", "1 จาน ขนมจีน 2 จับ น้ำยาปลาและผัก", 16, 53, 11),
)


def _menu_name(value):
    if not isinstance(value, str):
        return ""
    name = " ".join(unicodedata.normalize("NFC", value).split())
    # Match the spelling rules used for favorite menus (including กระเพาะปลา).
    return re.sub(r"กระเพร?า(?!ะ)", "กะเพรา", name)


def _amount(value):
    if isinstance(value, bool):
        return None
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return value if isfinite(value) and value >= 0 else None


def _daily_gaps(daily_rows, goals):
    if not daily_rows:
        return {}
    gaps = {}
    for field in FIELDS:
        goal = _amount(goals.get(field))
        amounts = [row[field] for row in daily_rows]
        if goal and None not in amounts:
            gaps[field] = (goal, max(0, goal - sum(amounts)))
    return gaps


def _meal_targets(gaps):
    """Scale the known daily gaps together, to at most a third of a daily goal per meal."""
    largest_gap = max((gap / goal for goal, gap in gaps.values()), default=0)
    if largest_gap == 0:
        return {}
    scale = min(1, (1 / 3) / largest_gap)
    return {field: (goal, gap * scale) for field, (goal, gap) in gaps.items()}


def _fit(candidate, targets):
    """Prefer known estimates, then portions closest to the remaining nutrient mix."""
    missing = 0
    distance = 0.0
    for field, (goal, target) in targets.items():
        amount = candidate[field]
        if amount is None:
            missing += 1
        else:
            distance += abs(amount - target) / goal
    # Group nearly equal fits to allow previous choices to break ties.
    return missing, round(distance / max(len(targets), 1), 2)


def recommend_meals(history_rows, goals, day):
    """Return three distinct dishes, or no dishes when today's goals are all met."""
    grouped = defaultdict(list)
    photo_records = defaultdict(list)
    daily = []
    for row in history_rows:
        try:
            meal_day = date.fromisoformat(str(row.get("meal_date")))
        except ValueError:
            continue
        if meal_day > day:
            continue
        nutrients = {field: _amount(row.get(field)) for field in FIELDS}
        if meal_day == day:
            daily.append(nutrients)
        name = _menu_name(row.get("menu_name"))
        if name:
            key = name.casefold()
            grouped[key].append((name, nutrients))
            meal_id = row.get("id")
            if isinstance(meal_id, str) and meal_id.strip():
                photo_records[key].append((meal_day, meal_id))

    gaps = _daily_gaps(daily, goals)
    if len(gaps) == len(FIELDS) and all(isclose(gap, 0, abs_tol=1e-9) for _, gap in gaps.values()):
        return []

    targets = _meal_targets(gaps)
    history = []
    for observations in grouped.values():
        name = min(label for label, _ in observations)
        n = len(observations)
        candidate = {"menu_name": name, "source": "history", "portion": "ต่อมื้อที่เคยบันทึก",
                     "reason": f"เคยบันทึก {n} ครั้ง"}
        for field in FIELDS:
            values = [record[field] for _, record in observations if record[field] is not None]
            candidate[field] = mean(values) if values else None
        history.append((_fit(candidate, targets), -n, name.casefold(), candidate))
    history.sort(key=lambda item: item[:3])
    selected = []
    for _, _, key, candidate in history[:3]:
        # Newest first. The image reader can skip an occurrence that has no saved photo.
        records = sorted(photo_records[key], reverse=True)
        candidate["photo_meal_ids"] = tuple(dict.fromkeys(meal_id for _, meal_id in records))
        selected.append(candidate)

    starters = [row for row in STARTER_MENUS if _menu_name(row["menu_name"]).casefold() not in grouped]
    starters.sort(key=lambda row: _fit(row, targets))
    selected.extend(dict(row) for row in starters[:3 - len(selected)])

    focus = max((field for field in MACROS if field in targets and targets[field][1] > 0),
                key=lambda field: targets[field][1] / targets[field][0], default=None)
    if focus is None and targets.get("total_calories", (0, 0))[1] > 0:
        focus = "total_calories"
    if focus:
        _, remaining = gaps[focus]
        unit = "kcal" if focus == "total_calories" else "กรัม"
        label = MACROS.get(focus, "พลังงาน")
    for candidate in selected:
        if focus and candidate[focus] is not None:
            amount = f"{candidate[focus]:.1f}".rstrip("0").rstrip(".")
            left = f"{remaining:.1f}".rstrip("0").rstrip(".")
            explanation = f"{label}ประมาณ {amount} {unit} (เป้าที่ยังเหลือจากยอดบันทึก {left} {unit})"
            candidate["reason"] = " · ".join(filter(None, (candidate.get("reason"), explanation)))
        elif candidate["source"] == "starter":
            candidate["reason"] = f"โปรตีนประมาณ {candidate['protein_g']:g} กรัมต่อเสิร์ฟ"
    return selected
