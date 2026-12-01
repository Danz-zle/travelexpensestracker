from exchange import convert_currency

from config import SUPPORTED_CURRENCIES
from currency_utils import parse_rate_command
from formatters import (
    bucket_label,
    format_budget_block,
    format_money,
    supported_currency_text
)
from sheets_api import (
    calculate_total_expenses,
    get_active_trip,
    get_budget,
    list_taiwan_prices_from_sheet
)


def is_start_command(text):
    return text.lower().strip() in [
        "start",
        "/start",
        "開始",
        "開始使用"
    ]


def is_help_command(text):
    return text.lower().strip() in [
        "help",
        "/help",
        "menu",
        "指令",
        "幫助"
    ]


def is_status_command(text):
    return text.lower().strip() in [
        "status",
        "狀態"
    ]


def is_rate_command(text):
    return text.lower().startswith("rate")


def handle_start():
    return (
        "👋 歡迎使用 Travel Expense Tracker\n\n"
        "💰 記帳：直接輸入\n"
        "拉麵 1200\n"
        "（旅程中自動用當地幣別，也可寫：拉麵 JPY 1200）\n\n"
        "🔍 比價（海外價 vs 台灣價）：\n"
        "比價 AirPods Pro USD 199\n\n"
        "🧳 開始旅程：NEWTRIP 北海道 2027\n"
        "🏁 旅程結束：結束旅程\n"
        "📊 查看花費：今天 ・ 本月 ・ 本趟\n\n"
        "📖 全部指令：HELP\n"
        "👇 常用功能都在下方選單"
    )


def handle_help():
    return (
        "📖 使用說明 / Guide\n"
        "（最常用的功能都在下方選單）\n\n"
        "💰 記帳\n"
        "拉麵 1200 → 用目前旅程的幣別\n"
        "拉麵 JPY 1200 → 指定幣別\n"
        "每筆都有「↩️ 取消這筆」按鈕\n"
        "批量：\n"
        "SPENT\n"
        "Lunch MYR 59.9\n"
        "Taxi MYR 20\n\n"
        "📊 花費統計（依分類）\n"
        "今天 ・ 昨天 ・ 本週 ・ 本月 ・ 上個月\n"
        "本趟 → 整趟合計、每日平均、預算\n\n"
        "🧾 明細與刪除\n"
        "EXPENSE → 本趟／日常全部明細\n"
        "RECENT → 最近 10 筆（RECENT 20 更多）\n"
        "DELETEEXPENSE 2 → 刪除 RECENT 第 2 筆\n"
        "BUDGET 30000 → 設定預算\n\n"
        "🧳 旅程\n"
        "NEWTRIP 北海道 2027 → 建立或切換旅程\n"
        "結束旅程 → 旅程總結並回到日常（同 USEDEFAULT）\n"
        "MYTRIPS → 所有旅程\n"
        "DELETETRIP 名稱 → 刪除旅程（含其花費）\n\n"
        "🔍 比價（海外價 vs 台灣價）\n"
        "比價 AirPods Pro USD 199\n"
        "旅程中可省略幣別：比價 AJ 球鞋 8999\n"
        "連台灣價一起：比價 AJ 球鞋 8999 台灣 3200\n"
        "台灣 7490 → 補上剛查詢商品的台灣價（同 TWPRICE 7490）\n"
        "ADDPRICE AirPods Pro 7490 → 先存台灣價\n"
        "UPDATEPRICE / DELETEPRICE / LISTPRICE\n\n"
        "💱 其他\n"
        "RATE JPY → 匯率\n"
        "STATUS → 目前狀態"
    )


def handle_status(user_key):
    items = list_taiwan_prices_from_sheet()
    trip_name = get_active_trip(user_key)
    total, expenses = calculate_total_expenses(
        user_key,
        trip_name
    )
    budget = get_budget(
        user_key,
        trip_name
    )

    return (
        "📊 Travel Expense Tracker Status\n"
        "目前狀態\n\n"
        "📂 Active Bucket / 目前花費分類\n"
        f"{bucket_label(trip_name)}\n\n"
        "🛍️ Smart Shopping / 智慧比價\n"
        f"Taiwan DB items / 台灣價格資料庫: {len(items)}\n\n"
        "💸 Expense Tracking / 旅費記帳\n"
        f"{format_budget_block(budget, total)}\n\n"
        "────────────────\n\n"
        "🌍 Supported currencies / 支援幣別:\n"
        f"{supported_currency_text()}\n\n"
        "📖 Type HELP for guide / 輸入 HELP 查看說明"
    )


def handle_rate(text):
    target_currency = parse_rate_command(text)

    if not target_currency:
        return (
            "Please use / 請使用:\n"
            "RATE JPY\n"
            "RATE USD\n"
            "RATE MYR\n"
            "RATE CNY\n\n"
            "Supported / 支援:\n"
            "TWD, JPY, USD, EUR, KRW, HKD, SGD, MYR, THB, VND, PHP, KHR, CNY"
        )

    if target_currency == "TWD":
        return (
            "💱 Current Rate Reference\n"
            "目前匯率參考\n\n"
            "NT$1 = TWD 1\n"
            "TWD 1000 = NT$1000"
        )

    one_twd_to_target = convert_currency(
        1,
        "TWD",
        target_currency
    )

    thousand_target_to_twd = convert_currency(
        1000,
        target_currency,
        "TWD"
    )

    if one_twd_to_target is None or thousand_target_to_twd is None:
        return "❌ Currency rate lookup failed."

    return (
        "💱 Current Rate Reference\n"
        "目前匯率參考\n\n"
        f"NT$1 ≈ {target_currency} {format_money(one_twd_to_target)}\n"
        f"{target_currency} 1000 ≈ NT${format_money(thousand_target_to_twd)}"
    )
