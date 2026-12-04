"""
Currency names and codes shared by recording, photos, voice and the
converter (4 Dec 2026: any currency can be recorded, not only the 13 in
config.SUPPORTED_CURRENCIES).

- config.SUPPORTED_CURRENCIES: the common currencies, matched in any
  letter case (「jpy」「yen」「日幣」「¥」), and the currency buttons.
- Any other ISO 4217 code counts when typed in CAPITALS (「Tesco GBP 55.30」),
  or by its Chinese name (英鎊, 澳幣 …) or symbol (£).
- A few codes that are also everyday English words (ALL, TOP, CUP …) are
  never taken from text, so 「UNIQLO TOP 590」 stays an item name.
"""

import re

from config import SUPPORTED_CURRENCIES

# Chinese names (and a few symbols) not in config.SUPPORTED_CURRENCIES.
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
    "英鎊": "GBP", "英镑": "GBP", "£": "GBP",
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

# Codes that are also everyday words in capitals on menus, tags and shop
# names. Never taken from typed text (a button or the photo reader may
# still use them).
AMBIGUOUS_CODES = {"ALL", "TOP", "CUP", "PEN", "MAD", "SOS", "GEL", "BOB", "NAD", "BAM", "TVD", "SHP"}

CODE_TOKEN = re.compile(r"(?<![A-Za-z])([A-Z]{3})(?![A-Za-z])")

# Common codes also accepted in small letters (「tesco gbp 55」). Not
# "try" (Turkish lira) or "mop" (Macau pataca): everyday words.
LOWERCASE_OK = {"GBP", "AUD", "CAD", "NZD", "CHF", "IDR", "INR", "AED"}
LOWER_TOKEN = re.compile(r"(?i)(?<![A-Za-z])(" + "|".join(sorted(LOWERCASE_OK)) + r")(?![A-Za-z])")

# Longest first, so 「新加坡幣」 wins over 「新幣」.
_NAMES_LONGEST_FIRST = sorted(EXTRA_NAMES, key=len, reverse=True)


def is_known_currency(code):
    """A code the bot can record (it still needs a rate to convert)."""
    code = str(code or "").strip().upper()
    return code in SUPPORTED_CURRENCIES or code in ISO_CODES


def find_extra_currency(text):
    """A currency written as a capital ISO code (「GBP」) or a Chinese name /
    symbol (「英鎊」「£」) in free text, or None. The common currencies'
    own words are handled by currency_utils.detect_currency first."""
    text = str(text or "")

    for match in CODE_TOKEN.finditer(text):
        code = match.group(1)

        if code in ISO_CODES and code not in AMBIGUOUS_CODES:
            return code

    match = LOWER_TOKEN.search(text)

    if match:
        return match.group(1).upper()

    for name in _NAMES_LONGEST_FIRST:
        if name in text:
            return EXTRA_NAMES[name]

    return None


def remove_extra_currency(text, code):
    """Remove the capital code and the Chinese names / symbols of `code`."""
    if not code:
        return text

    flags = re.IGNORECASE if code in LOWERCASE_OK else 0
    cleaned = re.sub(r"(?<![A-Za-z])" + re.escape(code) + r"(?![A-Za-z])", " ", text, flags=flags)

    for name in _NAMES_LONGEST_FIRST:
        if EXTRA_NAMES[name] == code:
            cleaned = cleaned.replace(name, " ")

    return cleaned
