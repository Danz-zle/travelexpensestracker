import re

from formatters import (
    bucket_label,
    format_money,
    is_default_trip,
    money_text as money
)
from replies import Reply
from commands.reports import bucket_total, trip_summary
from sheets_api import (
    SheetsUnavailable,
    calculate_total_expenses,
    delete_trips,
    get_active_trip,
    get_budget,
    list_expenses,
    list_trips,
    set_active_trip,
    trip_totals
)
from state import PENDING_TRIP_DELETE

END_TRIP_WORDS = [
    "結束旅程",
    "旅程結束",
    "结束旅程",
    "回家",
    "回台灣",
    "回台湾",
    "endtrip",
    "end trip"
]


def remove_command(text, command):
    return re.sub(
        r"(?i)^" + re.escape(command),
        "",
        text
    ).strip()


def is_newtrip_command(text):
    return text.lower().startswith("newtrip")


def is_usedefault_command(text):
    return text.lower().strip() in [
        "usedefault",
        "default",
        "dailymode",
        "daily",
        "日常模式"
    ] + END_TRIP_WORDS


def is_mytrips_command(text):
    return text.lower().strip() in [
        "mytrips",
        "mytrip",
        "trips",
        "triplist",
        "旅程",
        "我的旅程"
    ]


def is_deletetrip_command(text):
    return text.lower().startswith("deletetrip")


def is_confirmdelete_command(text):
    return text.lower().strip() == "confirmdelete"


def is_cancel_command(text):
    return text.lower().strip() in [
        "cancel",
        "取消"
    ]


def is_resettrip_command(text):
    return text.lower().strip() in [
        "resettrip",
        "reset trip",
        "重置旅程"
    ]


def parse_trip_names_for_delete(text):
    cleaned = remove_command(
        text,
        "deletetrip"
    )

    if not cleaned:
        return []

    lines = cleaned.splitlines()
    trip_names = []

    for line in lines:
        name = line.strip()

        if name:
            trip_names.append(name)

    return trip_names


NOT_SWITCHED = (
    "❌ 未切換：Google Sheets 沒有確認。\n"
    "目前旅程沒有改變，請稍後再試。"
)


def handle_newtrip(user_key, text):
    trip_name = remove_command(
        text,
        "newtrip"
    )

    if not trip_name:
        return "請加上旅程名稱，例如：NEWTRIP 北海道 2027"

    switched = set_active_trip(
        user_key,
        trip_name
    )

    if not switched:
        return NOT_SWITCHED

    try:
        budget = get_budget(
            user_key,
            trip_name
        )
    except SheetsUnavailable:
        budget = "unknown"

    reply = (
        f"✅ 目前旅程：🧳 {trip_name}\n"
        "之後的記帳都會記在這趟。結束時輸入：結束旅程"
    )

    if budget is None:
        reply += "\n💡 設定預算：BUDGET 30000"

    return reply


def end_trip(user_key, trip_name, expenses):
    """
    Switches to Daily mode and returns (ok, summary_lines).
    `expenses` are the trip's expenses to summarise.
    """
    if not set_active_trip(user_key, "Default"):
        return False, None

    return True, trip_summary(user_key, trip_name, expenses)


def handle_usedefault(user_key):
    """USEDEFAULT, 結束旅程, 回家: end the active trip with a summary."""
    trip_name = get_active_trip(user_key)

    if is_default_trip(trip_name):
        return "🏠 目前已經是日常模式。"

    expenses = list_expenses(user_key, trip_name)
    ok, summary = end_trip(user_key, trip_name, expenses)

    if not ok:
        return NOT_SWITCHED

    return "\n".join(summary + ["", "🏠 已回到日常模式，之後記帳用台幣。"])


def handle_mytrips(user_key):
    trips = list_trips(user_key)

    if not trips:
        return (
            "📂 還沒有旅程。\n"
            "建立旅程：NEWTRIP 北海道 2027"
        )

    active_lines = []
    other_lines = []

    # One Apps Script call for every trip's total and budget (Version 9).
    # Older Apps Script: fall back to two calls per trip (slow).
    numbers = trip_totals(user_key)

    for trip in trips:
        trip_name = trip.get("trip_name", "")
        is_active = str(trip.get("is_active", "")).lower() == "true"

        if numbers is not None:
            totals, budgets = numbers
            total = totals.get(str(trip_name), 0)
            budget = budgets.get(str(trip_name))
        else:
            total, expenses = calculate_total_expenses(
                user_key,
                trip_name
            )

            budget = get_budget(
                user_key,
                trip_name
            )

        # 日常 counts this month only (its budget is per month).
        if is_default_trip(trip_name):
            total = bucket_total(trip_name, list_expenses(user_key, trip_name))
            line = f"{bucket_label(trip_name)}（本月）  NT${money(total)}"
        else:
            line = f"{bucket_label(trip_name)}  NT${money(total)}"

        if budget is not None:
            remaining = budget - total

            if remaining < 0:
                line += f"（超出 NT${money(-remaining)}）"
            else:
                line += f"（剩 NT${money(remaining)}）"

        if is_active:
            active_lines.append("▶️ " + line + "　← 目前")
        else:
            other_lines.append("・" + line)

    message = "📂 我的旅程\n\n" + "\n".join(active_lines + other_lines)

    message += (
        "\n\n切換或建立：NEWTRIP 名稱\n"
        "結束旅程：結束旅程\n"
        "刪除：DELETETRIP 名稱"
    )

    # On a trip: end it with one tap (sends 結束旅程).
    if active_lines and not any(
        is_default_trip(t.get("trip_name", ""))
        for t in trips if str(t.get("is_active", "")).lower() == "true"
    ):
        return Reply(message, [("🏁 結束旅程", "結束旅程")])

    return message


def handle_deletetrip(user_key, text):
    trip_names = parse_trip_names_for_delete(text)

    if not trip_names:
        return (
            "請加上要刪除的旅程名稱，例如：DELETETRIP 北海道 2027\n"
            "（一次刪多個：每行一個名稱；日常無法刪除）"
        )

    valid_names = []
    skipped_names = []

    for trip_name in trip_names:
        if is_default_trip(trip_name):
            skipped_names.append(trip_name)
        else:
            valid_names.append(trip_name)

    if not valid_names:
        return "⚠️ 沒有可刪除的旅程（日常無法刪除）。"

    PENDING_TRIP_DELETE[user_key] = valid_names

    lines = []

    for index, trip_name in enumerate(valid_names, start=1):
        lines.append(
            f"{index}. {trip_name}"
        )

    message = (
        "⚠️ 確定刪除以下旅程？\n"
        + "\n".join(lines) +
        "\n\n會一起刪除：旅程、預算、以及這些旅程的所有花費。無法復原。"
    )

    if skipped_names:
        message += "\n\n已略過（日常無法刪除）：" + "、".join(skipped_names)

    return Reply(
        message,
        [("🗑️ 確定刪除", "CONFIRMDELETE"), ("取消", "CANCEL")]
    )


def handle_confirm_delete_trip(user_key):
    trip_names = PENDING_TRIP_DELETE.get(user_key)

    if not trip_names:
        return "目前沒有等待確認的旅程刪除。"

    PENDING_TRIP_DELETE.pop(
        user_key,
        None
    )

    result = delete_trips(
        user_key,
        trip_names
    )

    if not result or result.get("success") is not True:
        return (
            "❌ 旅程刪除未確認：Google Sheets 沒有回覆成功。\n"
            "請輸入 MYTRIPS 查看目前狀態，再決定是否重試。"
        )

    deleted_trips = result.get("deleted_trips", [])
    deleted_expenses = result.get("deleted_expenses", 0)
    deleted_budgets = result.get("deleted_budgets", 0)
    skipped_trips = result.get("skipped_trips", [])

    reply = (
        f"🗑️ 已刪除 {len(deleted_trips)} 個旅程"
        f"（{deleted_expenses} 筆花費、{deleted_budgets} 個預算）"
    )

    if deleted_trips:
        reply += "：" + "、".join(str(name) for name in deleted_trips)

    reply += "\n🏠 已回到日常模式"

    if skipped_trips:
        skipped_lines = []

        for item in skipped_trips:
            skipped_lines.append(
                f"{item.get('trip_name')} - {item.get('reason')}"
            )

        reply += "\n\n已略過：\n" + "\n".join(skipped_lines)

    return reply


def handle_cancel_trip_delete(user_key):
    if user_key in PENDING_TRIP_DELETE:
        PENDING_TRIP_DELETE.pop(
            user_key,
            None
        )

        return "✅ 已取消，沒有刪除任何旅程。"

    return None


def handle_resettrip():
    return (
        "⚠️ RESETTRIP 已停用，以免誤刪歷史資料。\n"
        "刪除指定旅程：DELETETRIP 名稱｜查看旅程：MYTRIPS"
    )
