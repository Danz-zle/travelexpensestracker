import re
import time

from currency_utils import (
    convert_to_twd,
    extract_last_number,
    parse_message
)
from formatters import (
    bucket_label,
    format_budget_block,
    format_money,
    is_default_trip,
    money_text as money
)
from sheets_api import (
    SheetsUnavailable,
    calculate_total_expenses,
    delete_expense,
    get_active_trip,
    get_budget,
    get_budget_info,
    list_expenses,
    log_expense,
    recent_expenses,
    set_budget,
    to_number
)
from categories import guess_category
from commands import reports
from replies import Reply
from state import (
    LAST_RECENT_EXPENSES,
    LAST_SHOWN_LIST,
    PENDING_EXPENSE_DELETE
)


NOT_SAVED_MESSAGE = (
    "❌ 未記錄：Google Sheets 沒有確認儲存。\n"
    "請稍後再傳一次。"
)

TOTAL_UNAVAILABLE_NOTE = "\n\n⚠️ 暫時無法讀取總額，稍後輸入 EXPENSE 查看。"

SPENT_USAGE = (
    "用法：SPENT 午餐 JPY 1200\n"
    "（其實直接輸入「午餐 1200」就可以）\n\n"
    "一次記多筆：每行一筆，直接傳就好\n"
    "午餐 1200\n"
    "計程車 JPY 2000"
)


def remove_command(text, command):
    return re.sub(
        r"(?i)^" + re.escape(command),
        "",
        text
    ).strip()


def is_spent_command(text):
    return text.lower().startswith("spent")


def is_expense_command(text):
    return text.lower().strip() in [
        "expense",
        "expenses",
        "spending",
        "花費",
        "支出"
    ]


def is_budget_command(text):
    return text.lower().startswith("budget")


def is_recent_command(text):
    return text.lower().startswith("recent")


def is_deleteexpense_command(text):
    return text.lower().startswith("deleteexpense")


def is_yesdelete_command(text):
    return text.lower().strip() == "yesdelete"


def is_cancel_command(text):
    return text.lower().strip() in [
        "cancel",
        "取消"
    ]


def parse_amount(text):
    """
    Last number in the text, understanding 30,000 and 1,234.56.
    Returns None for no number or a negative number.
    """
    value, _ = extract_last_number(text)
    return value


def has_digit(text):
    return re.search(r"\d", text) is not None


def parse_recent_limit(text):
    numbers = re.findall(
        r"\d+",
        text
    )

    if not numbers:
        return 10

    limit = int(numbers[-1])

    if limit < 1:
        return 10

    if limit > 30:
        return 30

    return limit


def parse_deleteexpense_index(text):
    numbers = re.findall(
        r"\d+",
        text
    )

    if not numbers:
        return None

    return int(numbers[-1])


def parse_bulk_spent_items(text):
    cleaned = remove_command(
        text,
        "spent"
    )

    if not cleaned:
        return []

    lines = cleaned.splitlines()
    results = []

    for line in lines:
        line = line.strip()

        if not line:
            continue

        item_name, price, currency = parse_message(line)

        if item_name and price is not None and currency:
            results.append({
                "item": item_name,
                "price": price,
                "currency": currency,
                "raw": line
            })
        else:
            results.append({
                "error": True,
                "raw": line
            })

    return results


def build_budget_reply_after_spent(user_key, trip_name):
    """
    Called only after the expense was confirmed saved.
    A failed read here must not hide that the save succeeded.
    """
    try:
        total, expenses = reports.bucket_totals(user_key, trip_name)

        budget = get_budget(
            user_key,
            trip_name
        )
    except SheetsUnavailable:
        return TOTAL_UNAVAILABLE_NOTE

    return "\n\n" + format_budget_block(budget, total)


def handle_single_spent(user_key, platform, text):
    cleaned = remove_command(
        text,
        "spent"
    )

    item_name, price, currency = parse_message(cleaned)

    if currency is None or item_name is None:
        return SPENT_USAGE

    trip_name = get_active_trip(user_key)
    expenses = list_expenses(user_key, trip_name)
    previous_total = reports.bucket_total(trip_name, expenses)

    # Imported here: commands.quick imports modules that import this one.
    from commands.quick import record

    # Same reply, buttons and checks as the one-line "拉麵 1200".
    return record(user_key, platform, trip_name, item_name, price, currency, previous_total)


def handle_bulk_spent(user_key, platform, text):
    parsed_items = parse_bulk_spent_items(text)

    if not parsed_items:
        return handle_single_spent(
            user_key,
            platform,
            text
        )

    trip_name = get_active_trip(user_key)

    recorded_lines = []
    error_lines = []
    added_total = 0
    recorded_count = 0

    for item in parsed_items:
        if item.get("error"):
            error_lines.append(
                f"⚠️ 看不懂，未記錄：{item.get('raw')}"
            )
            continue

        converted_twd = convert_to_twd(
            item["price"],
            item["currency"]
        )

        if converted_twd is None:
            error_lines.append(
                f"⚠️ 匯率查詢失敗，未記錄：{item.get('raw')}"
            )
            continue

        rounded_twd = round(converted_twd)

        saved = log_expense(
            user_key,
            trip_name,
            platform,
            item["item"],
            item["currency"],
            item["price"],
            rounded_twd,
            guess_category(item["item"])
        )

        if not saved:
            error_lines.append(
                f"❌ 未儲存，請重傳：{item.get('raw')}"
            )
            continue

        recorded_count += 1
        added_total += rounded_twd

        recorded_lines.append(
            f"{recorded_count}. {item['item']} → NT${money(rounded_twd)}"
        )

    if recorded_count == 0:
        reply = "❌ 沒有記錄任何花費。"

        if error_lines:
            reply += "\n\n" + "\n".join(error_lines)

        return reply + "\n\n" + SPENT_USAGE

    reply = (
        f"✅ 已記錄 {recorded_count} 筆｜{bucket_label(trip_name)}\n\n"
        + "\n".join(recorded_lines) +
        f"\n\n本次新增 NT${money(added_total)}"
    )

    if error_lines:
        reply += "\n\n" + "\n".join(error_lines)

    reply += build_budget_reply_after_spent(
        user_key,
        trip_name
    )

    return reply


def handle_spent(user_key, platform, text):
    cleaned = remove_command(
        text,
        "spent"
    )

    if "\n" in cleaned.strip():
        # Same as several lines without SPENT: one record per line, the
        # currency on each line is optional (trip currency, 日常 = TWD).
        from commands.quick import handle_many_lines, message_lines
        return handle_many_lines(user_key, platform, message_lines(cleaned))

    return handle_single_spent(
        user_key,
        platform,
        text
    )


def handle_budget(user_key, text):
    from commands import pace  # imports reports, which must not import us back

    argument = remove_command(text, "budget")
    with_days = pace.split_budget_argument(argument)

    if with_days is not None:
        return handle_budget_with_days(user_key, *with_days)

    budget = parse_amount(argument)

    if budget is None and has_digit(argument):
        return "預算必須是正數，例如：BUDGET 30000（旅程可加天數：BUDGET 30000 5天）"

    trip_name = get_active_trip(user_key)

    if budget is None:
        current_budget = get_budget(
            user_key,
            trip_name
        )

        if current_budget is None:
            if is_default_trip(trip_name):
                return (
                    f"{bucket_label(trip_name)}\n"
                    "尚未設定每月預算。設定：BUDGET 20000（每月 1 號重新計算）"
                )

            return (
                f"{bucket_label(trip_name)}\n"
                "尚未設定預算。設定：BUDGET 30000"
            )

        total, expenses = reports.bucket_totals(user_key, trip_name)

        if is_default_trip(trip_name):
            month = reports.now().month
            reply = (
                f"💰 {bucket_label(trip_name)}｜{month} 月預算\n"
                f"{format_budget_block(current_budget, total)}"
            )
            line = pace.month_line(current_budget, expenses)
            return reply + (f"\n\n{line}" if line else "")

        reply = (
            f"💰 {bucket_label(trip_name)}\n"
            f"{format_budget_block(current_budget, total)}"
        )

        if not is_default_trip(trip_name):
            _, days = get_budget_info(user_key, trip_name)
            line = pace.daily_line(current_budget, days, expenses)

            if line:
                reply += f"\n\n{line}"
            elif not days:
                reply += "\n\n📅 設定天數可看「今天還能花」：天數 5"

        return reply

    days = None

    if not is_default_trip(trip_name):
        _, days = get_budget_info(user_key, trip_name)

    # Apps Script Version 11 keeps the saved days when none are sent.
    saved = set_budget(
        user_key,
        trip_name,
        budget
    )

    if not saved:
        return "❌ 預算未儲存：Google Sheets 沒有確認，請稍後再試。"

    if is_default_trip(trip_name):
        return monthly_budget_saved(user_key, trip_name, budget)

    if not days:
        return pace.ask_days(trip_name, budget)

    return pace.days_saved_reply(user_key, trip_name, budget, days)


def monthly_budget_saved(user_key, trip_name, budget):
    """日常: the budget is per month (4 Dec 2026)."""
    from commands import pace

    lines = [f"✅ 每月預算已設定：{bucket_label(trip_name)} NT${money(budget)}（每月 1 號重新計算）"]

    try:
        line = pace.month_line(budget, list_expenses(user_key, trip_name))
    except SheetsUnavailable:
        line = None

    if line:
        lines.append(line)

    return "\n".join(lines)


def handle_budget_with_days(user_key, budget, days):
    """「BUDGET 30000 5天」 (budget and days) or 「BUDGET 5天」 (days only)."""
    from commands import pace

    if budget is None:
        return pace.handle_days(user_key, f"天數 {days}")

    trip_name = get_active_trip(user_key)

    if budget <= 0:
        return "預算必須是正數，例如：BUDGET 30000 5天"

    if is_default_trip(trip_name):
        if not set_budget(user_key, trip_name, budget):
            return "❌ 預算未儲存：Google Sheets 沒有確認，請稍後再試。"

        return monthly_budget_saved(user_key, trip_name, budget) + "\n（日常是每月預算，不用天數）"

    if not pace.valid_days(days):
        return f"天數要在 1 到 {pace.MAX_DAYS} 之間，例如：BUDGET 30000 5天"

    problem = pace.save_days(user_key, trip_name, budget, days)

    if problem:
        return problem

    return pace.days_saved_reply(user_key, trip_name, budget, days)


def handle_expense(user_key):
    trip_name = get_active_trip(user_key)

    expenses = list_expenses(
        user_key,
        trip_name
    )

    budget = get_budget(
        user_key,
        trip_name
    )

    if not expenses:
        reply = f"📊 {bucket_label(trip_name)}\n還沒有花費紀錄。"

        if budget is None:
            reply += "\n\n記帳：拉麵 1200\n設定預算：BUDGET 30000"
        else:
            reply += f"\n預算 NT${money(budget)}"

        return reply

    total = 0
    lines = []

    for index, expense in enumerate(expenses, start=1):
        item = expense.get("item", "")
        currency = str(expense.get("currency", "") or "").upper()
        original_price = to_number(expense.get("original_price", 0))
        converted_twd = to_number(expense.get("converted_twd", 0))
        total += converted_twd

        # Foreign expenses show what was paid, then NT$ (same as RECENT).
        if currency and currency != "TWD" and original_price:
            amount = f"{currency} {money(original_price)} ≈ NT${money(converted_twd)}"
        else:
            amount = f"NT${money(converted_twd)}"

        mark = " 📄" if str(expense.get("details") or "").strip() else ""
        lines.append(f"{index}. {item} {amount}{mark}")

    summary = (
        f"📊 全部明細｜{bucket_label(trip_name)}\n"
        f"{format_budget_block(budget, total)}\n\n"
        + "\n".join(lines)
    )

    remember_shown_list(user_key, trip_name, expenses)
    with_details = [i for i, e in enumerate(expenses, start=1) if str(e.get("details") or "").strip()]

    if with_details:
        n = with_details[-1]
        summary += f"\n\n📄 = 有收據內容，例如第 {n} 筆：內容 {n}"

    if len(summary) > 4500:
        summary = summary[:4400] + "\n\n…太多筆了，完整明細請看 Google Sheet。"

    return summary


def handle_recent(user_key, text):
    trip_name = get_active_trip(user_key)
    limit = parse_recent_limit(text)

    expenses = recent_expenses(
        user_key,
        trip_name,
        limit
    )

    # A new list always replaces the old numbering, even when empty,
    # so an old number can never select an expense from another list.
    LAST_RECENT_EXPENSES[user_key] = {}

    if not expenses:
        return f"🧾 {bucket_label(trip_name)}\n還沒有花費紀錄。\n記帳：拉麵 1200"

    lines = []
    shown_total = 0

    for index, expense in enumerate(expenses, start=1):
        item = expense.get("item", "")
        currency = expense.get("currency", "")
        original_price = to_number(expense.get("original_price", 0))
        converted_twd = to_number(expense.get("converted_twd", 0))

        shown_total += converted_twd

        LAST_RECENT_EXPENSES[user_key][index] = expense

        if str(currency).upper() == "TWD":
            amount = f"NT${money(original_price)}"
        else:
            amount = f"{currency} {money(original_price)} ≈ NT${money(converted_twd)}"

        mark = " 📄" if str(expense.get("details") or "").strip() else ""
        lines.append(f"{index}. {item}  {amount}{mark}")

    remember_shown_list(user_key, trip_name, expenses)
    with_details = [i for i, e in enumerate(expenses, start=1) if str(e.get("details") or "").strip()]

    return Reply(
        f"🧾 最近 {len(lines)} 筆｜{bucket_label(trip_name)}\n\n"
        + "\n".join(lines) +
        f"\n\n合計 NT${money(shown_total)}\n"
        "刪除第 2 筆：DELETEEXPENSE 2｜更多：RECENT 20"
        + (f"\n📄 = 有收據內容，看第 {with_details[0]} 筆：內容 {with_details[0]}" if with_details else ""),
        [("📅 本月明細", "本月明細") if is_default_trip(trip_name) else ("📅 本趟明細", "本趟明細")]
    )


DETAILS_PATTERN = re.compile(r"^\s*(內容|内容|收據內容|收据内容|details)\s*(\d{1,3})?\s*$", re.IGNORECASE)
SHOWN_LIST_MINUTES = 30


def remember_shown_list(user_key, trip_name, expenses):
    """「內容 N」 follows the numbers of the list the user just saw:
    EXPENSE counts oldest first, 明細 newest first."""
    LAST_SHOWN_LIST[user_key] = {
        "time": time.time(),
        "trip": trip_name,
        "items": {i: e for i, e in enumerate(expenses, start=1)},
    }


def shown_expense(user_key, trip_name, index):
    shown = LAST_SHOWN_LIST.get(user_key)

    if not shown or shown["trip"] != trip_name or time.time() - shown["time"] > SHOWN_LIST_MINUTES * 60:
        return None

    return shown["items"].get(index)


def is_receipt_details_command(text):
    return DETAILS_PATTERN.match(text or "") is not None


def handle_receipt_details(user_key, text):
    """
    「內容 3」: the translated receipt items of record 3 in the list the
    user saw last (EXPENSE or 明細, within 30 minutes); otherwise 明細 #3.
    「內容」: the newest record that has them (within the last 20).
    """
    number = DETAILS_PATTERN.match(text).group(2)
    trip_name = get_active_trip(user_key)
    expense = None

    if number is None:
        expenses = recent_expenses(user_key, trip_name, 20)
        found = [i for i, e in enumerate(expenses, start=1) if str(e.get("details") or "").strip()]

        if not found:
            return (
                f"📄 {bucket_label(trip_name)} 最近 20 筆沒有收據內容。\n"
                "拍收據、按 ✅ 記帳，就會保存翻譯好的內容。"
            )

        index = found[0]
    else:
        index = int(number)

        if index < 1:
            return "請輸入編號，例如：內容 1"

        expense = shown_expense(user_key, trip_name, index)

        if expense is None:
            expenses = recent_expenses(user_key, trip_name, max(10, index))

    if expense is None:
        if index > len(expenses):
            return f"🧾 {bucket_label(trip_name)} 沒有第 {index} 筆。輸入「明細」看編號。"

        expense = expenses[index - 1]
    item = expense.get("item", "")
    currency = str(expense.get("currency", "") or "").upper()
    original_price = to_number(expense.get("original_price", 0))
    details = str(expense.get("details") or "").strip()

    if not details:
        return (
            f"📄 第 {index} 筆「{item}」沒有收據內容。\n"
            "只有拍收據、按 ✅ 記帳的才會保存內容。"
        )

    lines = details.split("\n")
    shown = []
    used = 0

    # One chat message holds 4,096 characters (Telegram).
    for n, line in enumerate(lines, start=1):
        entry = f"{n}. {line}"

        if used + len(entry) > 3800:
            shown.append(f"…還有 {len(lines) - n + 1} 項（訊息放不下；完整內容在 Google Sheets 的 details 欄）")
            break

        shown.append(entry)
        used += len(entry) + 1

    numbered = "\n".join(shown)

    return f"📄 {item}  {currency} {money(original_price)} 的內容：\n\n{numbered}"


def handle_deleteexpense(user_key, text):
    index = parse_deleteexpense_index(text)

    if index is None:
        return "請先輸入 RECENT，再用編號刪除，例如：DELETEEXPENSE 2"

    recent_map = LAST_RECENT_EXPENSES.get(user_key)

    if not recent_map or index not in recent_map:
        return "找不到這個編號，請先重新輸入 RECENT。"

    expense = recent_map[index]

    if not expense.get("row_number"):
        return "無法選擇這筆花費，請重新輸入 RECENT。"

    PENDING_EXPENSE_DELETE[user_key] = expense

    item = expense.get("item", "")
    currency = expense.get("currency", "")
    original_price = to_number(expense.get("original_price", 0))
    converted_twd = to_number(expense.get("converted_twd", 0))
    trip_name = expense.get("trip_name", "")

    return Reply(
        "⚠️ 確定刪除這筆？\n"
        f"{bucket_label(trip_name)}｜{item} {currency} {money(original_price)}"
        f" ≈ NT${money(converted_twd)}",
        [("🗑️ 確定刪除", "YESDELETE"), ("取消", "CANCEL")]
    )


def same_expense(a, b):
    """
    True when two expense records describe the same saved row.
    """
    fields = ["row_number", "timestamp", "item", "currency", "converted_twd"]

    for field in fields:
        if str(a.get(field, "")) != str(b.get(field, "")):
            return False

    return True


def handle_yesdelete_expense(user_key):
    expense = PENDING_EXPENSE_DELETE.pop(user_key, None)

    if not expense:
        return "目前沒有等待確認的刪除。"

    row_number = expense.get("row_number")
    trip_name = expense.get("trip_name", "")

    # Check the row still holds the same expense. Rows shift when other
    # rows are added or deleted, and deletion works by row position.
    current_rows = list_expenses(user_key, trip_name)

    still_there = any(
        same_expense(expense, row) for row in current_rows
    )

    if not still_there:
        LAST_RECENT_EXPENSES.pop(user_key, None)

        return (
            "⚠️ 未刪除：選擇後花費清單已變動，為安全起見沒有刪除。\n"
            "請重新輸入 RECENT 再選一次。"
        )

    result = delete_expense(
        user_key,
        row_number
    )

    # Row numbers in the old list are now out of date either way.
    LAST_RECENT_EXPENSES.pop(user_key, None)

    if not result or result.get("success") is not True:
        return "❌ 刪除失敗，沒有刪除任何資料。請重新輸入 RECENT 再試。"

    deleted = result.get("deleted_expense") or {}

    item = deleted.get("item", expense.get("item", ""))
    currency = deleted.get("currency", expense.get("currency", ""))
    original_price = to_number(deleted.get("original_price", expense.get("original_price", 0)))
    converted_twd = to_number(deleted.get("converted_twd", expense.get("converted_twd", 0)))
    deleted_trip = deleted.get("trip_name", trip_name)

    reply = (
        f"🗑️ 已刪除：{item} {currency} {money(original_price)}"
        f" ≈ NT${money(converted_twd)}"
    )

    try:
        total, expenses = reports.bucket_totals(user_key, deleted_trip)
        reply += f"\n{bucket_label(deleted_trip)}｜{reports.total_word(deleted_trip)} NT${money(total)}"
    except SheetsUnavailable:
        reply += TOTAL_UNAVAILABLE_NOTE

    return reply


def handle_cancel_expense_delete(user_key):
    if user_key in PENDING_EXPENSE_DELETE:
        PENDING_EXPENSE_DELETE.pop(
            user_key,
            None
        )

        return "✅ 已取消，沒有刪除任何資料。"

    return None
