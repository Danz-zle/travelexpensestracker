import re

from config import SUPPORTED_CURRENCIES
from currency_names import find_extra_currency, is_known_currency, remove_extra_currency
from exchange import convert_currency


def is_word_keyword(keyword):
    return re.match(r"^[a-zA-Z0-9]+$", keyword) is not None


def keyword_exists(text, keyword):
    lower_text = text.lower()
    lower_keyword = keyword.lower()

    if is_word_keyword(lower_keyword):
        pattern = r"\b" + re.escape(lower_keyword) + r"\b"
        return re.search(pattern, lower_text) is not None

    return lower_keyword in lower_text


def detect_currency(text):
    matches = []

    for currency_code, keywords in SUPPORTED_CURRENCIES.items():
        for keyword in keywords:
            if keyword_exists(text, keyword):
                matches.append({
                    "currency": currency_code,
                    "keyword": keyword,
                    "length": len(keyword)
                })

    if not matches:
        # Any other currency: a capital ISO code (GBP) or a Chinese name
        # / symbol (英鎊, 澳幣, £), since 4 Dec 2026.
        return find_extra_currency(text)

    best_match = sorted(
        matches,
        key=lambda x: x["length"],
        reverse=True
    )[0]

    return best_match["currency"]


def remove_currency_words(text, code=None):
    """Removes the common currencies' words, plus the capital code and
    Chinese names of `code` (the currency that was detected)."""
    cleaned = remove_extra_currency(text, code) if code else text
    all_keywords = []

    for keywords in SUPPORTED_CURRENCIES.values():
        all_keywords.extend(keywords)

    all_keywords = sorted(
        all_keywords,
        key=len,
        reverse=True
    )

    for keyword in all_keywords:
        if is_word_keyword(keyword):
            cleaned = re.sub(
                r"\b" + re.escape(keyword) + r"\b",
                "",
                cleaned,
                flags=re.IGNORECASE
            )
        else:
            cleaned = re.sub(
                re.escape(keyword),
                "",
                cleaned,
                flags=re.IGNORECASE
            )

    return cleaned


# A number may be written plainly (12000, 59.9) or with thousands
# separators (12,000 or 1,234.56). The full-width comma is accepted too.
NUMBER_PATTERN = r"\d{1,3}(?:[,\uFF0C]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"

MINUS_SIGNS = "-\u2212\uFF0D"


def is_negative_number(text, start):
    """
    True when the number starting at `start` has a minus sign directly
    in front of it, and that minus sign is not part of a word.
    "Lunch -50" is negative. "T-800" and "iPhone-15" are not.
    """
    if start == 0 or text[start - 1] not in MINUS_SIGNS:
        return False

    if start == 1:
        return True

    return text[start - 2].isspace()


def extract_last_number(text):
    matches = list(
        re.finditer(
            NUMBER_PATTERN,
            text
        )
    )

    if not matches:
        return None, text

    last_match = matches[-1]

    # Negative amounts are refused instead of being saved as positive.
    if is_negative_number(text, last_match.start()):
        return None, text

    raw_number = (
        last_match.group()
        .replace(",", "")
        .replace("\uFF0C", "")
    )

    price = float(raw_number) if "." in raw_number else int(raw_number)

    cleaned_text = text[:last_match.start()] + text[last_match.end():]

    return price, cleaned_text


def normalize_spaces(text):
    return re.sub(r"\s+", " ", text).strip()


def parse_message(text):
    currency = detect_currency(text)

    if currency is None:
        return None, None, None

    cleaned = remove_currency_words(text, currency)

    price, item_text = extract_last_number(cleaned)

    item_name = normalize_spaces(item_text)

    if price is None or item_name == "":
        return None, None, currency

    return item_name, price, currency


def parse_rate_command(text):
    parts = text.strip().split()

    if len(parts) < 2:
        return None

    target = parts[1].upper()

    if is_known_currency(target):
        return target

    return None


def convert_to_twd(amount, currency):
    if currency == "TWD":
        return amount

    return convert_currency(
        amount,
        currency,
        "TWD"
    )


# "台灣 450", "台灣價 7,490", "TW NT$450" typed after a price check.
TAIWAN_PRICE_WORDS = r"(?:台灣價?|台湾价?|TW價?|TW)"

TAIWAN_PRICE_SUFFIX = re.compile(
    r"(?i)\s+" + TAIWAN_PRICE_WORDS + r"\s*[:：]?\s*(?:NT\$|\$)?\s*("
    + NUMBER_PATTERN + r")\s*元?\s*$"
)

TAIWAN_PRICE_ONLY = re.compile(
    r"(?i)^" + TAIWAN_PRICE_WORDS + r"\s*[:：]?\s*(?:NT\$|\$)?\s*("
    + NUMBER_PATTERN + r")\s*元?$"
)


def number_value(text):
    return float(text.replace(",", "").replace("\uFF0C", ""))


def split_taiwan_price(text):
    """
    "手帕 JPY 3000 台灣 450" -> ("手帕 JPY 3000", 450.0)
    Without a Taiwan price at the end: (text, None).
    """
    match = TAIWAN_PRICE_SUFFIX.search(text)

    if not match:
        return text, None

    return text[:match.start()].strip(), number_value(match.group(1))


def taiwan_price_only(text):
    """ "台灣 450" on its own -> 450.0, otherwise None."""
    match = TAIWAN_PRICE_ONLY.match(text.strip())

    if not match:
        return None

    return number_value(match.group(1))
