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
import re
import time

import requests

from config import (
    GEMINI_API_KEY,
    GEMINI_MODELS,
    GEMINI_VOICE_MODELS,
    LINE_CHANNEL_ACCESS_TOKEN,
    TELEGRAM_BASE_URL,
    TELEGRAM_BOT_TOKEN,
)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

# Keep the whole webhook well under the server's 60 s limit
# (gunicorn.conf.py): download + Gemini + Google Sheets.
DOWNLOAD_TIMEOUT = 10
# All Gemini tries for one message share 25 s; one try gets at most 12 s,
# so a hanging model still leaves time for the next one.
GEMINI_TOTAL_SECONDS = 25
GEMINI_TRY_SECONDS = 12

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
 "currency": ISO 4217 code or null,
 "currency_symbol": string,
 "what": string or null,
 "products": [{"name": string, "amount": number, "what": string}],
 "items": [{"name": string, "qty": number, "amount": number}]}

Rules:
- receipt: a till receipt, bill or invoice. "item" = the shop name, or the
  main thing bought if the shop name is unclear. Always write the shop
  name the way Taiwanese travellers know it, never in kana or hangul:
  ダイコクドラッグ -> 大國藥妝, マツモトキヨシ -> 松本清,
  ドン・キホーテ -> 唐吉訶德, ビックカメラ -> Bic Camera,
  セブンイレブン -> 7-11, ファミリーマート -> 全家, ローソン -> Lawson,
  올리브영 -> Olive Young. If there is no known Chinese name, translate it
  into Traditional Chinese and add the type of shop (e.g. 「〇〇藥妝店」,
  「〇〇拉麵」). "amount" = the final total actually paid,
  tax included (合計 / お会計 / 합계 / Total), not a subtotal, not cash
  given, not change.
- price_tag: a shelf label, price tag, menu line or product with a price.
  "item" = the product with brand and model if shown (e.g.
  "Sony WH-1000XM6 耳機", "SK-II 青春露 230ml"). "amount" = the
  tax-included price (税込) if both are shown, otherwise the price shown.
- other: no readable price.
- Write "item" in Traditional Chinese (Taiwan), at most 20 characters, no
  digits for the price inside it. Product brands and model names that are
  written in Latin letters stay as printed (Sony, SK-II, WH-1000XM6).
  NEVER output hiragana, katakana or hangul in "item", "what" or item
  names: use the Chinese brand name Taiwanese know (メンソレータム ->
  曼秀雷敦, ロート -> 樂敦, サロンパス -> 撒隆巴斯, ニチバン -> 米佳膚),
  otherwise write the brand in Latin letters (ロイヒ -> Roihi).
- "currency" from symbols or language: ¥ / 円 -> JPY, ₩ / 원 -> KRW,
  ฿ / บาท -> THB, NT$ or a Taiwanese receipt -> TWD, HK$ -> HKD,
  S$ -> SGD, RM -> MYR, ₫ -> VND, ₱ -> PHP, € -> EUR, US$ -> USD,
  £ -> GBP, A$ -> AUD, C$ -> CAD, NZ$ -> NZD, CHF -> CHF, ₹ -> INR,
  Chinese mainland 元 / ¥ with simplified Chinese -> CNY. Any other
  country: its ISO 4217 code. With no symbol, the shop's country may
  tell (a UK shop such as Tesco or Boots -> GBP).
  A plain "$" with no country (no NT$, HK$, US$, S$ …) -> null: the bot
  then uses the currency of the current trip.
  null if you cannot tell.
- "what" (price_tag only, else null): what this product is and what it is
  for, in Traditional Chinese (Taiwan), at most 25 characters
  (e.g. "眼藥水，舒緩眼睛疲勞", "酸痛貼布，肩頸腰痛用", "抹茶口味巧克力餅乾").
- "products" (price_tag only, else []): when the photo shows SEVERAL
  products with their own prices (several tags, a shelf, a menu), list
  each, at most 5, biggest / clearest first: "name" as for "item",
  "amount" its tax-included price, "what" as below. "item" / "amount" /
  "what" are then the first product. One product only: [].
- "items" (receipt only, else []): every purchased line in order, at most
  80; do not stop early on a long receipt. "name": the product translated
  into Traditional Chinese (Taiwan), brand and model kept, short (e.g.
  "合利他命 EX Plus", "休足時間 腳底貼", "龍角散 喉糖", "大正百保能 黃金A",
  "參天 FX Neo 眼藥水", "液體OK繃"). Translate EVERY name, also the
  last lines of a long list; a name must never contain kana or hangul.
  "qty": the quantity (1 if not shown). "amount": the line total after
  its own discount: a discount or coupon printed under an item (値引,
  割引, クーポン, 할인, off) is NOT a separate line; subtract it from that
  item. A discount for the whole receipt is one line named "折扣" with a
  negative amount. Leave out subtotal, total, tax, tax-free notes,
  points, payment, cash given and change.
- "currency_symbol": exactly what is printed next to the amount
  ("$", "HK$", "NT$", "¥", "円", "₩", "元", "฿" …), or "" if nothing is
  printed. Do not guess here.
- "amount" as a plain number (1200, not "1,200").
"""

VOICE_PROMPT = """You turn a short voice note from a Taiwanese traveller into one action
for an expense bot. Speech may be Mandarin (Taiwan), English, Taiwanese
Hokkien, Japanese or a mix. Answer with JSON only:
{"heard": string,
 "type": "expense" | "compare" | "report" | "end_trip" | "multiple" | "unclear",
 "item": string or null,
 "amount": number or null,
 "amount_said": string or null,
 "currency": ISO 4217 code or null,
 "taiwan_price": number or null,
 "taiwan_said": string or null,
 "period": "今天" | "昨天" | "本週" | "本月" | "上個月" | "本趟" | null}

Rules:
- "heard": what was said, written in Traditional Chinese (Taiwan). Write
  numbers exactly as spoken (一百五 stays 一百五, 1500 stays 1500).
- expense: they spent money ("拉麵 一千二", "計程車三千日幣").
- compare: they ask whether something is cheaper than in Taiwan, or say
  比價 / 划算嗎 ("比價 耳機 三萬日幣 台灣九千").
- report: they ask how much they spent (今天花多少 -> 今天,
  這趟花了多少 -> 本趟, 這個月 -> 本月, 這禮拜 -> 本週).
- end_trip: they say the trip is over or they are back home
  (我回台灣了, 旅程結束).
- multiple: more than one expense in one message.
- unclear: anything else, or you are not sure.
- "item" in Traditional Chinese, short, no amount inside it. Keep the
  brand together with the product exactly as said ("Adidas Stan Smith",
  "Nike Air Force 1"), never drop the brand.
- "amount_said": the amount exactly as spoken, number words only, no
  currency words ("一百五", "一千二", "兩萬", "1500", "三千五百").
  "taiwan_said": the same for the Taiwan price.
- "amount" / "taiwan_price": the same amounts in digits. A digit after a
  unit is the next lower place: 一百五 = 150, 兩百八 = 280,
  一千二 = 1200, 三千五 = 3500, 一萬八 = 18000; 一百零五 = 105.
- "currency" only when a currency is said: 日幣 / 日圓 / 円 / yen -> JPY,
  韓元 / 韓幣 -> KRW, 泰銖 -> THB, 台幣 -> TWD, 美金 -> USD,
  港幣 -> HKD, 人民幣 -> CNY, 歐元 -> EUR. 元 / 塊 alone -> null.
- "taiwan_price": a Taiwan price said for a compare (台灣九千 -> 9000).
- Names: write brand and product names in their usual form (English
  brands in English letters: "Air Jordan", "AirPods", "Nike"; Taiwanese and
  Japanese names in Chinese: 乖乖, 合利他命, 休足時間). Listen carefully to
  every syllable: "Air Jordan" is not "AirPods", 乖乖 is not 妖怪.
- Words this traveller often uses are listed below. When what you hear
  sounds like one of them, write it exactly that way. Do not force a
  word from the list when the sound is clearly different.
"""

# Common things Taiwanese travellers buy or pay for. Combined with the
# user's own item names (commands/media.py) as hints for voice.
COMMON_WORDS = [
    "Air Jordan", "AJ 球鞋", "Nike", "Nike Air", "Air Force 1", "Air Max",
    "Stan Smith", "Adidas", "New Balance", "Onitsuka Tiger", "ASICS",
    "AirPods", "AirPods Pro", "iPhone", "iPad", "Switch", "Sony", "Dyson",
    "Uniqlo", "GU", "無印良品", "Bic Camera", "唐吉訶德", "松本清", "大國藥妝",
    "7-11", "全家", "Lawson", "星巴克", "麥當勞", "一蘭拉麵", "壽司", "燒肉",
    "拉麵", "便當", "咖啡", "啤酒", "計程車", "地鐵", "新幹線", "Suica", "飯店",
    "乖乖", "義美", "白色戀人", "東京香蕉", "薯條三兄弟", "Royce", "合利他命",
    "休足時間", "EVE 止痛藥", "龍角散", "曼秀雷敦", "SK-II", "肌研",
    "吉伊卡哇", "寶可夢", "三麗鷗", "扭蛋", "伴手禮", "門票", "藥妝",
]


MAX_PHOTOS = 5

GROUP_PROMPT = """You get {n} photos sent together, in this order.
- If they are parts of ONE long receipt (top to bottom, possibly
  overlapping): answer as ONE receipt. List every purchased line once,
  and take the total from the photo that shows 合計 / Total. The bottom
  lines of one photo are often the top lines of the next: match them
  and list them only once. Check before answering: the item lines should
  add up to about the total (or the amount before a tax-free deduction);
  if they add up to clearly more, look for lines you listed twice from
  the overlap and remove the repeats.
- Otherwise (several price tags or products): answer as price_tag and put
  every product from all photos in "products".

"""


def read_photo(images):
    """images: [(bytes, mime_type)], 1 to MAX_PHOTOS, in the order sent."""
    images = images[:MAX_PHOTOS]
    prompt = PHOTO_PROMPT if len(images) == 1 else GROUP_PROMPT.format(n=len(images)) + PHOTO_PROMPT
    return ask_gemini(prompt, [(data, mime or "image/jpeg") for data, mime in images])


def read_voice(data, mime_type, hints=()):
    """hints: the user's own item names (newest first)."""
    words = []

    for word in list(hints) + COMMON_WORDS:
        word = str(word or "").strip()[:30]

        if word and word not in words:
            words.append(word)

    prompt = VOICE_PROMPT + "\nWords this traveller often uses:\n" + "、".join(words[:120]) + "\n"

    return ask_gemini(prompt, [(data, mime_type or "audio/ogg")], GEMINI_VOICE_MODELS)


# Kana and hangul: left in a name means it was not translated.
NOT_TRANSLATED = re.compile(r"[\u3040-\u30ff\u31f0-\u31ff\uff66-\uff9f\u1100-\u11ff\u3130-\u318f\uac00-\ud7af]")

TRANSLATE_PROMPT = """Rewrite each name below the way a Taiwanese traveller would write it:
Traditional Chinese (Taiwan), the Chinese brand name Taiwanese know if
there is one (パブロン -> 百保能, サンテ -> 參天, ロート -> 樂敦,
メンソレータム -> 曼秀雷敦, キャベジン -> 克潰精), otherwise the brand in
Latin letters. Keep Latin letters, numbers and sizes as they are. No kana,
no hangul. Short. Same order and the same number of names.
Answer with JSON only: {"names": [string, ...]}

Names:
"""

TRANSLATE_SECONDS = 10


def translate_names(names):
    """Second, text-only request for names Gemini left in kana / hangul.
    Returns the new names in the same order, or None (keep the old ones)."""
    names = [str(n) for n in names]

    if not names:
        return []

    try:
        answer = ask_gemini(
            TRANSLATE_PROMPT + "\n".join(f"{i}. {n}" for i, n in enumerate(names, start=1)),
            [],
            total_seconds=TRANSLATE_SECONDS,
        )
    except (AINotConfigured, AIUnavailable):
        return None

    new = answer.get("names")

    if not isinstance(new, list) or len(new) != len(names):
        print("Translate names: answer not usable")
        return None

    return [str(n or "").strip() or old for n, old in zip(new, names)]


def ask_gemini(prompt, files, models=None, total_seconds=None):
    """
    files: [(bytes, mime_type)] sent inline after the prompt.
    Returns the JSON object Gemini answered with (a dict).
    """
    if not GEMINI_API_KEY:
        raise AINotConfigured()

    parts = [{"text": prompt}]

    for data, mime_type in files:
        parts.append({"inline_data": {"mime_type": mime_type, "data": base64.b64encode(data).decode("ascii")}})

    body = {
        "contents": [{
            "role": "user",
            "parts": parts
        }],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0}
    }

    reason = "error"

    # The next model is tried when one is gone (404), does not accept the
    # request (400), is over its free daily quota (429) or is busy (5xx).
    # Also after a timeout, while time is left. Not after a key problem
    # (401 / 403).
    deadline = time.time() + (total_seconds or GEMINI_TOTAL_SECONDS)

    for model in (models or GEMINI_MODELS):
        started = time.time()
        left = deadline - started

        if left < 3:
            break

        try:
            response = requests.post(
                GEMINI_URL.format(model=model),
                headers={"x-goog-api-key": GEMINI_API_KEY, "Content-Type": "application/json"},
                json=body,
                timeout=min(GEMINI_TRY_SECONDS, left)
            )
        except requests.Timeout:
            # A model that hangs (seen 2 Dec: gemini-3.8-flash under high
            # demand) is skipped; the next one gets the time that is left.
            print("Gemini error:", model, "timeout")
            reason = "timeout"
            continue
        except Exception as e:
            print("Gemini error:", model, type(e).__name__)
            raise AIUnavailable("error")

        if response.status_code == 200:
            # Model and time only; never what was read.
            print(f"Gemini read: {model} {time.time() - started:.1f}s")
            return parse_answer(response, model)

        print("Gemini error:", model, response.status_code, error_message(response))

        if response.status_code == 429:
            reason = "quota"
            continue

        if response.status_code in (400, 404) or response.status_code >= 500:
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
