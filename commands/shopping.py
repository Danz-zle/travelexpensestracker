import re

from currency_utils import (
    extract_last_number,
    normalize_spaces,
    parse_message,
    convert_to_twd
)
from evaluator import evaluate_purchase, purchase_costs
from formatters import (
    format_currency_required_message,
    format_missing_price_message,
    format_money,
    format_result
)
from sheets_api import (
    delete_taiwan_price_from_sheet,
    find_taiwan_price_from_sheet,
    list_taiwan_prices_from_sheet,
    log_price_check_to_sheet,
    to_number,
    upsert_taiwan_price_in_sheet
)
from replies import Reply
from state import LAST_PENDING_ITEM

BUY_BUTTON_LABEL = "🛒 買了，記一筆"


def remove_command(text, command):
    return re.sub(
        r"(?i)^" + re.escape(command),
        "",
        text
    ).strip()


def is_listprice_command(text):
    return text.lower().strip() in [
        "listprice",
        "list",
        "prices",
        "清單"
    ]


def is_twprice_command(text):
    return text.lower().startswith("twprice")


def is_addprice_command(text):
    return text.lower().startswith("addprice")


def is_updateprice_command(text):
    return text.lower().startswith("updateprice")


def is_deleteprice_command(text):
    return text.lower().startswith("deleteprice")


def parse_positive_amount(text):
    """
    Last number in the text, understanding 7,490 and 1,234.56.
    Returns None for no number, zero or a negative number.
    """
    value, _ = extract_last_number(text)

    if value is None or value <= 0:
        return None

    return value


def parse_price_line(line):
    """
    Accepts "AirPods Pro 7490", "AirPods Pro, 7490" and "Sony 10,990".
    """
    line = line.strip()

    if not line:
        return None, None

    price, item_text = extract_last_number(line)

    if price is None or price <= 0:
        return None, None

    # Remove the separator comma left between item and price.
    item_name = normalize_spaces(item_text).rstrip(",，").strip()

    if item_name == "":
        return None, None

    return item_name, price


def parse_items_with_prices(text, command):
    """
    Returns (valid_items, invalid_lines).
    """
    cleaned = remove_command(text, command)

    if not cleaned:
        return [], []

    results = []
    invalid = []

    for line in cleaned.splitlines():
        if not line.strip():
            continue

        item_name, taiwan_price = parse_price_line(line)

        if item_name and taiwan_price:
            results.append({
                "item": item_name,
                "taiwan_price": taiwan_price
            })
        else:
            invalid.append(line.strip())

    return results, invalid


def parse_delete_items(text):
    cleaned = remove_command(text, "deleteprice")

    if not cleaned:
        return []

    results = []

    for line in cleaned.splitlines():
        item_name = normalize_spaces(line.replace(",", " "))

        if item_name:
            results.append(item_name)

    return results


def handle_listprice():
    items = list_taiwan_prices_from_sheet()

    if not items:
        return "📋 TaiwanPrices is empty.\n台灣價格資料庫目前是空的。"

    lines = []

    for index, item in enumerate(items, start=1):
        item_name = item.get("item", "")
        taiwan_price = to_number(item.get("taiwan_price", 0))

        lines.append(
            f"{index}. {item_name} → NT${format_money(taiwan_price)}"
        )

    message = "📋 Taiwan Price Database\n\n" + "\n".join(lines)

    if len(message) > 4500:
        message = message[:4400] + "\n\n...list too long, please check Google Sheet."

    return message


def save_price_items(items, invalid_lines, title):
    """
    Saves each item with the add-or-update action and reports
    exactly which rows Google Sheets confirmed.
    """
    saved_lines = []
    failed_lines = []

    for item in items:
        ok, updated_existing = upsert_taiwan_price_in_sheet(
            item["item"],
            item["taiwan_price"]
        )

        if not ok:
            failed_lines.append(f"❌ {item['item']} (not saved / 未儲存)")
            continue

        status = "updated / 已更新" if updated_existing else "added / 已新增"

        saved_lines.append(
            f"📦 {item['item']} → NT${format_money(item['taiwan_price'])} ({status})"
        )

    if saved_lines:
        reply = title + "\n\n" + "\n".join(saved_lines)
    else:
        reply = "❌ Nothing saved / 沒有儲存任何價格"

    if failed_lines:
        reply += (
            "\n\nGoogle Sheets did not confirm / 未確認儲存:\n"
            + "\n".join(failed_lines)
            + "\n\nPlease send these again. / 請重傳這些項目。"
        )

    if invalid_lines:
        reply += (
            "\n\n⚠️ Could not read / 無法辨識:\n"
            + "\n".join(invalid_lines)
        )

    return reply


def handle_addprice(text):
    items, invalid_lines = parse_items_with_prices(text, "addprice")

    if not items:
        return (
            "Example / 範例:\n"
            "ADDPRICE Sony XM6 10990\n\n"
            "Bulk add / 批量新增:\n"
            "ADDPRICE\n"
            "AirPods Pro, 7490\n"
            "Sony XM6, 10990\n\n"
            "Price must be a positive number.\n"
            "價格必須是正數。"
        )

    return save_price_items(
        items,
        invalid_lines,
        "✅ Taiwan price saved / 台灣價格已儲存"
    )


def handle_updateprice(text):
    items, invalid_lines = parse_items_with_prices(text, "updateprice")

    if not items:
        return (
            "Example / 範例:\n"
            "UPDATEPRICE Sony XM6 9990\n\n"
            "Bulk update / 批量更新:\n"
            "UPDATEPRICE\n"
            "AirPods Pro, 6990\n"
            "Sony XM6, 9990\n\n"
            "Price must be a positive number.\n"
            "價格必須是正數。"
        )

    return save_price_items(
        items,
        invalid_lines,
        "✅ Taiwan price updated / 台灣價格已更新"
    )


def handle_deleteprice(text):
    items = parse_delete_items(text)

    if not items:
        return (
            "Example / 範例:\n"
            "DELETEPRICE Sony XM6\n\n"
            "Bulk delete / 批量刪除:\n"
            "DELETEPRICE\n"
            "AirPods Pro\n"
            "Sony XM6"
        )

    deleted_lines = []

    for item_name in items:
        deleted_count = delete_taiwan_price_from_sheet(item_name)

        if deleted_count is None:
            deleted_lines.append(
                f"❌ {item_name}: not confirmed, check with LISTPRICE / 未確認，請用 LISTPRICE 查看"
            )
        elif deleted_count > 0:
            deleted_lines.append(
                f"🗑️ {item_name} deleted / 已刪除 ({deleted_count})"
            )
        else:
            deleted_lines.append(
                f"⚠️ {item_name} not found / 找不到"
            )

    return "Delete result / 刪除結果:\n\n" + "\n".join(deleted_lines)


def handle_twprice(user_key, text):
    argument = remove_command(text, "twprice")
    taiwan_price = parse_positive_amount(argument)

    pending_item = LAST_PENDING_ITEM.get(user_key)

    if taiwan_price is None:
        return (
            "Please use / 請使用:\n"
            "TWPRICE 1490\n\n"
            "Price must be a positive number.\n"
            "價格必須是正數。"
        )

    if not pending_item:
        return (
            "No pending item found. Please search an item first.\n"
            "沒有待保存的商品，請先查詢一個商品價格。"
        )

    ok, updated_existing = upsert_taiwan_price_in_sheet(
        pending_item,
        taiwan_price
    )

    if not ok:
        return (
            "❌ Taiwan price not saved / 台灣價格未儲存\n\n"
            "Google Sheets did not confirm the save.\n"
            "Google Sheets 沒有確認，請稍後再試。"
        )

    # Saved: the pending item is done, so a later TWPRICE cannot overwrite it.
    LAST_PENDING_ITEM.pop(user_key, None)

    return (
        f"✅ Taiwan price saved / 台灣價格已保存\n\n"
        f"📦 Item: {pending_item}\n"
        f"🇹🇼 Taiwan Price: NT${format_money(taiwan_price)}\n\n"
        f"Now send the item again to evaluate it.\n"
        f"現在可以重新輸入商品價格進行判斷。"
    )


def buy_button(item_name, price, currency):
    """
    "🛒 買了，記一筆" button. Its data is "BUY <CUR> <amount> <item>",
    shortened to fit the 64-byte button limit, so it keeps working
    even if the server restarts before it is tapped.
    """
    price = float(price)
    amount = str(int(price)) if price.is_integer() else str(price)
    prefix = f"BUY {str(currency).upper()} {amount} "
    name = normalize_spaces(item_name)

    while name and len((prefix + name).encode("utf-8")) > 64:
        name = name[:-1].rstrip()

    if not name:
        return []

    return [(BUY_BUTTON_LABEL, prefix + name)]


def handle_price_compare(user_key, text):
    item_name, price, currency = parse_message(text)

    if currency is None:
        return format_currency_required_message()

    if item_name is None:
        return None

    taiwan_price, matched_item = find_taiwan_price_from_sheet(item_name)

    if taiwan_price is None or taiwan_price <= 0:
        LAST_PENDING_ITEM[user_key] = item_name

        converted_twd = convert_to_twd(
            price,
            currency
        )

        if converted_twd is None:
            return (
                f"❌ 匯率查詢失敗：{item_name} {currency} {format_money(price)}\n"
                f"請稍後再試，或輸入 RATE {currency}"
            )

        costs = purchase_costs(price, currency, converted_twd)

        return Reply(
            format_missing_price_message(
                item_name,
                price,
                currency,
                converted_twd,
                costs
            ),
            buy_button(item_name, price, currency)
        )

    result = evaluate_purchase(
        item_name,
        price,
        currency,
        taiwan_price
    )

    if "error" in result:
        return format_result(result)

    result["matched_item"] = matched_item

    log_price_check_to_sheet(
        result,
        text
    )

    return Reply(
        format_result(result),
        buy_button(item_name, price, currency)
    )
