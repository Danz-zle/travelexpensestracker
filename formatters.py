from config import SUPPORTED_CURRENCIES


def format_money(value):
    if isinstance(value, float) and not value.is_integer():
        return round(value, 2)

    return int(value)


def is_default_trip(trip_name):
    return str(trip_name).strip().lower() == "default"


def bucket_label(trip_name):
    if is_default_trip(trip_name):
        return "🏠 Mode: Default / Daily\n日常模式"

    return f"🧳 Trip: {trip_name}"


def format_budget_block(budget, total):
    if budget is None:
        return (
            f"Spent / 已花費: NT${format_money(total)}\n\n"
            "⚠️ No budget set / 尚未設定預算\n\n"
            "Recommended / 建議:\n"
            "BUDGET 30000"
        )

    remaining = budget - total

    if remaining < 0:
        return (
            f"Budget / 預算: NT${format_money(budget)}\n"
            f"Spent / 已花費: NT${format_money(total)}\n\n"
            "🚨 OVER BUDGET / 已超出預算\n\n"
            f"Exceeded by / 超出: NT${format_money(abs(remaining))}"
        )

    return (
        f"Budget / 預算: NT${format_money(budget)}\n"
        f"Spent / 已花費: NT${format_money(total)}\n\n"
        f"✅ Remaining / 剩餘: NT${format_money(remaining)}"
    )


def money_text(value):
    """1234.5 -> 1,234.5 ; 1200 -> 1,200"""
    value = format_money(value)

    if isinstance(value, float):
        return f"{value:,.2f}"

    return f"{value:,}"


VERDICT_TITLE = {
    "BUY": "✅ 划算，可以買",
    "NORMAL": "🟡 價差不大，喜歡再買",
    "DON'T BUY": "❌ 不划算，台灣買比較好"
}

VERDICT_SHORT = {
    "BUY": "✅ 划算",
    "NORMAL": "🟡 差不多",
    "DON'T BUY": "❌ 不划算"
}


def difference_text(cost_twd, taiwan_price, percent):
    difference = cost_twd - taiwan_price

    if difference < 0:
        return f"比台灣便宜 NT${money_text(abs(difference))}（{percent}%）"

    if difference == 0:
        return "和台灣一樣價"

    return f"比台灣貴 NT${money_text(difference)}（+{percent}%）"


def price_lines(currency, original_price, converted_twd, card_fee, card_twd):
    """Local price, and the card price when a card fee applies."""
    if str(currency).upper() == "TWD":
        return [f"💴 價格：NT${money_text(original_price)}"]

    lines = [
        f"💴 當地價：{currency} {money_text(original_price)} ≈ NT${money_text(round(converted_twd))}"
    ]

    if card_fee:
        lines.append(f"💳 刷卡實付：NT${money_text(card_twd)}（含 1.5% 海外手續費）")

    return lines


def refund_lines(refund, currency, taiwan_price=None):
    if not refund:
        return []

    if not refund["eligible"]:
        return [
            f"🧾 {refund['country']}退稅：同店同日滿 {currency} {money_text(refund['min'])} 才能退稅"
        ]

    lines = [
        f"🧾 {refund['country']}退稅（{refund['rate_text']}）：退稅後約 NT${money_text(refund['after_refund_twd'])}"
    ]

    if taiwan_price and refund.get("decision"):
        lines.append(
            f"　→ {VERDICT_SHORT[refund['decision']]}，"
            + difference_text(refund["after_refund_twd"], taiwan_price, refund["difference_percent"])
        )

    lines.append(f"　{refund['how']}")

    return lines


def format_result(result):
    if "error" in result:
        return f"❌ {result['error']}"

    lines = [VERDICT_TITLE[result["decision"]], "", f"📦 {result['item']}"]

    # The price database matches names loosely, so show which saved
    # item was used when it is not exactly what the user typed.
    matched_item = str(result.get("matched_item") or "").strip()

    if matched_item and matched_item.lower() != str(result["item"]).strip().lower():
        lines.append(f"🔎 比對項目：{matched_item}")

    lines += price_lines(
        result["currency"], result["original_price"], result["converted_twd"],
        result.get("card_fee"), result.get("card_twd", result["converted_twd"])
    )

    taiwan_price = result["taiwan_price"]

    lines.append(f"🇹🇼 台灣價：NT${money_text(taiwan_price)}")
    lines.append("📊 " + difference_text(
        result.get("card_twd", result["converted_twd"]), taiwan_price, result["difference_percent"]
    ))

    extra = refund_lines(result.get("refund"), result["currency"], taiwan_price)

    if extra:
        lines += [""] + extra

    return "\n".join(lines)


def format_currency_required_message():
    return (
        "❌ 未偵測到幣別 / Currency not detected\n\n"
        "比價時請加上幣別，例如：\n"
        "比價 AirPods Pro USD 199\n"
        "比價 GU 外套 JPY 23999\n"
        "比價 小米行動電源 CNY 129\n\n"
        "支援 / Supported:\n"
        "TWD, JPY, USD, EUR, KRW, HKD, SGD, MYR, THB, VND, PHP, KHR, CNY\n\n"
        "¥ 會被視為日幣。中國請用 CNY / RMB / 人民幣。"
    )


def format_missing_price_message(item_name, price, currency, converted_twd, costs=None):
    costs = costs or {}

    lines = [f"🔍 {item_name}"]
    lines += price_lines(
        currency, price, converted_twd,
        costs.get("card_fee"), costs.get("card_twd", converted_twd)
    )

    extra = refund_lines(costs.get("refund"), currency)

    if extra:
        lines += extra

    lines += [
        "",
        "❓ 還沒有台灣價，無法判斷划不划算。",
        "點「🔎 查台灣價」看 momo、蝦皮商城、PChome 等網購價，",
        "再回覆台灣價，例如：台灣 1490"
    ]

    return "\n".join(lines)


def supported_currency_text():
    return " ".join(SUPPORTED_CURRENCIES.keys())
