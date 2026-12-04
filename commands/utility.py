import ai_reader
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


TEST_NOTE = "（測試版：資料存在開發者的 Google 試算表，請勿記敏感資料）"


def handle_start():
    """/start on Telegram, and the welcome when someone adds the LINE bot."""
    media = (
        "📷 拍收據或價格標籤，自動翻成中文\n"
        "🎤 也可以直接講語音\n"
    ) if ai_reader.is_enabled() else ""

    return (
        "👋 歡迎使用 旅遊記帳小幫手\n"
        "日常＋出國記帳・比價・換算，打一句話就好\n\n"
        "💰 記帳：拉麵 1200（旅程中自動用當地幣別）\n"
        + media +
        "🔍 比價：比價 AirPods JPY 39800\n"
        "💱 換算：SGD 500 HKD\n"
        "📊 統計：今天花多少、今天還能花多少\n"
        "🧳 開始旅程：NEWTRIP 北海道 2027\n"
        "🏠 平常在台灣也能記帳，每月預算、今天還能花\n\n"
        "👇 常用功能都在下方選單，先點「說明」看看\n"
        + TEST_NOTE
    )


def handle_help():
    return (
        "📖 使用說明 / Guide\n"
        "（最常用的功能都在下方選單）\n\n"
        "💰 記帳\n"
        "拉麵 1200 → 用目前旅程的幣別\n"
        "拉麵 JPY 1200 → 指定幣別\n"
        "每筆都有「↩️ 取消這筆」按鈕\n"
        "一次記多筆（每行一筆）：\n"
        "午酒雞 250\n"
        "羊肉爐 500\n\n"
        "📊 花費統計（依分類）\n"
        "今天 ・ 昨天 ・ 本週 ・ 本月 ・ 上個月\n"
        "本趟 → 整趟合計、每日平均、預算\n\n"
        "🧾 明細與刪除\n"
        "明細 → 最近 10 筆（RECENT 20 更多）\n"
        "本月明細 ・ 上個月明細 ・ 本趟明細 → 依日期分組的全部紀錄\n"
        "12/1 → 那一天的紀錄\n"
        "DELETEEXPENSE 2 → 刪除「明細」第 2 筆\n\n"
        "💰 預算\n"
        "日常：BUDGET 20000 → 每月預算（每月 1 號重新計算）\n"
        "旅程：BUDGET 30000 5天 → 預算＋天數\n"
        "📊 統計 的「今天」會顯示「今天還能花」\n\n"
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
        "💱 換算（不記帳）\n"
        "SGD 500 HKD・500 新幣 換 港幣 → 任意幣別互換\n"
        "JPY 3000 → 台幣和刷卡價（旅程中只打 3000 也可以）\n"
        "換算 → 當地幣別換算表（換算 KRW 看其他幣別）\n\n"
        "⚙️ 其他\n"
        "STATUS → 目前狀態"
        + media_help()
    )


def media_help():
    """Shown only once photo and voice reading is switched on."""
    if not ai_reader.is_enabled():
        return ""

    return (
        "\n\n📷 照片 / 🎤 語音\n"
        "拍收據或價格標籤 → 讀出金額，按 ✅ 記帳 或 🔍 比價\n"
        "語音「拉麵 一千二」→ 直接記帳（可 ↩️ 取消）"
    )


def handle_status(user_key):
    items = list_taiwan_prices_from_sheet()
    trip_name = get_active_trip(user_key)
    from commands.reports import bucket_totals  # reports is light; avoids a start-up cycle
    total, expenses = bucket_totals(user_key, trip_name)
    budget = get_budget(
        user_key,
        trip_name
    )

    return (
        f"📊 目前：{bucket_label(trip_name)}\n"
        f"{format_budget_block(budget, total)}\n\n"
        f"🛍️ 已存台灣價：{len(items)} 項\n"
        f"💱 支援幣別：{supported_currency_text()}\n\n"
        "📖 全部指令：HELP"
    )


def handle_rate(text):
    target_currency = parse_rate_command(text)

    if not target_currency:
        return (
            "用法：RATE JPY\n"
            f"支援：{supported_currency_text()}"
        )

    if target_currency == "TWD":
        return "💱 NT$1 = TWD 1"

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
        return "❌ 匯率查詢失敗，請稍後再試。"

    return (
        "💱 目前匯率參考\n"
        f"NT$1 ≈ {target_currency} {format_money(one_twd_to_target)}\n"
        f"{target_currency} 1,000 ≈ NT${format_money(thousand_target_to_twd)}"
    )
