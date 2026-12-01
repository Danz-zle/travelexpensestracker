"""
Price check: is this overseas price worth it compared with Taiwan?

The real cost of an overseas purchase is not just the converted price:
- Taiwan credit cards add about 1.5% on foreign-currency purchases
  (about 1% card network fee + 0.5% bank service fee).
- Some countries refund sales tax to tourists, but only at tax-free
  shops, above a minimum spend, and through a departure process.

The verdict uses the card price, because the refund is not certain.
The refund is shown separately as "after refund".
"""

from exchange import convert_currency

CARD_FEE_RATE = 0.015

# Estimated tourist tax refund by currency (checked December 2026).
# rate:  share of the tax-included price that comes back.
# min:   minimum tax-included spend at one shop on one day.
TAX_REFUND = {
    "JPY": {
        "country": "日本",
        # 10% consumption tax inside a tax-included price = 10/110.
        # Since 1 Nov 2026 you pay full price and get the tax back
        # at customs when leaving Japan.
        "rate": 10 / 110,
        "rate_text": "最多約 9%",
        "min": 5500,
        "how": "退稅店購買，出境時在海關辦理"
    },
    "KRW": {
        "country": "韓國",
        # 10% VAT; tourists get about 5-8% back after operator fees.
        "rate": 0.06,
        "rate_text": "約 6%",
        "min": 15000,
        "how": "退稅店購買，部分店家可直接扣稅"
    },
    "THB": {
        "country": "泰國",
        # 7% VAT; about 4-6% back after fees.
        "rate": 0.05,
        "rate_text": "約 5%",
        "min": 2000,
        "how": "退稅店購買，出境時辦理，全程需滿 ฿5,000"
    },
}

# Verdict thresholds: difference from the Taiwan price.
BUY_AT_OR_BELOW = -15
NORMAL_AT_OR_BELOW = 10


def decide(cost_twd, taiwan_price):
    """Returns (decision, difference_percent)."""
    diff_percent = (cost_twd - taiwan_price) / taiwan_price * 100

    if diff_percent <= BUY_AT_OR_BELOW:
        decision = "BUY"
    elif diff_percent <= NORMAL_AT_OR_BELOW:
        decision = "NORMAL"
    else:
        decision = "DON'T BUY"

    return decision, round(diff_percent, 1)


def purchase_costs(original_price, currency, converted_twd):
    """
    Card cost and estimated tax refund for one purchase.
    Prices in TWD carry no card fee and no refund.
    """
    currency = str(currency).upper()
    foreign = currency != "TWD"

    card_twd = converted_twd * (1 + CARD_FEE_RATE) if foreign else converted_twd

    costs = {
        "converted_twd": round(converted_twd),
        "card_fee": foreign,
        "card_twd": round(card_twd),
        "refund": None
    }

    rule = TAX_REFUND.get(currency)

    if rule:
        eligible = original_price >= rule["min"]
        refund_twd = converted_twd * rule["rate"] if eligible else 0

        costs["refund"] = {
            "country": rule["country"],
            "rate_text": rule["rate_text"],
            "how": rule["how"],
            "min": rule["min"],
            "eligible": eligible,
            "refund_twd": round(refund_twd),
            "after_refund_twd": round(card_twd - refund_twd)
        }

    return costs


def evaluate_purchase(item_name, original_price, currency, taiwan_price):

    if not taiwan_price or taiwan_price <= 0:
        return {
            "error": "台灣參考價必須大於 0"
        }

    converted = convert_currency(
        original_price,
        currency,
        "TWD"
    )

    if converted is None:
        return {
            "error": "匯率查詢失敗，請稍後再試"
        }

    costs = purchase_costs(original_price, currency, converted)

    # The verdict uses the card price: the refund is not guaranteed.
    decision, diff_percent = decide(costs["card_twd"], taiwan_price)

    result = {
        "item": item_name,
        "original_price": original_price,
        "currency": currency,
        "converted_twd": costs["converted_twd"],
        "card_fee": costs["card_fee"],
        "card_twd": costs["card_twd"],
        "taiwan_price": taiwan_price,
        "difference_percent": diff_percent,
        "decision": decision,
        "refund": costs["refund"]
    }

    refund = costs["refund"]

    if refund and refund["eligible"]:
        after_decision, after_percent = decide(refund["after_refund_twd"], taiwan_price)
        refund["decision"] = after_decision
        refund["difference_percent"] = after_percent

    return result
