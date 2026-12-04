"""
Photo and voice messages (Phase 3, 2 Dec 2026).

- Photo (receipt or price tag): Gemini reads it, the bot shows what it
  read with buttons ✅ 記帳 / 🔍 比價 / 取消. Nothing is saved until a
  button is tapped; the buttons send the same text a user would type
  (「拉麵 JPY 1200」, 「比價 拉麵 JPY 1200」), so all the usual checks,
  categories and undo apply, and the buttons still work after a restart.
- Voice: Gemini turns it into one line the bot already understands and
  the bot handles it as if it had been typed (an expense is recorded at
  once with its ↩️ 取消這筆 button, like a typed one). The reply starts
  with what was heard.
"""

import re
import time

from ai_reader import (
    AINotConfigured,
    AIUnavailable,
    MAX_VOICE_SECONDS,
    NOT_TRANSLATED,
    read_photo,
    read_voice,
    translate_names,
)
from config import SUPPORTED_CURRENCIES
from currency_names import find_extra_currency, is_known_currency
from commands.quick import ask_end_trip, trip_currency
from formatters import is_default_trip
from replies import Reply, as_reply
from currency_utils import taiwan_price_only
from state import PENDING_PHOTO, PENDING_PRODUCTS, PENDING_RECEIPT_DETAILS
from sheets_api import get_active_trip, list_expenses, list_taiwan_prices_from_sheet

# Voice hints: the user's own item names and the saved Taiwan-price items,
# read from Google Sheets at most every 30 minutes (in memory).
HINT_CACHE_SECONDS = 30 * 60
HINT_CACHE = {}

PHOTO_CANCEL = "PHOTO NO"

REPORT_WORDS = {"今天", "昨天", "本週", "本月", "上個月", "本趟"}

# Words that would make a typed line mean something else.
LEADING_COMMAND = re.compile(r"^(比價|比价|compare|check|cmp|spent|/)\s*", re.IGNORECASE)

MAX_BUTTON_BYTES = 64

NOT_ENABLED_REPLY = (
    "📷🎤 照片和語音功能還沒開啟。\n"
    "先用打字：拉麵 1200"
)

FAILED_REPLY = {
    "quota": "⚠️ 今天的免費 AI 額度用完了（明天下午自動恢復）。\n先用打字：拉麵 1200",
    "timeout": "⚠️ AI 讀取太久，這次沒有記錄。請再傳一次，或用打字：拉麵 1200",
    "too_big": "⚠️ 檔案太大，請傳小一點的照片或短一點的語音。",
    "download": "⚠️ 下載檔案失敗，這次沒有記錄。請再傳一次。",
    "error": "⚠️ AI 讀取失敗，這次沒有記錄。請再傳一次，或用打字：拉麵 1200",
}

VOICE_TOO_LONG_REPLY = f"🎤 語音太長了（上限 {MAX_VOICE_SECONDS} 秒）。一次說一筆就好，例如「拉麵 一千二」。"

VOICE_HELP = (
    "可以這樣說：\n"
    "・「拉麵 一千二」→ 記帳\n"
    "・「比價 耳機 三萬日幣」→ 比價\n"
    "・「今天花多少」→ 統計"
)


def is_photo_cancel(text):
    return text.strip().upper() == PHOTO_CANCEL


def handle_photo_cancel(user_key=None):
    if user_key:
        PENDING_RECEIPT_DETAILS.pop(user_key, None)
        PENDING_PRODUCTS.pop(user_key, None)
        PENDING_PHOTO.pop(user_key, None)

    return "👌 好的，沒有記錄。"


def failed_reply(error):
    if isinstance(error, AINotConfigured):
        return NOT_ENABLED_REPLY

    return FAILED_REPLY.get(str(error), FAILED_REPLY["error"])


# -------------------------
# Cleaning what Gemini read
# -------------------------

def clean_amount(value):
    try:
        amount = float(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None

    return amount if 0 < amount < 100_000_000 else None


CN_DIGITS = {
    "零": 0, "〇": 0, "一": 1, "壹": 1, "二": 2, "兩": 2, "两": 2, "貳": 2,
    "三": 3, "參": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
}
CN_UNITS = {"十": 10, "拾": 10, "百": 100, "佰": 100, "千": 1000, "仟": 1000}
CN_TENTHOUSAND = {"萬", "万"}
SPOKEN_EXTRA = re.compile(r"(塊錢|塊|块钱|块|元|圓|円|日幣|日圓|台幣|港幣|韓元|韓幣|美金|泰銖|人民幣|歐元|左右|大概|約)")


def spoken_amount(text):
    """
    The amount as spoken, by fixed rules (not left to the AI):
    一百五 = 150, 一千二 = 1200, 一萬八 = 18000, 一百零五 = 105,
    三千五百 = 3500, 二十五 = 25, 1500 = 1500, 1萬5 = 15000.
    None when it cannot be read with certainty (e.g. 一點五, 半).
    """
    cleaned = SPOKEN_EXTRA.sub("", str(text or "")).replace(",", "").replace(" ", "")

    if not cleaned or not re.fullmatch(r"[\d.零〇一壹二兩两貳三參四五六七八九十拾百佰千仟萬万]+", cleaned):
        return None

    if re.fullmatch(r"\d+(\.\d+)?", cleaned):
        return clean_amount(cleaned)

    if "." in cleaned:
        return None

    total = 0          # finished 萬 groups
    section = 0        # below 萬
    number = None      # digit waiting for its unit
    last_unit = None   # unit just before a trailing digit
    zero = False       # 零 seen after the last unit (一百零五)

    for token in re.findall(r"\d+|.", cleaned):
        if token.isdigit():
            number = int(token)
        elif token in CN_DIGITS:
            if CN_DIGITS[token] == 0:
                zero = True
                number = None
            else:
                number = CN_DIGITS[token]
        elif token in CN_TENTHOUSAND:
            section += number or 0
            total += (section or 1) * 10000
            section, number, last_unit, zero = 0, None, 10000, False
        else:
            section += (1 if number is None else number) * CN_UNITS[token]
            number, last_unit, zero = None, CN_UNITS[token], False

    if number is not None:
        # Colloquial short form: the last digit belongs to the next lower
        # place (一百五 = 150, 一萬八 = 18000), unless 零 came before it.
        if last_unit and last_unit >= 100 and not zero and number < 10:
            number *= last_unit // 10
        section += number

    return clean_amount(total + section)


def said_or(result, said_key, number_key):
    """The spoken amount if it can be read, else the AI's number."""
    return spoken_amount(result.get(said_key)) or clean_amount(result.get(number_key))


def amount_text(amount):
    if amount == int(amount):
        return str(int(amount))

    return f"{amount:.2f}".rstrip("0").rstrip(".")


def clean_currency(value):
    code = str(value or "").strip().upper()
    return code if is_known_currency(code) else None


def clean_item(value):
    item = re.sub(r"\s+", " ", str(value or "")).strip()
    item = LEADING_COMMAND.sub("", item).strip(" ,，:：-")
    return item[:30]


def shorten_to_bytes(item, rest, limit=MAX_BUTTON_BYTES):
    """Shorten the item so that "item + rest" fits a button (64 bytes)."""
    while item and len(f"{item}{rest}".encode("utf-8")) > limit:
        item = item[:-1]

    return item.strip()


def expense_line(item, amount, currency):
    """The line a user would type: 「拉麵 JPY 1200」 or 「拉麵 1200」."""
    money = f"{currency} {amount_text(amount)}" if currency else amount_text(amount)
    return f"{item} {money}"


# -------------------------
# Photos
# -------------------------

# What is printed beside the price -> currency. Only these count as a
# clear sign. "$", "元" or nothing are unclear: Hong Kong, Taiwan, US and
# Singapore tags all use "$", Taiwan and China both use "元".
CLEAR_SYMBOLS = [
    ("NT$", "TWD"), ("NTD", "TWD"), ("TWD", "TWD"), ("新台幣", "TWD"), ("台幣", "TWD"),
    ("HK$", "HKD"), ("HKD", "HKD"), ("港幣", "HKD"), ("港元", "HKD"),
    ("US$", "USD"), ("USD", "USD"), ("S$", "SGD"), ("SGD", "SGD"),
    ("RM", "MYR"), ("MYR", "MYR"), ("MOP", "MOP"),
    ("JPY", "JPY"), ("円", "JPY"), ("₩", "KRW"), ("원", "KRW"), ("KRW", "KRW"),
    ("฿", "THB"), ("บาท", "THB"), ("THB", "THB"), ("€", "EUR"), ("EUR", "EUR"),
    ("₫", "VND"), ("VND", "VND"), ("₱", "PHP"), ("PHP", "PHP"),
    ("RMB", "CNY"), ("CNY", "CNY"), ("人民幣", "CNY"),
    ("£", "GBP"), ("GBP", "GBP"), ("CA$", "CAD"), ("C$", "CAD"), ("CAD", "CAD"),
    ("NZ$", "NZD"), ("NZD", "NZD"), ("AU$", "AUD"), ("A$", "AUD"), ("AUD", "AUD"),
    ("CHF", "CHF"), ("₹", "INR"), ("INR", "INR"), ("₺", "TRY"),
]


def symbol_currency(symbol, guess):
    """Currency from a clear symbol, else None. ¥ is JPY unless the AI saw CNY."""
    text = str(symbol or "").strip().upper()

    if not text:
        return None

    for sign, code in CLEAR_SYMBOLS:
        if sign.upper() in text and is_known_currency(code):
            return code

    if "¥" in text or "￥" in text:
        return guess if guess in ("JPY", "CNY") else "JPY"

    return None


PHOTO_CURRENCY_MINUTES = 30
PHOTO_CURRENCY_PREFIX = "PHOTO CUR "
COMMON_PHOTO_CURRENCIES = ["TWD", "JPY", "KRW", "USD", "EUR", "GBP", "HKD", "THB", "SGD", "MYR", "AUD", "CNY"]
MAX_CURRENCY_BUTTONS = 8


def photo_currency(user_key, result):
    """
    (currency, note, options) for a photo. options is empty when the
    currency is settled; otherwise the bot asks (4 Dec 2026, owner: a
    Tesco receipt was going to be saved in the trip's currency):
    1. a clear symbol on the photo (NT$, HK$, ¥, £ …): use it;
    2. otherwise the usual currency here (the trip's, or TWD in 日常)
       when the AI's guess agrees, or on a trip when it has none or says
       TWD (a "$" tag in Hong Kong); a plain "$" / 元 counts the same;
    3. otherwise ask, offering the AI's guess first, then the usual one.
    """
    guess = clean_currency(result.get("currency"))
    clear = symbol_currency(result.get("currency_symbol"), guess)

    if clear:
        return clear, "", []

    try:
        trip_name = get_active_trip(user_key)
        on_trip = not is_default_trip(trip_name)
        code = trip_currency(list_expenses(user_key, trip_name), trip_name) if on_trip else "TWD"
    except Exception as e:
        print("Photo currency: trip not read:", type(e).__name__)
        on_trip, code = False, None

    # A plain "$" or 元 says nothing about the country, and the AI then
    # often guesses TWD: on a trip that means the trip's currency.
    symbol = str(result.get("currency_symbol") or "").strip()
    vague_symbol = symbol in ("$", "元", "圓")
    usual = (
        guess == code
        or (on_trip and guess in (None, "TWD"))
        or (vague_symbol and guess in (None, "TWD"))
    )

    if code and usual:
        if on_trip:
            return code, f"\n（標籤沒寫清楚幣別，用本趟幣別 {code}）", []

        return code, "", []

    options = [c for c in [guess, code] + COMMON_PHOTO_CURRENCIES if c]
    options = list(dict.fromkeys(options))[:MAX_CURRENCY_BUTTONS]

    return None, "", options


def ask_photo_currency(user_key, data, options):
    """Keep what was read and ask which currency it is."""
    PENDING_PHOTO[user_key] = {"time": time.time(), "data": data, "options": options}
    PENDING_RECEIPT_DETAILS.pop(user_key, None)
    PENDING_PRODUCTS.pop(user_key, None)

    amount = data["amount"]

    if data["products"]:
        what = f"🏷️ 讀到 {len(data['products'])} 個價格"
    elif data["kind"] == "receipt":
        count = f"（{len(data['items'])} 項）" if data["items"] else ""
        what = f"🧾 讀到收據：{data['item']}  {money_plain(amount)}{count}"
    else:
        what = f"🏷️ 讀到價格：{data['item']}  {money_plain(amount)}"

    return Reply(
        f"{what}\n\n❓ 看不出是哪種幣別，請選一個（選了才會顯示記帳按鈕）。\n"
        "其他幣別：直接輸入代碼，例如 AUD 或 英鎊",
        [(f"💱 {c}", PHOTO_CURRENCY_PREFIX + c) for c in options] + [("取消", PHOTO_CANCEL)],
    )


def pending_photo(user_key):
    pending = PENDING_PHOTO.get(user_key)

    if pending and time.time() - pending["time"] > PHOTO_CURRENCY_MINUTES * 60:
        PENDING_PHOTO.pop(user_key, None)
        return None

    return pending


def photo_currency_choice(user_key, text):
    """The currency picked for a waiting photo, or None. 「PHOTO CUR GBP」
    (button) always counts; a bare code or name 「GBP」「英鎊」 only while
    a photo is waiting."""
    stripped = (text or "").strip()

    if stripped.upper().startswith(PHOTO_CURRENCY_PREFIX):
        return stripped[len(PHOTO_CURRENCY_PREFIX):].strip().upper() or None

    if user_key not in PENDING_PHOTO:
        return None

    if re.fullmatch(r"[A-Za-z]{3}", stripped) and is_known_currency(stripped):
        return stripped.upper()

    if len(stripped) <= 8 and not re.search(r"\d", stripped):
        from currency_utils import detect_currency  # avoid an import cycle at start-up
        return detect_currency(stripped)

    return None


def is_photo_currency(user_key, text):
    return photo_currency_choice(user_key, text) is not None


def handle_photo_currency(user_key, text):
    code = photo_currency_choice(user_key, text)
    pending = pending_photo(user_key)

    if not pending:
        return (
            "📷 這張照片的選項已過期（超過 30 分鐘，或伺服器休息過）。\n"
            "請再傳一次照片，或直接打字：Tesco GBP 55.30"
        )

    if not is_known_currency(code):
        return "不認得這個幣別，請輸入三碼代碼，例如 GBP、AUD。"

    PENDING_PHOTO.pop(user_key, None)
    return photo_reply(user_key, pending["data"], code, f"\n（幣別：你選的 {code}）")


def drop_repeated_block(items, total):
    """
    Gemini sometimes reads part of a receipt twice (owner's Tesco receipt,
    4 Dec 2026: lines 1-10 = 55.30 = 合計, then lines 11-17 again). Remove
    ONE block of 2+ lines only when every line in it already appears
    earlier AND the remaining lines then add up to the total exactly (to
    the cent). Real repeats (two packs bought, each scanned) are kept,
    because removing them would no longer match the total.
    Returns (items, removed_count).
    """
    def cents(value):
        return int(round(float(value) * 100))

    excess = sum(cents(a) for _, _, a, _ in items) - cents(total)

    if excess <= 0 or len(items) < 3:
        return items, 0

    best = None

    for start in range(1, len(items)):
        seen = {}

        for line in items[:start]:
            seen[line] = seen.get(line, 0) + 1

        used = {}
        block_sum = 0

        for end in range(start, len(items)):
            line = items[end]
            used[line] = used.get(line, 0) + 1

            if used[line] > seen.get(line, 0):
                break

            block_sum += cents(line[2])
            length = end - start + 1

            if length >= 2 and block_sum == excess and (best is None or length >= best[1] - best[0]):
                best = (start, end + 1)

    if not best:
        return items, 0

    start, end = best
    return items[:start] + items[end:], end - start


MAX_RECEIPT_ITEMS = 80
DISCOUNT_NAME = "折扣"
ITEM_DISCOUNT_WORDS = re.compile(r"(割引|値引|值引|クーポン|할인|쿠폰|coupon|off)", re.IGNORECASE)


def receipt_items(result):
    """[(name, qty, amount, discount)] from Gemini's item list, cleaned. A discount
    line (negative amount) is folded into the item above it, so the list
    shows what each item really cost: 「洗面乳 ×4（折 64）　1,188」."""
    items = []

    for line in result.get("items") or []:
        if not isinstance(line, dict):
            continue

        # A cell starting with = + - @ would be read as a formula by Sheets.
        name = re.sub(r"\s+", " ", str(line.get("name") or "")).strip().lstrip("=+-@ ")[:40]

        try:
            amount = float(str(line.get("amount")).replace(",", ""))
        except (TypeError, ValueError):
            continue

        try:
            qty = int(float(line.get("qty") or 1))
        except (TypeError, ValueError):
            qty = 1

        if not amount:
            continue

        # A discount printed under an item in the shop's language
        # (クーポン割引 5%, 値引, 할인) belongs to that item. A discount
        # Gemini already named in Chinese (「折扣」「自動折扣 30%」) is
        # kept as its own line: it may be for the whole receipt.
        item_discount = bool(NOT_TRANSLATED.search(name)) or bool(ITEM_DISCOUNT_WORDS.search(name)) or not name

        if amount < 0 and item_discount and items and items[-1][2] + amount > 0 and not items[-1][3]:
            prev_name, prev_qty, prev_amount, _, prev_off = items[-1]
            items[-1] = (prev_name, prev_qty, prev_amount + amount, False, prev_off - amount)
            continue

        if amount < 0:
            # Its own line, always in Chinese.
            items.append((name if name and not item_discount else DISCOUNT_NAME, 1, amount, True, 0))
        elif name:
            items.append((name, max(qty, 1), amount, False, 0))

    return [(name, qty, amount, off) for name, qty, amount, _, off in items[:MAX_RECEIPT_ITEMS]]


def translate_leftovers(item, items, products, item_what=""):
    """Gemini sometimes leaves names in katakana / hangul, mostly on long
    receipts. Ask once more, text only, for just those names. On any
    problem the names stay as read. A price-tag name still in kana after
    that becomes brand + its 💡 line (see kana_fallback)."""
    names = []

    if NOT_TRANSLATED.search(item or ""):
        names.append(item)

    names += [n for n, _, _, _ in items if NOT_TRANSLATED.search(n)]
    names += [n for n, _, _ in products if NOT_TRANSLATED.search(n)]

    if not names:
        return item, items, products

    unique = list(dict.fromkeys(names))
    new = translate_names(unique)
    mapping = {}

    if new:
        mapping = {
            old: (clean_item(fresh).lstrip("=+-@ ") or old)
            for old, fresh in zip(unique, new)
        }

    def swap(name, limit):
        fresh = mapping.get(name, name)
        return fresh[:limit]

    item = swap(item, 30) if item else item
    items = [(swap(n, 40), q, a, off) for n, q, a, off in items]
    products = [(swap(n, 30), a, w) for n, a, w in products]

    # Price tags only: they have a 💡 line to fall back on. Receipt lines
    # and shop names have none, so they stay as read.
    if item and item_what:
        item = kana_fallback(item, item_what)

    products = [(kana_fallback(n, w), a, w) for n, a, w in products]
    still = sum(1 for n in [item or ""] + [n for n, _, _, _ in items] + [n for n, _, _ in products]
                if NOT_TRANSLATED.search(n))
    print(f"Translate names: {len(unique)} left in kana / hangul, "
          f"{'answered' if new else 'kept'}, {still} still in kana / hangul")

    return item, items, products


def kana_fallback(name, what):
    """A product name still in kana / hangul after the second request
    (Japanese product lines with no Chinese name, e.g. 「新ウナコーワ」)
    becomes the brand (first word, if it has no kana) + the first part
    of the 💡 line: 「興和 止癢液」. Without a 💡 line the name stays."""
    if not NOT_TRANSLATED.search(name or ""):
        return name

    short = re.split(r"[，,、；;。（(]", str(what or ""))[0].strip()

    if not short:
        return name

    first = (name or "").split()[0] if (name or "").split() else ""
    brand = first if first and not NOT_TRANSLATED.search(first) and first != short else ""

    return clean_item(f"{brand} {short}".strip())[:30] or name


MAX_LIST_CHARS = 3000


def numbered_list(lines):
    """Numbered lines, cut to fit one chat message (Telegram: 4,096
    characters); everything is still saved."""
    shown = []
    used = 0

    for n, line in enumerate(lines, start=1):
        entry = f"{n}. {line}"

        if used + len(entry) > MAX_LIST_CHARS:
            shown.append(f"…還有 {len(lines) - n + 1} 項（全部會保存，記帳後用「內容」查看）")
            break

        shown.append(entry)
        used += len(entry) + 1

    return "\n".join(shown)


def money_plain(amount):
    sign = "−" if amount < 0 else ""
    value = abs(amount)
    shown = f"{value:,.0f}" if value == int(value) else f"{value:,.2f}"
    return sign + shown


def details_text(items):
    """One line per item: 「合利他命 EX Plus ×2　11,094」."""
    lines = []

    for name, qty, amount, off in items:
        count = f" ×{qty}" if qty > 1 else ""
        discount = f"（折 {money_plain(off)}）" if off else ""
        lines.append(f"{name}{count}{discount}　{money_plain(amount)}")

    return "\n".join(lines)


MAX_PRODUCTS = 5


def price_products(result):
    """[(name, amount, what)] when the photo shows several priced products."""
    products = []

    for line in result.get("products") or []:
        if not isinstance(line, dict):
            continue

        name = clean_item(line.get("name")).lstrip("=+-@ ")
        amount = clean_amount(line.get("amount"))
        what = re.sub(r"\s+", " ", str(line.get("what") or "")).strip()[:40]

        if name and amount:
            products.append((name, amount, what))

    return products[:MAX_PRODUCTS]


PRODUCTS_MINUTES = 30
OTHER_PRICES = "其他價格"
OTHER_PRICES_LABEL = "🏷️ 其他價格"
PRODUCT_LABEL = re.compile(r"^(🔍 比價|✅ 記帳) (\d+)$")


def product_entries(products, currency):
    """Numbered products with the exact text each button sends."""
    entries = []
    compare_room = MAX_BUTTON_BYTES - len("比價 ".encode("utf-8"))

    for n, (name, amount, what) in enumerate(products, start=1):
        money_part = f" {currency} {amount_text(amount)}" if currency else f" {amount_text(amount)}"
        entries.append({
            "n": n,
            "name": name,
            "amount": amount,
            "what": what,
            "record": expense_line(shorten_to_bytes(name, money_part), amount, currency),
            "compare": f"比價 {expense_line(shorten_to_bytes(name, money_part, compare_room), amount, currency)}",
        })

    return entries


def products_reply(entries, currency, heading):
    lines = []
    buttons = []

    for entry in entries:
        amount = entry["amount"]
        shown = f"{amount:,.0f}" if amount == int(amount) else f"{amount:,.2f}"
        money = f"{currency} {shown}" if currency else shown
        what = entry["what"]
        lines.append(f"{entry['n']}. {entry['name']}  {money}" + (f"\n   💡 {what}" if what else ""))
        buttons.append((f"🔍 比價 {entry['n']}", entry["compare"]))
        buttons.append((f"✅ 記帳 {entry['n']}", entry["record"]))

    buttons.append(("取消", PHOTO_CANCEL))

    text = (
        heading + "\n\n"
        + "\n".join(lines) +
        "\n\n按 🔍 比價 N 看跟台灣比，買了就按 ✅ 記帳 N，可以一個一個記。"
    )

    return Reply(text, buttons)


def several_products_reply(products, currency, currency_note, user_key=None):
    """One reply for several price tags: 🔍 比價 N / ✅ 記帳 N per product.
    The list is kept for 30 minutes (in memory) so that, after one
    product is handled, 「其他價格」 shows the ones not yet recorded
    (LINE quick-reply buttons disappear after any tap)."""
    entries = product_entries(products, currency)

    if user_key:
        PENDING_PRODUCTS[user_key] = {
            "time": time.time(),
            "currency": currency,
            "entries": entries,
            "recorded": set(),
        }

    return products_reply(entries, currency, f"🏷️ 讀到 {len(entries)} 個價格：{currency_note}")


def pending_products(user_key):
    pending = PENDING_PRODUCTS.get(user_key)

    if pending and time.time() - pending["time"] > PRODUCTS_MINUTES * 60:
        PENDING_PRODUCTS.pop(user_key, None)
        return None

    return pending


def products_left(pending):
    return [e for e in pending["entries"] if e["n"] not in pending["recorded"]]


def is_other_prices(text):
    return text.strip() in (OTHER_PRICES, "其他价格", OTHER_PRICES_LABEL)


def handle_other_prices(user_key):
    pending = pending_products(user_key)

    if not pending:
        return (
            "🏷️ 價格清單已過期（超過 30 分鐘，或伺服器休息過）。\n"
            "請再拍一次價格標籤，或直接打字：比價 商品 JPY 1200"
        )

    left = products_left(pending)

    if not left:
        PENDING_PRODUCTS.pop(user_key, None)
        return "✅ 這張照片的商品都記好了。"

    pending["time"] = time.time()

    return products_reply(left, pending["currency"], f"🏷️ 還沒記帳的價格（{len(left)} 個）：")


def track_product_tap(user_key, platform, text, reply):
    """After a 比價 N / 記帳 N tap (or 🛒 買了 / 「台灣 450」 that follows
    one), remember what was recorded and, on LINE, add a
    🏷️ 其他價格 button while products are left. Never raises: the
    expense is already saved at this point."""
    try:
        return _track_product_tap(user_key, platform, text, reply)
    except Exception as e:
        print("Product list error:", type(e).__name__)
        return reply


def _track_product_tap(user_key, platform, text, reply):
    pending = pending_products(user_key)

    if not pending:
        return reply

    text = (text or "").strip()
    related = taiwan_price_only(text) is not None

    for entry in pending["entries"]:
        if text == entry["record"]:
            pending["recorded"].add(entry["n"])
            related = True
        elif text == entry["compare"]:
            related = True

    # 🛒 買了 from a 比價 reply: "BUY <CUR> <amount> <item>".
    parts = text.split(" ", 3)
    currency = (pending["currency"] or "").upper()

    if len(parts) == 4 and parts[0].upper() == "BUY":
        amount = clean_amount(parts[2])
        same = [
            e for e in products_left(pending)
            if e["amount"] == amount and currency == parts[1].upper()
        ]

        if len(same) == 1:
            pending["recorded"].add(same[0]["n"])
            related = True

    # Buttons under the record that was just made (category, ↩️ 取消這筆,
    # 🔍 改成比價): on LINE they make the other buttons vanish, so offer
    # 🏷️ 其他價格 again. ↩️ / 改成比價 of a product puts it back on the list.
    words = text.split()

    if words and words[0].upper() in ("CAT", "UNDO", "CMP"):
        related = True

    if len(words) == 3 and words[0].upper() in ("UNDO", "CMP") and _undone(reply):
        amount = clean_amount(words[2])
        same = [
            e for e in pending["entries"]
            if e["n"] in pending["recorded"] and e["amount"] == amount and currency == words[1].upper()
        ]

        if len(same) == 1:
            pending["recorded"].discard(same[0]["n"])

    left = products_left(pending)

    if not left:
        PENDING_PRODUCTS.pop(user_key, None)
        return reply

    if related and platform == "LINE":
        pending["time"] = time.time()
        reply = as_reply(reply)
        # First, not last: LINE shows only the first few quick replies
        # without scrolling (the 🏠 移到日常 lesson of 2 Dec 2026).
        reply.buttons = [b for b in reply.buttons if b[1] != OTHER_PRICES]
        reply.buttons = ([(OTHER_PRICES_LABEL, OTHER_PRICES)] + reply.buttons)[:13]
        reply.text = (
            f"{reply.text}\n\n🏷️ 同一張照片還有 {len(left)} 個價格沒記帳：按「🏷️ 其他價格」"
        )

    return reply


def _undone(reply):
    """True when a ↩️ / 改成比價 reply says the record was removed."""
    return str(reply.text if isinstance(reply, Reply) else reply or "").startswith("↩️ 已取消")


def telegram_keyboard_after_tap(markup, data):
    """Telegram removes a message's buttons after a tap. On a several-
    price-tags message keep the others: 記帳 N removes 比價 N and 記帳 N,
    比價 N removes only itself, 取消 removes all. Returns the new
    inline_keyboard ([] = no buttons)."""
    buttons = [
        (b.get("text", ""), b.get("callback_data"))
        for row in (markup or {}).get("inline_keyboard") or []
        for b in row
    ]

    if data == PHOTO_CANCEL or not any(PRODUCT_LABEL.match(label) for label, _ in buttons):
        return []

    tapped = next((label for label, value in buttons if value == data), None)
    match = PRODUCT_LABEL.match(tapped or "")

    if not match:
        return []

    n = match.group(2)
    gone = {f"🔍 比價 {n}"}

    if match.group(1) == "✅ 記帳":
        gone.add(f"✅ 記帳 {n}")

    kept = [(label, value) for label, value in buttons if label not in gone and value]

    if not any(PRODUCT_LABEL.match(label) for label, _ in kept):
        return []

    rows = []

    for i in range(0, len(kept), 4):
        rows.append([{"text": label, "callback_data": value} for label, value in kept[i:i + 4]])

    return rows


def handle_photo(user_key, images):
    """images: [(bytes, mime_type)], one photo or several sent together."""
    try:
        result = read_photo(images)
    except (AINotConfigured, AIUnavailable) as e:
        return failed_reply(e)

    kind = str(result.get("type") or "").lower()
    item = clean_item(result.get("item"))
    amount = clean_amount(result.get("amount"))
    items = receipt_items(result) if kind != "price_tag" else []
    total_missing = False
    repeated = 0

    products = price_products(result) if kind == "price_tag" else []
    item, items, products = translate_leftovers(
        item, items, products, item_what=result.get("what") if kind == "price_tag" else ""
    )

    if items and amount:
        items, repeated = drop_repeated_block(items, amount)

    # Structure only, never what was read (for checking misreads in the log).
    print(f"Photo read: photos={len(images)} type={kind or '-'} amount={'yes' if amount else 'no'} "
          f"items={len(items)} products={len(products)} repeated={repeated}")

    if len(products) < 2:
        products = []

        # A long receipt photographed without its bottom: no 合計, but the
        # lines can be read. Use their sum and say so clearly.
        if not amount and items:
            listed = sum(a for _, _, a, _ in items)

            if listed > 0:
                kind, amount, total_missing = "receipt", clean_amount(listed), True

        if kind not in ("receipt", "price_tag") or not amount:
            return (
                "📷 這張照片沒看到價格或合計。\n"
                "收據請把最下面的「合計」一起拍進來（長收據可分 2-5 張，一次選好一起傳）；"
                "價格標籤請拍清楚數字。\n"
                "也可以直接打字：拉麵 1200"
            )

        if not item:
            item = "收據" if kind == "receipt" else "商品"

    data = {
        "kind": kind,
        "item": item,
        "amount": amount,
        "items": items,
        "products": products,
        "total_missing": total_missing,
        "repeated": repeated,
        "what": re.sub(r"\s+", " ", str(result.get("what") or "")).strip()[:40],
    }

    PENDING_PHOTO.pop(user_key, None)
    currency, currency_note, options = photo_currency(user_key, result)

    if options:
        return ask_photo_currency(user_key, data, options)

    return photo_reply(user_key, data, currency, currency_note)


def photo_reply(user_key, data, currency, currency_note):
    """The draft with ✅ 記帳 / 🔍 比價 buttons, once the currency is known."""
    kind, item, amount, items = data["kind"], data["item"], data["amount"], data["items"]

    if data["products"]:
        PENDING_RECEIPT_DETAILS.pop(user_key, None)
        return several_products_reply(data["products"], currency, currency_note.strip(), user_key)

    shown = f"{amount:,.0f}" if amount == int(amount) else f"{amount:,.2f}"
    money = f"{currency} {shown}" if currency else shown

    money_part = f" {currency} {amount_text(amount)}" if currency else f" {amount_text(amount)}"
    record_item = shorten_to_bytes(item, money_part)
    compare_item = shorten_to_bytes(item, money_part, MAX_BUTTON_BYTES - len("比價 ".encode("utf-8")))

    record_button = ("✅ 記帳", expense_line(record_item, amount, currency))
    compare_button = ("🔍 比價", f"比價 {expense_line(compare_item, amount, currency)}")
    cancel_button = ("取消", PHOTO_CANCEL)

    if kind == "receipt":
        item_block = ""

        if items:
            numbered = numbered_list(details_text(items).split("\n"))
            item_block = f"\n\n📄 內容（已翻譯）：\n{numbered}"
            listed = sum(a for _, _, a, _ in items)

            # Say so when the lines do not add up to the total (tax added
            # at the end, a line not read …); the total paid is what counts.
            if data["total_missing"]:
                item_block += (
                    "\n⚠️ 照片沒拍到「合計」，金額暫用品項加總，可能不完整。\n"
                    "長收據可以分 2-5 張拍，一次選好一起傳；或按 ✅ 後再用打字修正。"
                )
            elif abs(listed - amount) > max(1, amount * 0.01):
                item_block += f"\n（品項合計 {money_plain(listed)}，與總額不同；記帳用總額）"
            elif data.get("repeated"):
                item_block += f"\n（重複讀到的 {data['repeated']} 行已略過，品項合計＝總額）"

            PENDING_RECEIPT_DETAILS[user_key] = {
                "item": record_item,
                "currency": currency,
                "amount": amount,
                "details": details_text(items),
                "time": time.time(),
            }
        else:
            PENDING_RECEIPT_DETAILS.pop(user_key, None)

        text = (
            f"🧾 讀到收據：\n{item}  {money}{currency_note}{item_block}\n\n"
            "沒錯就按 ✅ 記帳，內容會一起保存（金額不對請取消後用打字）。"
            if items else
            f"🧾 讀到收據：\n{item}  {money}{currency_note}\n\n"
            "沒錯就按 ✅ 記帳（金額不對請取消後用打字）。"
        )
        buttons = [record_button, compare_button, cancel_button]
    else:
        what = data["what"]
        what_line = f"\n💡 這是什麼：{what}" if what else ""
        text = (
            f"🏷️ 讀到價格：\n{item}  {money}{currency_note}{what_line}\n\n"
            "按 🔍 比價 看跟台灣比划不划算，買了就按 ✅ 記帳。"
        )
        buttons = [compare_button, record_button, cancel_button]

    return Reply(text, buttons)


# -------------------------
# Voice
# -------------------------

def voice_line(result):
    """The typed line for what was said, or None."""
    kind = str(result.get("type") or "").lower()
    item = clean_item(result.get("item"))
    amount = said_or(result, "amount_said", "amount")
    currency = clean_currency(result.get("currency"))

    if kind == "expense" and item and amount:
        return expense_line(item, amount, currency)

    if kind == "compare" and item and amount:
        line = f"比價 {expense_line(item, amount, currency)}"
        taiwan = said_or(result, "taiwan_said", "taiwan_price")

        if taiwan:
            line += f" 台灣 {amount_text(taiwan)}"

        return line

    if kind == "report" and result.get("period") in REPORT_WORDS:
        return result["period"]

    return None


def cached(key, read):
    now = time.time()
    saved = HINT_CACHE.get(key)

    if saved and now - saved[0] < HINT_CACHE_SECONDS:
        return saved[1]

    try:
        value = read()
    except Exception as e:
        # Hints are optional: never fail a voice message because of them.
        print("Voice hints not read:", type(e).__name__)
        return saved[1] if saved else []

    HINT_CACHE[key] = (now, value)
    return value


def voice_hints(user_key):
    """Item names the user has used (newest first), then saved Taiwan-price items."""
    def own_items():
        trip_name = get_active_trip(user_key)
        expenses = list_expenses(user_key, trip_name)
        return [str(e.get("item", "")) for e in reversed(expenses)][:60]

    def price_items():
        return [str(i.get("item", "")) for i in list_taiwan_prices_from_sheet()][:60]

    return cached(("own", user_key), own_items) + cached(("prices",), price_items)


def handle_voice(user_key, platform, data, mime_type, seconds, run_text):
    """run_text(user_key, platform, text) handles a typed line (app.py)."""
    if seconds and seconds > MAX_VOICE_SECONDS:
        return VOICE_TOO_LONG_REPLY

    hints = voice_hints(user_key)

    try:
        result = read_voice(data, mime_type, hints)
    except (AINotConfigured, AIUnavailable) as e:
        return failed_reply(e)

    heard = re.sub(r"\s+", " ", str(result.get("heard") or "")).strip()[:80]
    heard_line = f"🎤 「{heard}」\n\n" if heard else ""
    kind = str(result.get("type") or "").lower()

    if kind == "end_trip":
        reply = as_reply(ask_end_trip(user_key))
        return Reply(heard_line + reply.text, reply.buttons)

    if kind == "multiple":
        return heard_line + "一次說一筆比較準確，例如「拉麵 一千二」，再說下一筆。"

    line = voice_line(result)

    if not line:
        return heard_line + "🤔 不確定要做什麼，這次沒有記錄。\n" + VOICE_HELP

    reply = as_reply(run_text(user_key, platform, line))
    return Reply(heard_line + reply.text, reply.buttons)
