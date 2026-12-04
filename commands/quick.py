"""
One-line recording, one-tap undo and price checks with 比價.

- "拉麵 1200" records an expense. No SPENT keyword is needed.
- If no currency is typed: Daily mode uses TWD; a trip uses the
  currency of its most recent foreign expense. On a trip with no
  foreign expense yet the bot asks once with currency buttons.
- Every record reply has a "↩️ 取消這筆" button (data "UNDO <CUR> <amount>").
- "比價 AJ shoes 8999" runs a price check (trip currency if none typed).
- The price check's "🛒 買了，記一筆" button (data "BUY <CUR> <amount> <item>")
  records the item as an expense in the active trip.
"""

import datetime as dt
import difflib
import re
import time

from config import SUPPORTED_CURRENCIES
from currency_names import find_extra_currency, is_known_currency
from currency_utils import (
    convert_to_twd,
    detect_currency,
    extract_last_number,
    normalize_spaces,
    remove_currency_words,
    split_taiwan_price
)
from categories import CATEGORIES, guess_category, label as category_label
from formatters import is_default_trip
from commands.reports import expense_time
from commands.trips import NOT_SWITCHED, end_trip
from replies import Reply, as_reply
from sheets_api import (
    SheetsUnavailable,
    delete_expense,
    set_expense_category,
    get_active_trip,
    get_budget,
    list_expenses,
    is_success,
    log_expense,
    log_expense_result,
    recent_expenses,
    to_number
)
from state import (
    LAST_RECENT_EXPENSES,
    PENDING_QUICK_RECORD,
    PENDING_RECEIPT_DETAILS,
    PENDING_TRIP_CHECK,
)

# Order of the currency buttons (LINE allows at most 13).
CURRENCY_BUTTONS = [
    "JPY", "KRW", "THB", "USD", "CNY", "HKD", "SGD",
    "MYR", "EUR", "VND", "PHP", "KHR", "TWD"
]

COMPARE_PREFIXES = ["比價", "比价", "compare", "check", "cmp"]

# Words that look like a mistyped command should not be recorded.
COMMAND_WORDS = [
    "start", "help", "status", "rate", "listprice", "newtrip",
    "usedefault", "mytrips", "deletetrip", "spent", "expense", "budget",
    "recent", "deleteexpense", "resettrip", "addprice", "updateprice",
    "deleteprice", "twprice", "cancel", "yesdelete", "confirmdelete"
]

# Typo suggestions get a button only for commands that change nothing.
SAFE_SUGGESTIONS = {"help", "status", "rate", "listprice", "mytrips", "expense", "budget", "recent"}

# Words meaning "money" that carry no currency information.
GENERIC_MONEY_WORDS = ["元", "塊", "块", "块钱", "塊錢"]

UNDO_WINDOW_HOURS = 24

# A trip whose last expense is older than this asks "still on the trip?"
TRIP_GAP_DAYS = 3

HOME_BUTTON_LABEL = "🏠 已回台灣：移到日常"

# Words that suggest the trip is over, in a message with no amount.
TRIP_END_HINT = re.compile(r"結束|结束|回台|回國|回国|回家|到家|返台|返國|返国|回到台灣|回到台湾")


def money(value):
    value = float(value)

    if value.is_integer():
        return f"{int(value):,}"

    return f"{value:,.2f}"


def trip_line(trip_name):
    if is_default_trip(trip_name):
        return "🏠 日常"

    return f"🧳 {trip_name}"


# -------------------------
# Parsing
# -------------------------

def parse_quick(text):
    """
    Returns (item, amount, currency_or_None, problem).
    problem is None, "no_amount", "no_item" or "negative".
    """
    currency = detect_currency(text)
    cleaned = remove_currency_words(text, currency) if currency else text

    for word in GENERIC_MONEY_WORDS:
        cleaned = cleaned.replace(word, " ")

    if not re.search(r"\d", cleaned):
        return None, None, currency, "no_amount"

    amount, rest = extract_last_number(cleaned)

    if amount is None:
        return None, None, currency, "negative"

    if amount <= 0:
        return None, None, currency, "no_amount"

    item = normalize_spaces(rest).strip(" ,，:：-")

    if not item:
        return None, amount, currency, "no_item"

    return item, amount, currency, None


def looks_like_command(item):
    if not re.fullmatch(r"[A-Za-z]+", item):
        return None

    matches = difflib.get_close_matches(item.lower(), COMMAND_WORDS, n=1, cutoff=0.75)

    return matches[0].upper() if matches else None


def trip_currency(expenses, trip_name):
    """
    Currency used when none is typed.
    - Daily mode: always TWD.
    - A trip: the foreign currency of the most recent foreign expense,
      so it follows you from country to country. TWD expenses (flights,
      hotels paid at home) do not change it.
    - A trip with only TWD expenses (a trip inside Taiwan, e.g. 花蓮):
      TWD, so the answer to the currency question is really reused
      (owner's 花蓮 trip, 2 Dec 2026: it was asked again every time).
    - A trip with no expense yet: None (the bot asks once).
    """
    if is_default_trip(trip_name):
        return "TWD"

    has_twd = False

    for expense in reversed(expenses):
        code = str(expense.get("currency", "")).upper()

        if code and code != "TWD" and is_known_currency(code):
            return code

        has_twd = has_twd or code == "TWD"

    return "TWD" if has_twd else None


# -------------------------
# Recording
# -------------------------

def amount_text(amount, currency, twd=None):
    if currency == "TWD":
        return f"NT${money(amount)}"

    if twd is None:
        return f"{currency} {money(amount)}"

    return f"{currency} {money(amount)} ≈ NT${money(twd)}"


def record_buttons(category, currency, amount, allow_compare=True, on_trip=False):
    """Category choices (except the current one), undo, and 比價 for
    foreign-currency items. Records made with 🛒 買了 come from a price
    check already, so they get no 改成比價 button (allow_compare=False)."""
    ref = f"{currency} {money_ref(amount)}"
    buttons = [
        (category_label(c), f"CAT {c} {ref}")
        for c in CATEGORIES if c != category
    ]
    buttons.append(("↩️ 取消這筆", f"UNDO {ref}"))

    if allow_compare and currency != "TWD":
        buttons.append(("🔍 改成比價", f"CMP {ref}"))

    # A TWD expense during a trip may mean the traveller is home. Put the
    # button first: at the end of the row it was hidden off-screen on LINE.
    if on_trip and currency == "TWD":
        buttons.insert(0, (HOME_BUTTON_LABEL, f"HOME {ref}"))

    return buttons


def record(user_key, platform, trip_name, item, amount, currency, previous_total,
           allow_compare=True):
    converted = convert_to_twd(amount, currency)

    if converted is None:
        return (
            "❌ 匯率查詢失敗，這筆沒有記錄。\n"
            "請稍後再傳一次。"
        )

    twd = round(converted)

    category = guess_category(item)

    details = take_receipt_details(user_key, item, currency, amount)

    result = log_expense_result(user_key, trip_name, platform, item, currency, amount, twd,
                                category, details)
    saved = is_success(result)
    details_saved = saved and details and isinstance(result, dict) and result.get("details_saved")

    if not saved:
        return (
            "❌ 未記錄：Google Sheets 沒有確認儲存。\n"
            "請稍後再傳一次。"
        )

    # The old RECENT numbering no longer matches the list.
    LAST_RECENT_EXPENSES.pop(user_key, None)

    if category:
        category_text = category_label(category)
    else:
        category_text = "未分類（點下方選擇）"

    lines = [
        f"✅ 已記錄：{item} {amount_text(amount, currency, twd)}",
        f"🏷️ {category_text}",
    ]

    if details_saved:
        lines.append("📄 收據內容已保存：輸入「內容 1」查看")
    elif details:
        lines.append("📄 收據內容沒有保存（Google Sheets 尚未更新），金額已記錄。")

    total = previous_total + twd
    summary = f"{trip_line(trip_name)}｜累計 NT${money(total)}"

    try:
        budget = get_budget(user_key, trip_name)
    except SheetsUnavailable:
        budget = None

    if budget is not None:
        left = budget - total

        if left >= 0:
            summary += f"｜預算剩 NT${money(left)}"
        else:
            summary += f"｜🚨 超出預算 NT${money(-left)}"

    lines.append(summary)

    return Reply(
        "\n".join(lines),
        record_buttons(category, currency, amount, allow_compare,
                       on_trip=not is_default_trip(trip_name))
    )


RECEIPT_DETAILS_SECONDS = 30 * 60


def take_receipt_details(user_key, item, currency, amount):
    """
    The translated items of a receipt photo, if this record is the ✅ 記帳
    tap for it (same item and amount, within 30 minutes). Used once.
    """
    pending = PENDING_RECEIPT_DETAILS.get(user_key)

    if not pending:
        return ""

    if time.time() - pending["time"] > RECEIPT_DETAILS_SECONDS:
        PENDING_RECEIPT_DETAILS.pop(user_key, None)
        return ""

    same_currency = pending["currency"] is None or pending["currency"] == currency

    if pending["item"] == item and same_currency and float(pending["amount"]) == float(amount):
        PENDING_RECEIPT_DETAILS.pop(user_key, None)
        return pending["details"]

    return ""


def ask_end_trip(user_key):
    """Ask before ending the trip (one tap). Used for loose wording such
    as 「我回台灣了」 and for voice messages."""
    trip_name = get_active_trip(user_key)

    if is_default_trip(trip_name):
        return "🏠 目前已經是日常模式。"

    return Reply(
        f"🏁 要結束「{trip_name}」旅程，回到日常模式嗎？",
        [("🏁 結束旅程", "結束旅程")]
    )


# -------------------------
# Several lines in one message (2 Dec 2026)
# -------------------------

MAX_LINES = 10


def message_lines(text):
    return [line.strip() for line in (text or "").splitlines() if line.strip()]


def handle_many_lines(user_key, platform, lines, currency_choice=None):
    """
    「午酒雞 250
      羊肉爐 500」 → two records. Each line follows the one-line rules
    (its own currency, else the trip's currency, 日常 = TWD). If a currency
    is needed and the trip has none yet, ask ONCE for the whole message.
    """
    entries, bad = [], []

    for line in lines[:MAX_LINES]:
        item, amount, currency, problem = parse_quick(line)

        if problem or looks_like_command(item or ""):
            bad.append(line)
        else:
            entries.append((item, amount, currency))

    bad += lines[MAX_LINES:]

    if not entries:
        return (
            "🤔 看不懂這幾行。每行寫一筆，例如：\n"
            "午酒雞 250\n"
            "羊肉爐 500"
        )

    trip_name = get_active_trip(user_key)
    expenses = list_expenses(user_key, trip_name)
    default = currency_choice or trip_currency(expenses, trip_name)

    if default is None and any(c is None for _, _, c in entries):
        PENDING_QUICK_RECORD[user_key] = {"lines": lines, "trip_name": trip_name}

        return Reply(
            f"{trip_line(trip_name)}\n"
            f"這 {len(entries)} 筆用哪種幣別？\n"
            "（這趟之後會自動沿用）",
            [(code, f"CUR {code}") for code in CURRENCY_BUTTONS]
        )

    previous_total = sum(to_number(e.get("converted_twd", 0)) for e in expenses)
    saved_lines, buttons, added = [], [], 0

    # One Google Sheets write after another (never in parallel).
    for item, amount, currency in entries:
        currency = currency or default
        converted = convert_to_twd(amount, currency)

        if converted is None:
            bad.append(f"{item} {money(amount)}（匯率查詢失敗）")
            continue

        twd = round(converted)

        if not log_expense(user_key, trip_name, platform, item, currency, amount, twd,
                           guess_category(item)):
            bad.append(f"{item} {money(amount)}（Google Sheets 沒有確認，請重傳）")
            continue

        added += twd
        saved_lines.append(f"{len(saved_lines) + 1}. {item} {amount_text(amount, currency, twd)}")
        buttons.append((f"↩️ 取消 {item}"[:20], f"UNDO {currency} {money_ref(amount)}"))

    LAST_RECENT_EXPENSES.pop(user_key, None)

    if not saved_lines:
        return "❌ 沒有記錄任何花費：\n" + "\n".join(f"・{line}" for line in bad)

    total = previous_total + added
    summary = f"{trip_line(trip_name)}｜累計 NT${money(total)}"

    try:
        budget = get_budget(user_key, trip_name)
    except SheetsUnavailable:
        budget = None

    if budget is not None:
        left = budget - total
        summary += f"｜預算剩 NT${money(left)}" if left >= 0 else f"｜🚨 超出預算 NT${money(-left)}"

    text = (
        f"✅ 已記錄 {len(saved_lines)} 筆（本次 NT${money(added)}）\n"
        + "\n".join(saved_lines) + "\n" + summary
    )

    if bad:
        text += "\n\n⚠️ 這幾行沒有記錄：\n" + "\n".join(f"・{line}" for line in bad)

    return Reply(text, buttons)


def handle_quick_record(user_key, platform, text):
    lines = message_lines(text)

    # Several lines: one record per line, never joined into one.
    if len(lines) > 1:
        return handle_many_lines(user_key, platform, lines)

    item, amount, currency, problem = parse_quick(text)

    if problem == "no_amount":
        # 「我回台灣了」「旅程結束了」: offer to end the trip instead of 看不懂.
        # Only asks (one tap); the exact words like 結束旅程 end it at once.
        if TRIP_END_HINT.search(text):
            return ask_end_trip(user_key)

        # 「espenses」「recnet」: a one-word typo of a command.
        command = looks_like_command(text.strip())

        if command:
            if command.lower() in SAFE_SUGGESTIONS:
                return Reply(f"🤔 你是不是要輸入 {command}？", [(f"👉 {command}", command)])

            return f"🤔 你是不是要輸入 {command}？請再輸入一次。"

        return (
            "🤔 看不懂這句。\n\n"
            "記帳：拉麵 1200\n"
            "統計：今天 ・ 昨天 ・ 本週 ・ 本月 ・ 本趟\n"
            "比價：比價 AirPods Pro USD 199\n"
            "說明：HELP\n\n"
            "也可以直接點下方選單。"
        )

    if problem == "negative":
        return "金額必須是正數，例如：拉麵 1200"

    if problem == "no_item":
        return f"請加上項目名稱，例如：拉麵 {money(amount)}"

    command = looks_like_command(item)

    if command:
        return (
            f"你是不是要輸入 {command}？\n"
            f"如果要記帳，請寫清楚項目，例如：{item} 午餐 {money(amount)}"
        )

    trip_name = get_active_trip(user_key)
    expenses = list_expenses(user_key, trip_name)

    gap = days_since_last_expense(expenses)

    if not is_default_trip(trip_name) and gap is not None and gap > TRIP_GAP_DAYS:
        PENDING_TRIP_CHECK[user_key] = {
            "item": item,
            "amount": amount,
            "currency": currency,
            "trip_name": trip_name
        }

        return Reply(
            f"🧳 目前旅程：「{trip_name}」\n"
            f"上一筆花費是 {gap} 天前。\n"
            f"「{item} {money(amount)}」還要記在這趟旅程嗎？",
            [
                ("🧳 還在旅程", "TRIP STAY"),
                ("🏠 回到日常", "TRIP END")
            ]
        )

    return record_in_bucket(user_key, platform, trip_name, expenses, item, amount, currency)


def record_in_bucket(user_key, platform, trip_name, expenses, item, amount, currency):
    """Records into trip_name; asks for a currency on a new trip."""
    previous_total = sum(to_number(e.get("converted_twd", 0)) for e in expenses)

    if currency is None:
        currency = trip_currency(expenses, trip_name)

    if currency is None:
        PENDING_QUICK_RECORD[user_key] = {
            "item": item,
            "amount": amount,
            "trip_name": trip_name
        }

        return Reply(
            f"{trip_line(trip_name)}\n"
            f"「{item} {money(amount)}」用哪種幣別？\n"
            "（這趟之後會自動沿用）",
            [(code, f"CUR {code}") for code in CURRENCY_BUTTONS]
        )

    return record(user_key, platform, trip_name, item, amount, currency, previous_total)


def days_since_last_expense(expenses):
    """Whole days since the newest expense, or None if there is none."""
    times = [t for t in (expense_time(e) for e in expenses) if t]

    if not times:
        return None

    return (dt.datetime.now(dt.timezone.utc) - max(times)).days


# -------------------------
# Trip end (Phase 2 #8)
# -------------------------

def is_trip_choice(text):
    return text.strip().upper() in ("TRIP STAY", "TRIP END")


def handle_trip_choice(user_key, platform, text):
    pending = PENDING_TRIP_CHECK.pop(user_key, None)

    if not pending:
        return "這筆已經處理過，或伺服器剛重新啟動。\n請重新輸入一次，例如：早餐 80"

    trip_name = get_active_trip(user_key)

    if trip_name != pending["trip_name"]:
        return "目前旅程已改變，這筆沒有記錄。請重新輸入。"

    expenses = list_expenses(user_key, trip_name)
    item, amount, currency = pending["item"], pending["amount"], pending["currency"]

    if text.strip().upper() == "TRIP STAY":
        return record_in_bucket(user_key, platform, trip_name, expenses, item, amount, currency)

    ok, summary = end_trip(user_key, trip_name, expenses)

    if not ok:
        return NOT_SWITCHED + "\n這筆沒有記錄。"

    daily = list_expenses(user_key, "Default")
    recorded = as_reply(
        record_in_bucket(user_key, platform, "Default", daily, item, amount, currency or "TWD")
    )

    return Reply(
        "\n".join(summary + ["", "🏠 已回到日常模式"]) + "\n\n" + recorded.text,
        recorded.buttons
    )


HOME_PATTERN = re.compile(r"(?i)^HOME ([A-Z]{3}) (\d+(?:\.\d+)?)$")


def is_home_button(text):
    return HOME_PATTERN.match(text.strip()) is not None


def handle_home_button(user_key, platform, text):
    """
    "🏠 已回台灣：移到日常": ends the trip and moves the TWD expense that
    was just recorded in it to Daily mode.
    """
    match = HOME_PATTERN.match(text.strip())
    code = match.group(1).upper()
    amount = float(match.group(2))

    trip_name = get_active_trip(user_key)

    if is_default_trip(trip_name):
        return "🏠 目前已經是日常模式。"

    target = find_button_target(user_key, code, amount)

    if target is None:
        return NOT_FOUND

    row = target.get("row_number")
    trip_expenses = [e for e in list_expenses(user_key, trip_name) if e.get("row_number") != row]

    ok, summary = end_trip(user_key, trip_name, trip_expenses)

    if not ok:
        return NOT_SWITCHED + "\n這筆仍在旅程裡。"

    item = target.get("item", "")
    twd = to_number(target.get("converted_twd", 0))

    saved = log_expense(
        user_key, "Default", platform, item, code, amount, twd,
        target.get("category", "")
    )

    if not saved:
        return "\n".join(summary + [
            "",
            "🏠 已回到日常模式",
            f"⚠️ 「{item}」沒有搬到日常（Google Sheets 沒有確認），仍在旅程「{trip_name}」裡。"
        ])

    deleted = delete_expense(user_key, row)
    LAST_RECENT_EXPENSES.pop(user_key, None)

    lines = summary + ["", "🏠 已回到日常模式"]

    if deleted and deleted.get("success") is True:
        lines.append(f"↪️ 「{item}」{amount_text(amount, code, twd)} 已移到日常")
    else:
        lines.append(
            f"⚠️ 「{item}」已記到日常，但旅程裡的那筆沒有刪除（Google Sheets 沒有確認）。"
        )

    return "\n".join(lines)


def is_currency_choice(user_key, text):
    stripped = text.strip().upper()

    if re.fullmatch(r"CUR [A-Z]{3}", stripped):
        return True

    return user_key in PENDING_QUICK_RECORD and (is_known_currency(stripped) or find_extra_currency(text.strip()) is not None)


def handle_currency_choice(user_key, platform, text):
    code = text.strip().upper().replace("CUR ", "")

    if not is_known_currency(code):
        # 「英鎊」 typed as the answer.
        code = find_extra_currency(text.strip()) or code

    pending = PENDING_QUICK_RECORD.pop(user_key, None)

    if not pending:
        return (
            "這個選項已過期（伺服器休息過，等待中的花費沒有保留），"
            "請重新輸入要記的花費，例如：拉麵 1200"
        )

    if not is_known_currency(code):
        return "不支援這個幣別，請重新輸入，例如：拉麵 JPY 1200"

    trip_name = get_active_trip(user_key)

    if trip_name != pending["trip_name"]:
        return "目前旅程已改變，這筆沒有記錄。請重新輸入。"

    if "lines" in pending:
        return handle_many_lines(user_key, platform, pending["lines"], currency_choice=code)

    expenses = list_expenses(user_key, trip_name)
    previous_total = sum(to_number(e.get("converted_twd", 0)) for e in expenses)

    return record(
        user_key, platform, trip_name,
        pending["item"], pending["amount"], code, previous_total
    )


# -------------------------
# Undo
# -------------------------

BUTTON_PATTERN = re.compile(
    r"(?i)^(UNDO|CMP|CAT (?:" + "|".join(CATEGORIES) + r")) ([A-Z]{3}) (\d+(?:\.\d+)?)$"
)


def is_undo_command(text):
    return re.fullmatch(r"(?i)UNDO [A-Z]{3} \d+(\.\d+)?", text.strip()) is not None


def is_record_button(text):
    """Category (CAT 餐飲 JPY 1200) and 改成比價 (CMP JPY 1200) buttons."""
    match = BUTTON_PATTERN.match(text.strip())
    return match is not None and not match.group(1).upper().startswith("UNDO")


def recorded_recently(timestamp):
    """Apps Script sends dates like 2026-12-01T04:20:00.000Z (UTC)."""
    match = re.match(r"(\d{4})-(\d\d)-(\d\d)T(\d\d):(\d\d):(\d\d)", str(timestamp))

    if not match or not str(timestamp).endswith("Z"):
        return False

    when = dt.datetime(*map(int, match.groups()), tzinfo=dt.timezone.utc)

    age = dt.datetime.now(dt.timezone.utc) - when

    return dt.timedelta(0) <= age <= dt.timedelta(hours=UNDO_WINDOW_HOURS)


def find_button_target(user_key, code, amount):
    """
    The newest expense in the active trip with this currency and amount,
    recorded in the last 24 hours. Buttons identify their expense this
    way, so they keep working after the server restarts.
    """
    trip_name = get_active_trip(user_key)

    for expense in recent_expenses(user_key, trip_name, 5):
        same_currency = str(expense.get("currency", "")).upper() == code
        same_amount = abs(to_number(expense.get("original_price")) - amount) < 0.005

        if same_currency and same_amount and recorded_recently(expense.get("timestamp")):
            return expense

    return None


NOT_FOUND = (
    "找不到這筆花費（可能已經取消，或已超過 24 小時）。\n"
    "要處理其他花費，請輸入 RECENT。"
)


def delete_target(user_key, target):
    """Returns (ok, deleted_expense)."""
    result = delete_expense(user_key, target.get("row_number"))

    LAST_RECENT_EXPENSES.pop(user_key, None)

    if not result or result.get("success") is not True:
        return False, None

    return True, (result.get("deleted_expense") or target)


def handle_undo(user_key, text):
    _, code, amount_text_ = text.strip().split()
    code = code.upper()
    amount = float(amount_text_)

    target = find_button_target(user_key, code, amount)

    if target is None:
        return NOT_FOUND

    ok, deleted = delete_target(user_key, target)

    if not ok:
        return "❌ 取消失敗，沒有刪除任何資料。請輸入 RECENT 確認後再試。"

    twd = to_number(deleted.get("converted_twd", 0))

    return f"↩️ 已取消：{deleted.get('item', '')} {amount_text(amount, code, twd)}"


def handle_record_button(user_key, text, price_compare):
    match = BUTTON_PATTERN.match(text.strip())
    action = match.group(1)
    code = match.group(2).upper()
    amount = float(match.group(3))

    target = find_button_target(user_key, code, amount)

    if target is None:
        return NOT_FOUND

    item = target.get("item", "")

    if action.upper().startswith("CAT"):
        category = action.split()[1]

        if not set_expense_category(user_key, target, category):
            return (
                "❌ 分類沒有儲存。\n"
                "（Google Sheets 沒有確認；如果一直這樣，代表 Apps Script 還沒加上分類功能。）"
            )

        twd = to_number(target.get("converted_twd", 0))

        return Reply(
            f"🏷️ 已分類：{item} {amount_text(amount, code, twd)} → {category_label(category)}",
            [("↩️ 取消這筆", f"UNDO {code} {money_ref(amount)}")]
        )

    # CMP: the item was a price check, not a purchase.
    ok, _ = delete_target(user_key, target)

    if not ok:
        return "❌ 無法取消這筆記帳，沒有做任何變更。請輸入 RECENT 確認後再試。"

    result = as_reply(price_compare(user_key, f"{item} {code} {money_ref(amount)}"))

    return Reply(
        f"↩️ 已取消記帳「{item}」，改為比價：\n\n{result.text}",
        result.buttons
    )


# -------------------------
# 🛒 買了 (from a price check)
# -------------------------

BUY_PATTERN = re.compile(r"(?i)^BUY ([A-Z]{3}) (\d+(?:\.\d+)?) (.+)$")


def is_buy_button(text):
    return BUY_PATTERN.match(text.strip()) is not None


def handle_buy(user_key, platform, text):
    match = BUY_PATTERN.match(text.strip())
    code = match.group(1).upper()
    amount = float(match.group(2))
    item = normalize_spaces(match.group(3))

    if not is_known_currency(code) or amount <= 0 or not item:
        return "❌ 無法記錄這筆，請直接輸入，例如：拉麵 1200"

    trip_name = get_active_trip(user_key)
    expenses = list_expenses(user_key, trip_name)
    previous_total = sum(to_number(e.get("converted_twd", 0)) for e in expenses)

    return record(user_key, platform, trip_name, item, amount, code, previous_total,
                  allow_compare=False)


def money_ref(amount):
    """Amount as written in button data: 1200, 59.9."""
    amount = float(amount)
    return str(int(amount)) if amount.is_integer() else str(amount)


# -------------------------
# Price check with 比價
# -------------------------

def compare_argument(text):
    """Returns the text after a 比價 / compare prefix, or None."""
    stripped = text.strip()
    lower = stripped.lower()

    for prefix in COMPARE_PREFIXES:
        if lower.startswith(prefix.lower()):
            rest = stripped[len(prefix):]

            # "checkout 100" is not "check out 100".
            if prefix.isascii() and rest and not rest[0].isspace():
                continue

            return rest.strip()

    return None


COMPARE_USAGE = (
    "用法：比價 AirPods Pro USD 199\n"
    "（在旅程中可省略幣別）\n"
    "知道台灣價可一起輸入：比價 AirPods Pro USD 199 台灣 7490"
)


def handle_compare(user_key, argument, price_compare):
    if not argument:
        return COMPARE_USAGE

    # "比價 手帕 JPY 3000 台灣 450": the Taiwan price is typed in the same line.
    argument, taiwan_price = split_taiwan_price(argument)

    text = argument

    if detect_currency(argument) is None:
        trip_name = get_active_trip(user_key)
        code = trip_currency(list_expenses(user_key, trip_name), trip_name)

        if code and code != "TWD":
            text = f"{argument} {code}"

    return price_compare(user_key, text, taiwan_price=taiwan_price) or COMPARE_USAGE
