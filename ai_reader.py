"""
Reads photos and voice messages with Google's Gemini API (free tier).

- Photos (receipts, price tags) and voice notes are sent to Gemini,
  which answers with a small JSON object. Nothing is saved here; the
  caller decides what to do with the answer.
- Off until GEMINI_API_KEY is set on Render (config.py).
- Free tier: Google may use what is sent to improve its products
  (owner accepted this on 2 Dec 2026).
"""

import base64
import json

import requests

from config import (
    GEMINI_API_KEY,
    GEMINI_MODELS,
    LINE_CHANNEL_ACCESS_TOKEN,
    TELEGRAM_BASE_URL,
    TELEGRAM_BOT_TOKEN,
)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Keep the whole webhook well under the server's 60 s limit
# (gunicorn.conf.py): download + Gemini + Google Sheets.
DOWNLOAD_TIMEOUT = 10
GEMINI_TIMEOUT = 20

MAX_FILE_BYTES = 15 * 1024 * 1024   # Gemini inline limit is 20 MB per request
MAX_VOICE_SECONDS = 60


class AINotConfigured(Exception):
    """GEMINI_API_KEY is not set."""


class AIUnavailable(Exception):
    """Gemini or the file download failed. str(e) is a short reason."""


def is_enabled():
    return bool(GEMINI_API_KEY)


# -------------------------
# Downloading the file
# -------------------------

def telegram_file(file_id):
    """Bytes of a Telegram photo / voice file (bots can fetch up to 20 MB)."""
    try:
        info = requests.get(
            TELEGRAM_BASE_URL + "/getFile",
            params={"file_id": file_id},
            timeout=DOWNLOAD_TIMEOUT
        ).json()
        path = info["result"]["file_path"]
        size = info["result"].get("file_size") or 0

        if size > MAX_FILE_BYTES:
            raise AIUnavailable("too_big")

        response = requests.get(
            f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{path}",
            timeout=DOWNLOAD_TIMEOUT
        )
        response.raise_for_status()
    except AIUnavailable:
        raise
    except Exception as e:
        # Never print the URL: it contains the bot token.
        print("Telegram file download error:", type(e).__name__)
        raise AIUnavailable("download")

    return check_size(response.content)


def line_file(message_id):
    """Bytes and content type of a LINE image / audio message."""
    try:
        response = requests.get(
            f"https://api-data.line.me/v2/bot/message/{message_id}/content",
            headers={"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}"},
            timeout=DOWNLOAD_TIMEOUT
        )
        response.raise_for_status()
    except Exception as e:
        print("LINE file download error:", type(e).__name__)
        raise AIUnavailable("download")

    content_type = (response.headers.get("Content-Type") or "").split(";")[0].strip()

    return check_size(response.content), content_type


def check_size(data):
    if not data:
        raise AIUnavailable("download")

    if len(data) > MAX_FILE_BYTES:
        raise AIUnavailable("too_big")

    return data


# -------------------------
# Asking Gemini
# -------------------------

PHOTO_PROMPT = """You read a photo sent by a Taiwanese traveller to an expense bot.
Decide what it shows and answer with JSON only:
{"type": "receipt" | "price_tag" | "other",
 "item": string,
 "amount": number or null,
 "currency": ISO 4217 code or null}

Rules:
- receipt: a till receipt, bill or invoice. "item" = the shop name, or the
  main thing bought if the shop name is unclear (e.g. "一蘭拉麵",
  "Lawson 便利商店", "唐吉訶德"). "amount" = the final total actually paid,
  tax included (合計 / お会計 / 합계 / Total), not a subtotal, not cash
  given, not change.
- price_tag: a shelf label, price tag, menu line or product with a price.
  "item" = the product with brand and model if shown (e.g.
  "Sony WH-1000XM6 耳機", "SK-II 青春露 230ml"). "amount" = the
  tax-included price (税込) if both are shown, otherwise the price shown.
- other: no readable price.
- Write "item" in Traditional Chinese (Taiwan), keep brand and model names
  as printed, at most 20 characters, no digits for the price inside it.
- "currency" from symbols or language: ¥ / 円 -> JPY, ₩ / 원 -> KRW,
  ฿ / บาท -> THB, NT$ or a Taiwanese receipt -> TWD, HK$ -> HKD,
  S$ -> SGD, RM -> MYR, ₫ -> VND, ₱ -> PHP, € -> EUR, US$ -> USD,
  Chinese mainland 元 / ¥ with simplified Chinese -> CNY.
  null if you cannot tell.
- "amount" as a plain number (1200, not "1,200").
"""

VOICE_PROMPT = """You turn a short voice note from a Taiwanese traveller into one action
for an expense bot. Speech may be Mandarin (Taiwan), English, Taiwanese
Hokkien, Japanese or a mix. Answer with JSON only:
{"heard": string,
 "type": "expense" | "compare" | "report" | "end_trip" | "multiple" | "unclear",
 "item": string or null,
 "amount": number or null,
 "currency": ISO 4217 code or null,
 "taiwan_price": number or null,
 "period": "今天" | "昨天" | "本週" | "本月" | "上個月" | "本趟" | null}

Rules:
- "heard": what was said, written in Traditional Chinese (Taiwan).
- expense: they spent money ("拉麵 一千二", "計程車三千日幣").
- compare: they ask whether something is cheaper than in Taiwan, or say
  比價 / 划算嗎 ("比價 耳機 三萬日幣 台灣九千").
- report: they ask how much they spent (今天花多少 -> 今天,
  這趟花了多少 -> 本趟, 這個月 -> 本月, 這禮拜 -> 本週).
- end_trip: they say the trip is over or they are back home
  (我回台灣了, 旅程結束).
- multiple: more than one expense in one message.
- unclear: anything else, or you are not sure.
- "item" in Traditional Chinese, short, no amount inside it.
- Chinese numbers to digits: 一千二 = 1200, 三千五 = 3500,
  一萬八 = 18000, 兩百 = 200, 三萬 = 30000.
- "currency" only when a currency is said: 日幣 / 日圓 / 円 / yen -> JPY,
  韓元 / 韓幣 -> KRW, 泰銖 -> THB, 台幣 -> TWD, 美金 -> USD,
  港幣 -> HKD, 人民幣 -> CNY, 歐元 -> EUR. 元 / 塊 alone -> null.
- "taiwan_price": a Taiwan price said for a compare (台灣九千 -> 9000).
"""


def read_photo(data, mime_type):
    return ask_gemini(PHOTO_PROMPT, data, mime_type or "image/jpeg")


def read_voice(data, mime_type):
    return ask_gemini(VOICE_PROMPT, data, mime_type or "audio/ogg")


def ask_gemini(prompt, data, mime_type):
    """Returns the JSON object Gemini answered with (a dict)."""
    if not GEMINI_API_KEY:
        raise AINotConfigured()

    body = {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": prompt},
                {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(data).decode("ascii")}}
            ]
        }],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0}
    }

    reason = "error"

    # The second model is only tried when the first one is gone (404) or
    # its free daily quota is used up (429); both answer at once.
    for model in GEMINI_MODELS:
        try:
            response = requests.post(
                GEMINI_URL.format(model=model),
                headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                json=body,
                timeout=GEMINI_TIMEOUT
            )
        except requests.Timeout:
            print("Gemini error:", model, "timeout")
            raise AIUnavailable("timeout")
        except Exception as e:
            print("Gemini error:", model, type(e).__name__)
            raise AIUnavailable("error")

        if response.status_code == 200:
            return parse_answer(response, model)

        print("Gemini error:", model, response.status_code, error_message(response))

        if response.status_code == 429:
            reason = "quota"
            continue

        if response.status_code == 404:
            continue

        raise AIUnavailable("error")

    raise AIUnavailable(reason)


def error_message(response):
    try:
        return str(response.json().get("error", {}).get("message", ""))[:200]
    except Exception:
        return ""


def parse_answer(response, model):
    try:
        payload = response.json()
        parts = payload["candidates"][0]["content"]["parts"]
        text = "".join(part.get("text", "") for part in parts).strip()

        if text.startswith("```"):
            text = text.strip("`")
            text = text[text.find("{"):]

        answer = json.loads(text)
    except Exception as e:
        print("Gemini answer not understood:", model, type(e).__name__)
        raise AIUnavailable("error")

    if not isinstance(answer, dict):
        raise AIUnavailable("error")

    return answer
