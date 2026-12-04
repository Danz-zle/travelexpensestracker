"""
Record lists by period (4 Dec 2026, owner: "u may do it all").

- 📅 本月明細 (日常) / 📅 本趟明細 (trip): every record, grouped by day,
  newest day first, with each day's total.
- 📅 上個月明細: last month, the same way.
- 「12/1」「明細 12/1」「12月1日」「今天明細」「昨天明細」: one day.
- EXPENSE / 全部明細 (old words) open 本月明細 in 日常, 本趟明細 on a trip.

Only the current bucket (the active trip, or 日常) is listed, like every
other report. Numbers run 1, 2, 3 … from the top, and 「內容 N」 uses them
(commands.expenses.remember_shown_list). DELETEEXPENSE still uses the
numbers of 🧾 明細 (最近 10 筆).
"""

import datetime as dt
import re

from commands.expenses import remember_shown_list
from commands.reports import WEEKDAYS, counted_rows, expense_time, now
from formatters import bucket_label, format_budget_block, is_default_trip
from replies import DATE_PICKER_BUTTON, Reply
from sheets_api import get_active_trip, get_budget, list_expenses, to_number

MAX_LIST_CHARS = 3800

MONTH_WORDS = {"本月明細", "本月明细", "這個月明細", "这个月明细"}
LAST_MONTH_WORDS = {"上個月明細", "上个月明细", "上月明細", "上月明细"}
TRIP_WORDS = {"本趟明細", "本趟明细", "這趟明細", "这趟明细"}
BUCKET_WORDS = {"全部明細", "全部明细", "expense", "expenses", "花費", "支出", "spending"}
TODAY_WORDS = {"今天明細", "今天明细", "今日明細", "當天明細"}
YESTERDAY_WORDS = {"昨天明細", "昨天明细", "昨日明細"}

# 「12/1」「明細 12/1」「12/1 明細」「2026/12/1」「12月1日」「12月1號」
DATE_REQUEST = re.compile(
    r"^\s*(?:明細|明细|details?)?\s*"
    r"(?:(\d{4})\s*[/\-年.]\s*)?(\d{1,2})\s*(?:/|-|月)\s*(\d{1,2})\s*(?:日|號|号)?"
    r"\s*(?:明細|明细)?\s*$",
    re.IGNORECASE,
)


def list_request(text):
    """("month"|"lastmonth"|"trip"|"bucket"|"day", date or None), or None."""
    stripped = (text or "").strip()
    lower = stripped.lower()

    if stripped in MONTH_WORDS:
        return "month", None

    if stripped in LAST_MONTH_WORDS:
        return "lastmonth", None

    if stripped in TRIP_WORDS:
        return "trip", None

    if lower in BUCKET_WORDS:
        return "bucket", None

    today = now().date()

    if stripped in TODAY_WORDS:
        return "day", today

    if stripped in YESTERDAY_WORDS:
        return "day", today - dt.timedelta(days=1)

    match = DATE_REQUEST.match(stripped)

    if match:
        year, month, day = match.groups()

        try:
            date = dt.date(int(year) if year else today.year, int(month), int(day))
        except ValueError:
            return None

        # 「12/30」 typed on 3 Jan means last December.
        if not year and date > today:
            date = date.replace(year=date.year - 1)

        return "day", date

    return None


def is_list_request(text):
    return list_request(text) is not None


def day_label(day):
    return f"{day.month}/{day.day}（{WEEKDAYS[day.weekday()]}）"


def amount_text(expense):
    currency = str(expense.get("currency", "") or "").upper()
    original = to_number(expense.get("original_price", 0))
    twd = to_number(expense.get("converted_twd", 0))

    if currency and currency != "TWD" and original:
        return f"{currency} {money_any(original)} ≈ NT${money(twd)}"

    return f"NT${money(twd)}"


def money(value):
    return f"{int(round(value)):,}"


def money_any(value):
    value = float(value)
    return f"{int(value):,}" if value.is_integer() else f"{value:,.2f}"


def grouped_lines(rows, headings=True):
    """Rows (newest first) as day groups; returns (lines, numbered rows shown, cut).
    headings=False for a single day (the title already names it)."""
    by_day = {}

    for expense in rows:
        when = expense_time(expense)
        by_day.setdefault(when.date() if when else None, []).append(expense)

    lines = []
    shown = []
    size = 0
    cut = False

    for day in sorted(by_day, key=lambda d: d or dt.date.min, reverse=True):
        day_rows = by_day[day]
        day_total = sum(to_number(e.get("converted_twd", 0)) for e in day_rows)
        block = ["", f"📆 {day_label(day) if day else '日期不明'}　NT${money(day_total)}（{len(day_rows)} 筆）"] if headings else [""]

        for expense in day_rows:
            number = len(shown) + 1
            mark = " 📄" if str(expense.get("details") or "").strip() else ""
            block.append(f"{number}. {expense.get('item', '')}  {amount_text(expense)}{mark}")
            shown.append(expense)

        block_size = sum(len(line) + 1 for line in block)

        if lines and size + block_size > MAX_LIST_CHARS:
            shown = shown[:len(shown) - len(day_rows)]
            cut = True
            break

        lines.extend(block)
        size += block_size

    return lines, shown, cut


def newest_first(rows):
    """Newest first; rows without a readable time go last, in sheet order."""
    timed = [(expense_time(e), i, e) for i, e in enumerate(rows)]
    timed.sort(key=lambda t: (t[0] is not None, t[0] or dt.datetime.min.replace(tzinfo=dt.timezone.utc), t[1]), reverse=True)
    return [e for _, _, e in timed]


def handle_list(user_key, text):
    kind, date = list_request(text)
    trip_name = get_active_trip(user_key)
    on_trip = not is_default_trip(trip_name)
    expenses = list_expenses(user_key, trip_name)
    today = now().date()

    if kind == "bucket":
        kind = "trip" if on_trip else "month"

    # 本趟明細 in 日常 has no trip: show this month.
    if kind == "trip" and not on_trip:
        kind = "month"

    budget_text = ""

    if kind == "trip":
        rows = list(expenses)
        title = "本趟明細"
        budget = get_budget(user_key, trip_name)
        budget_text = format_budget_block(budget, sum(to_number(e.get("converted_twd", 0)) for e in rows))
    elif kind in ("month", "lastmonth"):
        if kind == "month":
            start, end = today.replace(day=1), today
        else:
            end = today.replace(day=1) - dt.timedelta(days=1)
            start = end.replace(day=1)

        rows = [e for e in expenses if expense_time(e) and start <= expense_time(e).date() <= end]
        title = f"{'本月' if kind == 'month' else '上個月'}明細（{start.month} 月）"

        # 日常: this month against the monthly budget.
        if kind == "month" and not on_trip:
            budget = get_budget(user_key, trip_name)
            budget_text = format_budget_block(budget, sum(to_number(e.get("converted_twd", 0)) for e in counted_rows(trip_name, expenses)))
    else:
        rows = [e for e in expenses if expense_time(e) and expense_time(e).date() == date]
        title = f"{day_label(date)} 明細"

    rows = newest_first(rows)
    header = f"📅 {title}｜{bucket_label(trip_name)}"
    buttons = list_buttons(kind, date, today, on_trip)

    if not rows:
        empty = "這天沒有紀錄。" if kind == "day" else "這段期間還沒有紀錄。"

        if kind == "day" and on_trip:
            empty += "\n（只列出目前旅程的紀錄）"

        return Reply(f"{header}\n\n{empty}" + (f"\n\n{budget_text}" if budget_text else ""), buttons)

    total = sum(to_number(e.get("converted_twd", 0)) for e in rows)
    lines, shown, cut = grouped_lines(rows, headings=kind != "day")
    remember_shown_list(user_key, trip_name, shown)

    top = [header]

    if kind == "day":
        top.append(f"💰 合計 NT${money(total)}（{len(rows)} 筆）")
    elif budget_text:
        top.append(budget_text)
    else:
        top.append(f"💰 合計 NT${money(total)}（{len(rows)} 筆）")

    footer = []

    if cut:
        footer.append(f"…較早的日期請輸入日期查看，例如：{oldest_hint(rows, shown)}")

    with_details = [i for i, e in enumerate(shown, start=1) if str(e.get("details") or "").strip()]

    if with_details:
        footer.append(f"📄 = 有收據內容，例如：內容 {with_details[0]}")

    if kind != "day":
        footer.append("看某一天：輸入日期，例如 12/1")

    text = "\n".join(top + lines + ([""] + footer if footer else []))
    return Reply(text, buttons)


def oldest_hint(rows, shown):
    left = [e for e in rows if e not in shown]
    when = expense_time(left[0]) if left else None
    return f"{when.month}/{when.day}" if when else "12/1"


def list_buttons(kind, date, today, on_trip):
    if kind == "day":
        buttons = [("◀ 前一天", f"明細 {(date - dt.timedelta(days=1)).month}/{(date - dt.timedelta(days=1)).day}")]

        if date < today:
            after = date + dt.timedelta(days=1)
            buttons.append(("後一天 ▶", f"明細 {after.month}/{after.day}"))

        buttons.append(("📅 本趟明細", "本趟明細") if on_trip else ("📅 本月明細", "本月明細"))
        buttons.append(DATE_PICKER_BUTTON)
        return buttons

    buttons = [("🧾 最近 10 筆", "明細")]

    if kind == "month":
        buttons.append(("📅 上個月明細", "上個月明細"))
    elif kind == "lastmonth":
        buttons.append(("📅 本月明細", "本月明細"))

    if kind != "trip" and on_trip:
        buttons.append(("📅 本趟明細", "本趟明細"))

    buttons.append(DATE_PICKER_BUTTON)
    return buttons
