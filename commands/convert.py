"""
Currency converter (3 Dec 2026, owner: "sure, plz proceed").

- 「SGD 500 HKD」「500 新幣 換 港幣」「100 USD to JPY」: any currency to
  any currency, with the NT$ value for reference.
- 「JPY 3000」「3000 日幣」, or just 「3000」 on a trip abroad: the NT$
  value, plus the card price (1.5% overseas fee). 「NT$3000」 on a trip
  abroad: how much local money that is.
- 「換算」「匯率」「比價」 alone (the 💱 換算・比價 menu button) and
  「換算 JPY」「RATE KRW」: a small table of common amounts in the trip
  currency (or the one asked for), then how to convert and compare.

Nothing is saved. Rates come from exchange.get_rates (daily mid-market
rates, cached for an hour).
"""

import re

from config import SUPPORTED_CURRENCIES
from evaluator import CARD_FEE_RATE
from exchange import get_rates
from replies import Reply
from sheets_api import get_active_trip, list_expenses

# Chinese names people type that are not in config.SUPPORTED_CURRENCIES
# (that list also drives expense recording, so it is left alone).
EXTRA_NAMES = {
    "臺幣": "TWD", "新臺幣": "TWD",
    "日元": "JPY", "日圓": "JPY", "日円": "JPY",
    "美元": "USD", "美金": "USD",
    "歐元": "EUR", "欧元": "EUR",
    "韓幣": "KRW", "韩币": "KRW", "韓圜": "KRW", "韩元": "KRW",
    "港元": "HKD", "港币": "HKD",
    "新加坡幣": "SGD", "新加坡币": "SGD", "新元": "SGD", "星幣": "SGD", "新币": "SGD",
    "令吉": "MYR", "马币": "MYR",
    "泰幣": "THB", "泰铢": "THB", "泰币": "THB",
    "越南盾": "VND",
    "菲律賓披索": "PHP", "菲幣": "PHP",
    "人民币": "CNY",
    "英鎊": "GBP", "英镑": "GBP",
    "澳幣": "AUD", "澳元": "AUD", "澳币": "AUD",
    "加幣": "CAD", "加拿大幣": "CAD", "加元": "CAD", "加币": "CAD",
    "紐幣": "NZD", "紐西蘭幣": "NZD", "纽币": "NZD",
    "瑞士法郎": "CHF", "瑞郎": "CHF",
    "印尼盾": "IDR", "印尼幣": "IDR",
    "印度盧比": "INR", "盧比": "INR",
    "澳門幣": "MOP", "葡幣": "MOP", "澳门币": "MOP",
    "迪拉姆": "AED",
    "土耳其里拉": "TRY",
}

# ISO codes accepted when typed in capitals (「GBP 100 AUD」). In small
# letters only the common ones count, so 「pen 500 JPY」 or 「cup 300」 are
# never taken for the Peruvian sol or the Cuban peso.
ISO_CODES = set("""
AED AFN ALL AMD ANG AOA ARS AUD AWG AZN BAM BBD BDT BGN BHD BIF BMD BND BOB
BRL BSD BTN BWP BYN BZD CAD CDF CHF CLP CNY COP CRC CUP CVE CZK DJF DKK DOP
DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GNF GTQ GYD HKD HNL HTG HUF
IDR ILS INR IQD IRR ISK JMD JOD JPY KES KGS KHR KMF KRW KWD KYD KZT LAK LBP
LKR LRD LSL LYD MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD
NGN NIO NOK NPR NZD OMR PAB PEN PGK PHP PKR PLN PYG QAR RON RSD RUB RWF SAR
SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SYP SZL THB TJS TMT TND TOP TRY
TTD TVD TWD TZS UAH UGX USD UYU UZS VES VND VUV WST XAF XCD XOF XPF YER ZAR
ZMW ZWL
""".split())

COMMON_CODES = set(SUPPORTED_CURRENCIES) | {
    "GBP", "AUD", "CAD", "NZD", "CHF", "IDR", "INR", "MOP", "AED", "TRY",
}

# Latin and symbol names: "yen", "won", "nt$", "¥" ... (no bare "$":
# it means USD when recording, but here it is too vague).
NAMES = {}

for _code, _words in SUPPORTED_CURRENCIES.items():
    for _word in _words:
        if _word != "$":
            NAMES[_word.lower()] = _code

for _word, _code in EXTRA_NAMES.items():
    NAMES[_word.lower()] = _code

# Longest first, so 「新加坡幣」 wins over 「新幣」 and 「新台幣」 over 「台幣」.
NON_LATIN_NAMES = sorted((w for w in NAMES if not re.match(r"[a-z]", w)), key=len, reverse=True)

# Words between the amount and the currencies that mean "into".
CONNECTORS = [
    "可以換多少", "可以換", "能換多少", "能換", "可換", "兌換成", "換成多少", "換成",
    "兑换成", "换成", "兌換", "兑换", "等於多少", "等於", "等于", "是多少", "多少",
    "大概", "約", "约", "換", "换", "兌", "兑", "轉", "转", "→", "->", "=", "＝",
    "?", "？",
]
LATIN_CONNECTORS = re.compile(r"(?i)\b(to|in|into)\b")

PREFIX = re.compile(r"^\s*(換算表?|换算表?|匯率|汇率|rate|比價|比价)\s*", re.IGNORECASE)
NUMBER = re.compile(r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)\s*(萬|万|千|[kK](?![A-Za-z]))?")

FEE_NOTE = f"含 {CARD_FEE_RATE * 100:g}% 海外手續費"
RATE_NOTE = "匯率為每日中間價，換匯店實際會少一點"

# Buttons under the table: every currency the bot knows by name, plus two
# common others (LINE allows 13 quick-reply buttons; 12 are used).
TABLE_BUTTON_CODES = ["JPY", "KRW", "USD", "HKD", "SGD", "MYR", "THB", "VND", "PHP", "CNY", "EUR", "GBP", "AUD"]


# -------------------------
# Reading the message
# -------------------------

def currency_token(word):
    """「SGD」「sgd」「新幣」「S$」 -> "SGD"; anything else -> None."""
    word = (word or "").strip()

    if not word:
        return None

    code = NAMES.get(word.lower())

    if code:
        return code

    if re.fullmatch(r"[A-Z]{3}", word) and word in ISO_CODES:
        return word

    if re.fullmatch(r"[a-z]{3}", word) and word.upper() in COMMON_CODES:
        return word.upper()

    return None


def split_currencies(text):
    """「SGD」「新幣 港幣」「新幣港幣」「S$ HKD」 -> codes, or None when
    anything else is left (then it is not a conversion)."""
    codes = []

    for chunk in re.findall(r"[A-Za-z]+\$?|[^\sA-Za-z]+", text):
        if re.match(r"[A-Za-z]", chunk):
            code = currency_token(chunk)

            if not code:
                return None

            codes.append(code)
            continue

        rest = chunk

        while rest:
            for name in NON_LATIN_NAMES:
                if rest.startswith(name):
                    codes.append(NAMES[name])
                    rest = rest[len(name):]
                    break
            else:
                return None

    return codes


def amount_value(number, unit):
    value = float(number.replace(",", ""))

    if unit in ("萬", "万"):
        value *= 10000
    elif unit == "千":
        value *= 1000
    elif unit in ("k", "K"):
        value *= 1000

    return value


def parse_conversion(text):
    """
    {"amount", "source", "target"} when the message is ONLY an amount and
    zero, one or two currencies (「3000」「JPY 3000」「SGD 500 HKD」
    「500 新幣 換 港幣」「換算 100 USD to JPY」); otherwise None.
    source / target may be None.
    """
    text = (text or "").strip()

    if not text or "\n" in text or len(text) > 60:
        return None

    text = PREFIX.sub("", text, count=1)
    numbers = list(NUMBER.finditer(text))

    if len(numbers) != 1:
        return None

    found = numbers[0]
    amount = amount_value(found.group(1), found.group(2))

    if amount <= 0:
        return None

    before, after = text[:found.start()], text[found.end():]

    def clean(part):
        part = LATIN_CONNECTORS.sub(" ", part)

        for word in CONNECTORS:
            part = part.replace(word, " ")

        return part

    codes_before = split_currencies(clean(before))
    codes_after = split_currencies(clean(after))

    if codes_before is None or codes_after is None:
        return None

    source = target = None

    if len(codes_before) + len(codes_after) > 2:
        return None

    if len(codes_before) == 1 and len(codes_after) == 1:
        source, target = codes_before[0], codes_after[0]
    elif len(codes_after) == 2:
        source, target = codes_after
    elif len(codes_before) == 2:
        target, source = codes_before
    elif codes_before or codes_after:
        source = (codes_before or codes_after)[0]

    if source and source == target:
        target = None

    return {"amount": amount, "source": source, "target": target}


def table_request(text):
    """「換算」「匯率」「比價」「RATE」 alone -> ""; 「換算 JPY」「匯率 日幣」
    「RATE KRW」 -> "JPY" ...; anything else -> None."""
    text = (text or "").strip()
    match = PREFIX.match(text)

    if not match:
        return None

    rest = text[match.end():].strip()

    if not rest:
        return ""

    codes = split_currencies(rest)

    if codes and len(codes) == 1:
        return codes[0]

    return None


# -------------------------
# Numbers
# -------------------------

def nice(value):
    value = float(value)

    if abs(value) >= 100:
        return f"{value:,.0f}"

    if abs(value) >= 1:
        return f"{value:,.2f}".rstrip("0").rstrip(".")

    return f"{value:.4g}"


def money_text(code, value):
    if code == "TWD":
        return f"NT${nice(value)}"

    return f"{code} {nice(value)}"


def rate_line(source, target, rate):
    """「匯率：SGD 1 ≈ HKD 5.78」「匯率：KRW 100 ≈ NT$2.32」 (unit so it reads ≥ 1)."""
    unit = 1

    while rate * unit < 1 and unit < 10 ** 8:
        unit *= 10

    return f"匯率：{money_text(source, unit)} ≈ {money_text(target, rate * unit)}"


def trip_currency_code(user_key):
    """The trip's currency (same rule as recording), or None in 日常 or
    on a trip in Taiwan."""
    from commands.quick import trip_currency  # avoid a circular import

    trip_name = get_active_trip(user_key)
    code = trip_currency(list_expenses(user_key, trip_name), trip_name)

    return code if code and code != "TWD" else None


# -------------------------
# Replies
# -------------------------

RATE_FAILED = "❌ 匯率查詢失敗，請稍後再試。"


def unknown_or_failed(code):
    return f"❌ 查不到 {code} 的匯率（幣別代碼不對，或匯率服務暫時連不上）。"


def convert_reply(amount, source, target):
    rates = get_rates(source)

    if not rates:
        return unknown_or_failed(source)

    rate = rates.get(target)

    if rate is None:
        return unknown_or_failed(target)

    result = amount * rate
    lines = [f"💱 {money_text(source, amount)} ≈ {money_text(target, result)}"]

    if target == "TWD":
        lines.append(f"💳 刷卡約 NT${nice(result * (1 + CARD_FEE_RATE))}（{FEE_NOTE}）")
    elif source != "TWD" and rates.get("TWD"):
        lines.append(f"（約 NT${nice(amount * rates['TWD'])}）")

    lines.append("")
    lines.append(rate_line(source, target, rate))
    lines.append(RATE_NOTE)

    return "\n".join(lines)


def no_item_reply(amount):
    """The old reply for 「3000」 in 日常 (nothing to convert)."""
    shown = nice(amount)

    return (
        f"請加上項目名稱，例如：拉麵 {shown}\n"
        f"💱 要換算請加幣別：JPY {shown}，或 SGD {shown} HKD"
    )


def handle_conversion(user_key, conversion):
    amount = conversion["amount"]
    source = conversion["source"]
    target = conversion["target"]

    if source and target:
        return convert_reply(amount, source, target)

    if source and source != "TWD":
        reply = convert_reply(amount, source, "TWD")
        shown = nice(amount)
        return reply + f"\n\n要記帳請加項目：拉麵 {source} {shown}\n要比價：比價 商品 {source} {shown}"

    # 「3000」 or 「NT$3000」: needs the trip currency.
    local = trip_currency_code(user_key)

    if not local:
        if source == "TWD":
            return (
                f"💱 要把 NT${nice(amount)} 換成哪個幣別？例如：NT${nice(amount)} JPY\n"
                "（記帳請加項目：拉麵 120）"
            )

        return no_item_reply(amount)

    if source == "TWD":
        return convert_reply(amount, "TWD", local)

    reply = convert_reply(amount, local, "TWD")
    shown = nice(amount)
    return reply + f"\n\n要記帳請加項目：拉麵 {shown}\n要比價：比價 商品 {shown}"


def table_amounts(twd_rate):
    """Round amounts worth roughly NT$20 to NT$20,000, at most 7."""
    steps = []
    unit = 1

    while unit <= 10 ** 9:
        for factor in (1, 5):
            value = unit * factor
            twd = value * twd_rate

            if 15 <= twd <= 25000:
                steps.append(value)

        unit *= 10

    return steps[:7]


def table_buttons(code):
    return [(f"💱 {c}", f"換算 {c}") for c in TABLE_BUTTON_CODES if c != code][:12]


USAGE = (
    "💱 換算：SGD 500 HKD・500 新幣 換 港幣・JPY 3000\n"
    "　其他幣別：換算 GBP（任何三碼幣別都可以）\n"
    "🔍 比價：比價 AirPods Pro JPY 39800（旅程中可省略幣別）\n"
    "　知道台灣價：比價 AirPods Pro 39800 台灣 7490"
)


def handle_rate_table(user_key, code=""):
    code = code or trip_currency_code(user_key)

    if not code:
        return Reply(
            "💱 選一個幣別看換算表（旅程中會自動用當地幣別）：\n\n" + USAGE,
            table_buttons(None),
        )

    if code == "TWD":
        return Reply("💱 台幣不用換算，選一個外幣：\n\n" + USAGE, table_buttons(None))

    rates = get_rates(code)

    if not rates or not rates.get("TWD"):
        return unknown_or_failed(code)

    twd = rates["TWD"]
    rows = [
        f"{code} {value:,} ≈ NT${nice(value * twd)}｜刷卡 {nice(value * twd * (1 + CARD_FEE_RATE))}"
        for value in table_amounts(twd)
    ]

    reverse = [f"NT${n:,} ≈ {code} {nice(n / twd)}" for n in (100, 1000)]

    text = (
        f"💱 {code} 換算表（刷卡{FEE_NOTE}）\n"
        + "\n".join(rows)
        + "\n\n" + "\n".join(reverse)
        + f"\n{RATE_NOTE}\n\n" + USAGE
    )

    return Reply(text, table_buttons(code))
