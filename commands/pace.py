"""
「今天還能花」: daily budget for a trip (4 Dec 2026, owner: "ok, let's go").

The trip length (days) is saved with the trip budget (Budget column E,
Apps Script Version 11). Day 1 is the date of the trip's first expense
(Taipei time). Each day:

    today's allowance = (budget - spent before today) / days left incl. today
    left today        = today's allowance - spent today

Shown only in 📊 統計 (今天) and 💰 預算, never under records.

Words:
- 「BUDGET 30000 5天」: budget and days at once.
- 「BUDGET 30000」 on a trip without days: saved, then asks 「這趟幾天？」
  with buttons that send 「天數 N」.
- 「天數 5」「DAYS 5」「BUDGET 5天」: change only the days.
"""

import calendar
import re

from commands import reports
from commands.reports import expense_time, money
from formatters import bucket_label, is_default_trip
from replies import Reply
from sheets_api import get_active_trip, get_budget_info, list_expenses, set_budget, to_number

MAX_DAYS = 60

DAYS_WORDS = r"(?:天|日|days?|d)"
DAYS_COMMAND = re.compile(r"^\s*(?:天數|天数|days?)\s*[:：]?\s*(\d{1,2})\s*" + DAYS_WORDS + r"?\s*$", re.IGNORECASE)
DAYS_ONLY = re.compile(r"^\s*(\d{1,2})\s*" + DAYS_WORDS + r"\s*$", re.IGNORECASE)
BUDGET_AND_DAYS = re.compile(
    # The 天 word is required, so 「30,000」 is never read as 30 + 000 days.
    r"^\s*(?:NT\$|\$)?\s*(\d[\d,]*(?:\.\d+)?)\s*(?:元)?(?:\s*[，/、]\s*|\s+)(\d{1,2})\s*" + DAYS_WORDS + r"\s*$",
    re.IGNORECASE,
)

ASK_DAYS_BUTTONS = [(f"{n} 天", f"天數 {n}") for n in range(2, 8)]


def is_days_command(text):
    return DAYS_COMMAND.match(text or "") is not None


def valid_days(days):
    return days is not None and 1 <= days <= MAX_DAYS


def split_budget_argument(argument):
    """「30000 5天」-> (30000, 5); 「5天」-> (None, 5); otherwise None."""
    match = DAYS_ONLY.match(argument or "")

    if match:
        return None, int(match.group(1))

    match = BUDGET_AND_DAYS.match(argument or "")

    if match:
        try:
            budget = float(match.group(1).replace(",", ""))
        except ValueError:
            return None

        return budget, int(match.group(2))

    return None


# -------------------------
# Calculation
# -------------------------

def daily_line(budget, days, expenses, today=None):
    """One or two lines about today's allowance, or None when it does
    not apply (no budget or no days)."""
    if not budget or not valid_days(days):
        return None

    today = today or reports.now().date()
    dated = [(expense_time(e), to_number(e.get("converted_twd"))) for e in expenses]
    dated = [(t.date(), amount) for t, amount in dated if t]

    start = min([d for d, _ in dated] + [today])
    day_number = (today - start).days + 1

    spent_before = sum(a for d, a in dated if d < today)
    spent_today = sum(a for d, a in dated if d == today)

    if day_number > days:
        left = budget - spent_before - spent_today
        state = f"還剩 NT${money(left)}" if left >= 0 else f"超出 NT${money(-left)}"
        return f"📅 已超過預定的 {days} 天（今天第 {day_number} 天），預算{state}"

    days_left = days - day_number + 1
    allowance = (budget - spent_before) / days_left

    if allowance <= 0:
        return f"🚨 預算已用完（第 {day_number}/{days} 天），超出 NT${money(spent_before - budget + spent_today)}"

    left_today = allowance - spent_today

    if left_today >= 0:
        return f"💰 今天還能花 NT${money(left_today)}（第 {day_number}/{days} 天，今天額度 NT${money(allowance)}）"

    if days_left > 1:
        after = (budget - spent_before - spent_today) / (days_left - 1)

        if after > 0:
            return f"🚨 今天超出 NT${money(-left_today)}，之後每天約 NT${money(after)}（第 {day_number}/{days} 天）"

        return f"🚨 今天超出 NT${money(-left_today)}，預算已用完（第 {day_number}/{days} 天）"

    return f"🚨 今天超出 NT${money(-left_today)}（最後一天）"


def trip_daily_line(user_key, trip_name, expenses=None):
    """The line for the active trip, or None (日常, no budget, no days)."""
    if is_default_trip(trip_name):
        return None

    budget, days = get_budget_info(user_key, trip_name)

    if budget is None or not days:
        return None

    if expenses is None:
        expenses = list_expenses(user_key, trip_name)

    return daily_line(budget, days, expenses)


def month_line(budget, expenses, today=None):
    """日常: today's share of the monthly budget (resets on the 1st).
    expenses: the 日常 expenses (any months; only this month counts)."""
    if not budget:
        return None

    today = today or reports.now().date()
    start = today.replace(day=1)
    days_in_month = calendar.monthrange(today.year, today.month)[1]
    days_left = days_in_month - today.day + 1

    dated = [(expense_time(e), to_number(e.get("converted_twd"))) for e in expenses]
    dated = [(t.date(), amount) for t, amount in dated if t and start <= t.date() <= today]

    spent_before = sum(a for d, a in dated if d < today)
    spent_today = sum(a for d, a in dated if d == today)
    allowance = (budget - spent_before) / days_left

    if allowance <= 0:
        return f"🚨 本月預算已用完，超出 NT${money(spent_before - budget + spent_today)}"

    left_today = allowance - spent_today

    if left_today >= 0:
        return f"💰 今天還能花 NT${money(left_today)}（本月還有 {days_left} 天，今天額度 NT${money(allowance)}）"

    if days_left > 1:
        after = (budget - spent_before - spent_today) / (days_left - 1)

        if after > 0:
            return f"🚨 今天超出 NT${money(-left_today)}，本月之後每天約 NT${money(after)}"

        return f"🚨 今天超出 NT${money(-left_today)}，本月預算已用完"

    return f"🚨 今天超出 NT${money(-left_today)}（本月最後一天）"


def bucket_daily_line(user_key, trip_name, expenses=None):
    """「今天還能花」 for the current bucket: the trip (budget + days) or
    日常 (monthly budget). None when there is no budget."""
    if not is_default_trip(trip_name):
        return trip_daily_line(user_key, trip_name, expenses)

    budget, _ = get_budget_info(user_key, trip_name)

    if budget is None:
        return None

    if expenses is None:
        expenses = list_expenses(user_key, trip_name)

    return month_line(budget, expenses)


# -------------------------
# Saving
# -------------------------

def save_days(user_key, trip_name, budget, days):
    """Save budget + days and read them back. Returns None on success or
    an error reply."""
    if not set_budget(user_key, trip_name, budget, days):
        return "❌ 沒有儲存：Google Sheets 沒有確認，請稍後再試。"

    saved_budget, saved_days = get_budget_info(user_key, trip_name)

    if saved_budget is None or abs(saved_budget - budget) > 0.5:
        return "❌ 預算沒有確認保存，請再試一次。"

    if saved_days != days:
        return (
            f"✅ 預算 NT${money(budget)} 已保存，\n"
            "⚠️ 但天數沒有保存（Google Sheets 還不支援天數），所以不會顯示「今天還能花」。"
        )

    return None


def days_saved_reply(user_key, trip_name, budget, days):
    lines = [f"✅ {bucket_label(trip_name)}：預算 NT${money(budget)}，{days} 天（每天約 NT${money(budget / days)}）"]
    line = daily_line(budget, days, list_expenses(user_key, trip_name))

    if line:
        lines.append(line)

    lines.append("「今天還能花」會顯示在 📊 統計 和 💰 預算。")
    return "\n".join(lines)


def handle_days(user_key, text):
    """「天數 5」: change only the trip length."""
    days = int(DAYS_COMMAND.match(text).group(1))
    trip_name = get_active_trip(user_key)

    if is_default_trip(trip_name):
        return "🏠 日常模式沒有旅程天數。開始旅程後再設定：BUDGET 30000 5天"

    if not valid_days(days):
        return f"天數要在 1 到 {MAX_DAYS} 之間，例如：天數 5"

    budget, _ = get_budget_info(user_key, trip_name)

    if budget is None:
        return f"{bucket_label(trip_name)} 還沒有預算。一次設定：BUDGET 30000 {days}天"

    problem = save_days(user_key, trip_name, budget, days)

    if problem:
        return problem

    return days_saved_reply(user_key, trip_name, budget, days)


def ask_days(trip_name, budget):
    return Reply(
        f"✅ 預算已設定：{bucket_label(trip_name)} NT${money(budget)}\n\n"
        "這趟幾天？設定後 📊 統計 會顯示「今天還能花」。\n"
        "（也可以輸入：天數 10）",
        ASK_DAYS_BUTTONS,
    )
