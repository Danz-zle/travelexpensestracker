"""
Spending summaries for the current bucket (the active trip, or Daily).

  今天 / TODAY        昨天 / YESTERDAY
  本週 / WEEK         本月 / MONTH        上個月 / LASTMONTH
  本趟 / TRIP         (whole bucket; in Daily mode it shows 本月)

Days run from midnight to midnight, Taipei time. Totals are split by
category (rows recorded before categories existed show as 未分類).
Every report has buttons for the other periods.
"""

import datetime as dt
import re

from categories import CATEGORIES, ICONS
from formatters import is_default_trip
from replies import Reply
from sheets_api import get_active_trip, get_budget, list_expenses, to_number

TAIPEI = dt.timezone(dt.timedelta(hours=8))
WEEKDAYS = "一二三四五六日"

PERIOD_WORDS = {
    "today": ["今天", "今日", "today"],
    "yesterday": ["昨天", "昨日", "yesterday"],
    "week": ["本週", "本周", "這週", "这周", "week", "thisweek"],
    "month": ["本月", "這個月", "这个月", "month", "thismonth"],
    "lastmonth": ["上個月", "上个月", "上月", "lastmonth"],
    "trip": ["本趟", "這趟", "这趟", "trip", "thistrip"],
}

NAV_BUTTONS = [
    ("今天", "今天"),
    ("昨天", "昨天"),
    ("本週", "本週"),
    ("本月", "本月"),
    ("本趟", "本趟"),
]


def now():
    """Current time in Taipei (a function so tests can replace it)."""
    return dt.datetime.now(TAIPEI)


def report_period(text):
    word = text.strip().lower()

    for period, words in PERIOD_WORDS.items():
        if word in words:
            return period

    return None


def expense_time(expense):
    """Apps Script sends 2026-12-01T04:20:00.000Z (UTC). Returns Taipei time or None."""
    match = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", str(expense.get("timestamp", "")))

    if not match:
        return None

    utc = dt.datetime(*map(int, match.groups()), tzinfo=dt.timezone.utc)
    return utc.astimezone(TAIPEI)


def day_label(day):
    return f"{day.month}/{day.day}（{WEEKDAYS[day.weekday()]}）"


def period_range(period, today):
    """Returns (start_date, end_date_inclusive, title)."""
    if period == "today":
        return today, today, f"今天 {day_label(today)}"

    if period == "yesterday":
        day = today - dt.timedelta(days=1)
        return day, day, f"昨天 {day_label(day)}"

    if period == "week":
        start = today - dt.timedelta(days=today.weekday())
        return start, today, f"本週 {start.month}/{start.day}–{today.month}/{today.day}"

    if period == "month":
        start = today.replace(day=1)
        return start, today, f"{today.year}年{today.month}月"

    if period == "lastmonth":
        end = today.replace(day=1) - dt.timedelta(days=1)
        start = end.replace(day=1)
        return start, end, f"{end.year}年{end.month}月"

    return None, None, ""


def money(value):
    return f"{int(round(value)):,}"


def category_lines(rows, total):
    sums = {}

    for expense in rows:
        category = str(expense.get("category") or "").strip()

        if category not in CATEGORIES:
            category = "未分類"

        sums[category] = sums.get(category, 0) + to_number(expense.get("converted_twd"))

    lines = []

    for category, amount in sorted(sums.items(), key=lambda kv: -kv[1]):
        icon = ICONS.get(category, "❔")
        share = f" · {round(amount * 100 / total)}%" if total > 0 else ""
        lines.append(f"{icon}{category} NT${money(amount)}{share}")

    return lines


def top_items(rows, count=3):
    ranked = sorted(rows, key=lambda e: -to_number(e.get("converted_twd")))[:count]

    return [
        f"• {e.get('item', '')} NT${money(to_number(e.get('converted_twd')))}"
        for e in ranked
    ]


def bucket_name(trip_name):
    return "🏠 日常" if is_default_trip(trip_name) else f"🧳 {trip_name}"


END_TRIP_BUTTON = ("🏁 結束旅程", "結束旅程")


def handle_report(user_key, period):
    trip_name = get_active_trip(user_key)

    # In Daily mode the "whole bucket" is years of history; show this month.
    if period == "trip" and is_default_trip(trip_name):
        period = "month"

    expenses = list_expenses(user_key, trip_name)
    today = now().date()

    if period == "trip":
        rows = expenses
        title = "本趟合計"
        dates = [t.date() for t in (expense_time(e) for e in rows) if t]
        if dates:
            first, last = min(dates), max(dates)
            title += f" {first.month}/{first.day}–{last.month}/{last.day}"
    else:
        start, end, title = period_range(period, today)
        rows = []

        for expense in expenses:
            when = expense_time(expense)

            if when and start <= when.date() <= end:
                rows.append(expense)

    buttons = [b for b in NAV_BUTTONS if report_period(b[1]) != period]

    # 本趟 on a real trip: end the trip with one tap (sends 結束旅程).
    if period == "trip" and not is_default_trip(trip_name):
        buttons = [END_TRIP_BUTTON] + buttons

    header = f"📅 {title}｜{bucket_name(trip_name)}"

    # 今天 on a trip with budget and days: 「今天還能花」 (commands/pace.py).
    pace_line = None

    if period == "today" and not is_default_trip(trip_name):
        from commands.pace import trip_daily_line  # pace imports this module

        try:
            pace_line = trip_daily_line(user_key, trip_name, expenses)
        except Exception as e:
            print("Daily budget line error:", type(e).__name__)

    if not rows:
        text = f"{header}\n\n這段期間還沒有花費紀錄。"

        if pace_line:
            text += f"\n\n{pace_line}"

        return Reply(text, buttons)

    total = sum(to_number(e.get("converted_twd")) for e in rows)

    lines = [
        header,
        "",
        f"💰 合計 NT${money(total)}（{len(rows)} 筆）",
        "",
        *category_lines(rows, total),
    ]

    if period in ("week", "month", "lastmonth", "trip"):
        dates = [t.date() for t in (expense_time(e) for e in rows) if t]

        if dates:
            if period == "trip":
                days = (max(dates) - min(dates)).days + 1
            else:
                start, end, _ = period_range(period, today)
                days = (end - start).days + 1

            lines.append("")
            lines.append(f"📈 平均每天 NT${money(total / days)}（{days} 天）")

    lines.append("")
    lines.append("最大筆：")
    lines.extend(top_items(rows))

    if period == "trip":
        budget = get_budget(user_key, trip_name)

        if budget is not None:
            left = budget - total
            lines.append("")

            if left >= 0:
                lines.append(f"✅ 預算 NT${money(budget)}，剩 NT${money(left)}")
            else:
                lines.append(f"🚨 預算 NT${money(budget)}，超出 NT${money(-left)}")

    if pace_line:
        lines.append("")
        lines.append(pace_line)

    return Reply("\n".join(lines), buttons)


def trip_summary(user_key, trip_name, expenses):
    """
    Closing summary for a trip that is ending: dates, total, category
    split and budget result. Returns a list of lines.
    """
    lines = [f"🏁 「{trip_name}」旅程結束"]

    if not expenses:
        lines.append("這趟沒有花費紀錄。")
        return lines

    total = sum(to_number(e.get("converted_twd")) for e in expenses)
    dates = [t.date() for t in (expense_time(e) for e in expenses) if t]

    if dates:
        first, last = min(dates), max(dates)
        days = (last - first).days + 1
        lines.append(f"📅 {first.month}/{first.day}–{last.month}/{last.day}（{days} 天）")

    lines.append(f"💰 合計 NT${money(total)}（{len(expenses)} 筆）")
    lines.append("")
    lines.extend(category_lines(expenses, total))

    try:
        budget = get_budget(user_key, trip_name)
    except Exception:
        budget = None

    if budget is not None:
        left = budget - total
        lines.append("")

        if left >= 0:
            lines.append(f"✅ 預算 NT${money(budget)}，剩 NT${money(left)}")
        else:
            lines.append(f"🚨 預算 NT${money(budget)}，超出 NT${money(-left)}")

    return lines
