import hmac
import base64
import hashlib
import requests
from collections import OrderedDict

from flask import Flask, request, jsonify

from command_aliases import normalize_command_text
from config import LINE_CHANNEL_ACCESS_TOKEN, LINE_CHANNEL_SECRET, TELEGRAM_BASE_URL
from currency_utils import taiwan_price_only
from replies import as_reply, line_quick_reply, telegram_markup
from sheets_api import SheetsUnavailable
import telegram_security
import ai_reader
import photo_groups
import keep_awake
import menu

from commands.utility import *
from commands.convert import handle_conversion, handle_rate_table, parse_conversion, table_request
from commands.pace import handle_days, is_days_command
from commands.shopping import *
from commands.trips import *
from commands.expenses import *
from commands.reports import for_line, handle_report, report_period
from commands.lists import handle_list, is_list_request
from commands.quick import (
    compare_argument,
    handle_compare,
    handle_currency_choice,
    handle_quick_record,
    handle_record_button,
    handle_buy,
    is_buy_button,
    handle_trip_choice,
    is_trip_choice,
    handle_home_button,
    is_home_button,
    handle_undo,
    is_currency_choice,
    is_record_button,
    is_undo_command
)
from commands.media import (
    failed_reply,
    handle_other_prices,
    handle_photo,
    handle_photo_cancel,
    handle_photo_currency,
    is_photo_currency,
    handle_voice,
    is_other_prices,
    is_photo_cancel,
    telegram_keyboard_after_tap,
    track_product_tap
)

app = Flask(__name__)

# Webhook events already handled, newest last. LINE (with webhook
# redelivery on) and Telegram may send the same event again when the
# bot was slow to answer, e.g. while waking up; it must not be recorded
# twice. Kept in memory: after a restart nothing was half-handled.
SEEN_EVENTS = OrderedDict()
SEEN_EVENTS_MAX = 1000


def already_handled(event_key):
    """True if this event was seen before; otherwise remembers it."""
    if not event_key:
        return False

    if event_key in SEEN_EVENTS:
        return True

    SEEN_EVENTS[event_key] = True

    if len(SEEN_EVENTS) > SEEN_EVENTS_MAX:
        SEEN_EVENTS.popitem(last=False)

    return False

# Ask Telegram to sign its webhook calls. Never raises; if it fails,
# the webhook keeps working without the check.
telegram_security.register_secret_with_telegram()

# Stay awake at meal times on Render's free plan (see keep_awake.py).
keep_awake.start()

# Telegram "/" commands and the LINE rich menu (in the background).
menu.start()

SHEETS_UNAVAILABLE_REPLY = (
    "⚠️ 暫時無法連線 Google Sheets\n"
    "無法讀取資料，這次沒有做任何變更。請一分鐘後再試。"
)

UNEXPECTED_ERROR_REPLY = (
    "❌ 發生錯誤\n"
    "重傳之前，請先用 RECENT 確認上一個動作是否已儲存。"
)


# -------------------------
# Sending
# -------------------------

# Telegram photo: uploaded from our own static/ folder, not sent as a
# URL. With a URL, Telegram downloads the picture from this server while
# our single worker is still waiting for sendPhoto, so the download can
# never be answered and the picture times out (seen 8 Dec 2026; LINE is
# fine because it downloads after our reply). After the first upload
# Telegram's file_id is reused, so later welcomes send no file at all.
TELEGRAM_PHOTO_IDS = {}


def static_path_for(url):
    """https://…/static/brand/quickstart.jpg?v=1 → static/brand/quickstart.jpg"""
    import os
    path = url.split("?", 1)[0]
    if "/static/" not in path:
        return None
    local = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", path.split("/static/", 1)[1])
    return local if os.path.isfile(local) else None


def send_telegram_photo(chat_id, url):
    """Never raises; a failed picture never stops the text."""
    try:
        cached = TELEGRAM_PHOTO_IDS.get(url)

        if cached:
            result = requests.post(
                TELEGRAM_BASE_URL + "/sendPhoto",
                json={"chat_id": chat_id, "photo": cached},
                timeout=15
            ).json()
        else:
            local = static_path_for(url)
            if not local:
                print("Telegram photo send error: file not found")
                return

            with open(local, "rb") as f:
                result = requests.post(
                    TELEGRAM_BASE_URL + "/sendPhoto",
                    data={"chat_id": chat_id},
                    files={"photo": (local.rsplit("/", 1)[-1], f, "image/jpeg")},
                    timeout=20
                ).json()

        if not result.get("ok"):
            TELEGRAM_PHOTO_IDS.pop(url, None)
            print("Telegram photo send error:", str(result.get("description", ""))[:120])
            return

        sizes = (result.get("result") or {}).get("photo") or []
        if sizes:
            TELEGRAM_PHOTO_IDS[url] = sizes[-1].get("file_id")
    except Exception as e:
        print("Telegram photo send error:", type(e).__name__)


def send_telegram_message(chat_id, reply):
    reply = as_reply(reply)
    payload = {"chat_id": chat_id, "text": reply.text}

    # A message can carry either inline buttons or the menu keyboard.
    # The menu keyboard stays on screen once sent, so it only needs to
    # ride along with replies that have no inline buttons.
    payload["reply_markup"] = telegram_markup(reply) or menu.telegram_keyboard()

    if reply.image:
        send_telegram_photo(chat_id, reply.image[0])

    try:
        requests.post(TELEGRAM_BASE_URL + "/sendMessage", json=payload, timeout=10)
    except Exception as e:
        print("Telegram send error:", type(e).__name__)


def telegram_button_tapped(callback_id, chat_id, message_id, data="", markup=None):
    """Stop the spinner on the button and remove the buttons, so each
    button can only be used once. A several-price-tags message keeps
    the buttons of the products not handled yet."""
    try:
        requests.post(
            TELEGRAM_BASE_URL + "/answerCallbackQuery",
            json={"callback_query_id": callback_id},
            timeout=10
        )

        if chat_id and message_id:
            requests.post(
                TELEGRAM_BASE_URL + "/editMessageReplyMarkup",
                json={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "reply_markup": {"inline_keyboard": telegram_keyboard_after_tap(markup, data)},
                },
                timeout=10
            )
    except Exception as e:
        print("Telegram callback error:", type(e).__name__)


def line_messages(reply, text_message):
    """LINE reply: the picture (if any) first, then the text with its
    quick-reply buttons. One reply can hold up to 5 messages, all free."""
    if not reply.image:
        return [text_message]

    full, preview = reply.image
    return [
        {"type": "image", "originalContentUrl": full, "previewImageUrl": preview},
        text_message,
    ]


def send_line_message(reply_token, reply):
    reply = as_reply(reply)
    message = {"type": "text", "text": reply.text}
    quick = line_quick_reply(reply)

    if quick:
        message["quickReply"] = quick

    try:
        requests.post(
            "https://api.line.me/v2/bot/message/reply",
            headers={"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}", "Content-Type": "application/json"},
            json={"replyToken": reply_token, "messages": line_messages(reply, message)},
            timeout=10
        )
    except Exception as e:
        print("LINE send error:", type(e).__name__)


def show_working(platform, chat_id):
    """Typing dots / loading animation while a photo or voice is read
    (a few seconds). Never raises."""
    try:
        if platform == "Telegram":
            requests.post(
                TELEGRAM_BASE_URL + "/sendChatAction",
                json={"chat_id": chat_id, "action": "typing"},
                timeout=5
            )
        else:
            requests.post(
                "https://api.line.me/v2/bot/chat/loading/start",
                headers={"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}", "Content-Type": "application/json"},
                json={"chatId": chat_id, "loadingSeconds": 30},
                timeout=5
            )
    except Exception as e:
        print("Working indicator error:", type(e).__name__)


def verify_line_signature(body, signature):
    if not LINE_CHANNEL_SECRET:
        return False
    expected = base64.b64encode(
        hmac.new(LINE_CHANNEL_SECRET.encode("utf-8"), body, hashlib.sha256).digest()
    ).decode("utf-8")
    return hmac.compare_digest(expected, signature)


# -------------------------
# Routing
# -------------------------

def handle_cancel(user_key):
    return (
        handle_cancel_expense_delete(user_key)
        or handle_cancel_trip_delete(user_key)
        or "目前沒有等待取消的操作。(Nothing to cancel.)"
    )


def handle_text_message(user_key, platform, text):
    """
    Always returns a reply. A failure inside a command must not crash
    the webhook: a crash makes Telegram resend the same message, which
    could record the same expense twice.
    """
    try:
        USAGE["platform"] = platform or ""
        reply = route_text_message(user_key, platform, text)
        reply = track_product_tap(user_key, platform, text, reply)
        return for_line(reply) if platform == "LINE" else reply
    except SheetsUnavailable as e:
        print("Sheets unavailable during:", e)
        return SHEETS_UNAVAILABLE_REPLY
    except Exception as e:
        print("Unexpected error:", type(e).__name__, e)
        return UNEXPECTED_ERROR_REPLY


def handle_media_message(user_key, platform, chat_id, kind, fetch, seconds=None):
    """
    A photo or voice message. fetch() returns (bytes, mime_type); for
    photos sent together, fetch is a list of such functions (in order).
    Always returns a reply, like handle_text_message.
    """
    try:
        if not ai_reader.is_enabled():
            return failed_reply(ai_reader.AINotConfigured())

        if kind == "voice" and seconds and seconds > ai_reader.MAX_VOICE_SECONDS:
            return handle_voice(user_key, platform, b"", None, seconds, handle_text_message)

        show_working(platform, chat_id)
        USAGE["platform"] = platform or ""
        log_usage("照片" if kind == "photo" else "語音")

        if kind == "photo":
            fetches = fetch if isinstance(fetch, list) else [fetch]
            images = [get() for get in fetches[:ai_reader.MAX_PHOTOS]]
            return handle_photo(user_key, images)

        data, mime_type = fetch()

        return handle_voice(user_key, platform, data, mime_type, seconds, handle_text_message)
    except ai_reader.AIUnavailable as e:
        return failed_reply(e)
    except SheetsUnavailable as e:
        print("Sheets unavailable during:", e)
        return SHEETS_UNAVAILABLE_REPLY
    except Exception as e:
        print("Unexpected media error:", type(e).__name__, e)
        return UNEXPECTED_ERROR_REPLY


def telegram_media(message):
    """(kind, fetch, seconds) for a Telegram photo / voice, else None."""
    photos = message.get("photo")

    if photos:
        # Sizes come smallest first; the largest reads best.
        file_id = photos[-1].get("file_id")
        return "photo", lambda: (ai_reader.telegram_file(file_id), "image/jpeg"), None

    document = message.get("document") or {}

    if str(document.get("mime_type", "")).startswith("image/"):
        file_id = document.get("file_id")
        return "photo", lambda: (ai_reader.telegram_file(file_id), document["mime_type"]), None

    voice = message.get("voice") or message.get("audio")

    if voice:
        file_id = voice.get("file_id")
        mime_type = voice.get("mime_type") or "audio/ogg"
        return "voice", lambda: (ai_reader.telegram_file(file_id), mime_type), voice.get("duration")

    return None


def line_media(message):
    """(kind, fetch, seconds) for a LINE image / audio message, else None."""
    message_id = message.get("id")
    kind = message.get("type")

    if kind == "image":
        def fetch():
            data, content_type = ai_reader.line_file(message_id)
            return data, content_type if content_type.startswith("image/") else "image/jpeg"

        return "photo", fetch, None

    if kind == "audio":
        # LINE voice messages are m4a (AAC in MP4).
        seconds = (message.get("duration") or 0) / 1000
        return "voice", lambda: (ai_reader.line_file(message_id)[0], "audio/mp4"), seconds

    return None


# -------------------------
# Usage counter (4 Dec 2026): one log line per handled message with the
# command's name only ("Used: 明細 LINE"), never amounts or item names.
# Counted from the Render log to decide the next menu.
# -------------------------

USAGE_LABELS = {
    "handle_photo_cancel": "照片取消",
    "handle_photo_currency": "照片選幣別",
    "handle_other_prices": "其他價格",
    "handle_cancel": "CANCEL",
    "handle_yesdelete_expense": "YESDELETE",
    "handle_confirm_delete_trip": "CONFIRMDELETE",
    "handle_start": "START",
    "handle_help": "說明",
    "handle_photo_help": "拍照教學",
    "handle_status": "STATUS",
    "handle_days": "天數",
    "handle_rate_table": "換算表",
    "handle_rate": "RATE",
    "handle_listprice": "LISTPRICE",
    "handle_newtrip": "NEWTRIP",
    "handle_usedefault": "結束旅程",
    "handle_mytrips": "旅程",
    "handle_deletetrip": "DELETETRIP",
    "handle_spent": "SPENT",
    "handle_expense": "全部明細",
    "handle_budget": "預算",
    "handle_recent": "明細",
    "handle_deleteexpense": "DELETEEXPENSE",
    "handle_resettrip": "RESETTRIP",
    "handle_addprice": "ADDPRICE",
    "handle_updateprice": "UPDATEPRICE",
    "handle_deleteprice": "DELETEPRICE",
    "handle_twprice": "台灣價",
    "handle_receipt_details": "內容",
    "handle_undo": "取消這筆",
    "handle_record_button": "分類/改成比價",
    "handle_buy": "買了",
    "handle_trip_choice": "還在旅程?",
    "handle_home_button": "移到日常",
    "handle_currency_choice": "選幣別",
    "handle_conversion": "換算",
    "handle_compare": "比價",
    "handle_quick_record": "記帳",
    "handle_list": "期間明細",
}

USAGE = {"platform": ""}


def log_usage(label):
    print(f"Used: {label} {USAGE['platform']}".rstrip())


def counted(label, handler):
    def wrapper(*args, **kwargs):
        try:
            log_usage(label)
        except Exception:
            pass

        return handler(*args, **kwargs)

    wrapper.__name__ = getattr(handler, "__name__", label)
    return wrapper


def counted_report(user_key, period):
    log_usage(f"統計:{period}")
    return _handle_report(user_key, period)


_handle_report = handle_report
handle_report = counted_report

for _name, _label in USAGE_LABELS.items():
    if _name in globals():
        globals()[_name] = counted(_label, globals()[_name])


def route_text_message(user_key, platform, text):
    text = normalize_command_text(menu.menu_word(text or ""))

    if is_photo_cancel(text):
        return handle_photo_cancel(user_key)
    # 「PHOTO CUR GBP」 or 「GBP」「英鎊」 typed while a photo waits for its currency.
    if is_photo_currency(user_key, text):
        return handle_photo_currency(user_key, text)
    if is_other_prices(text):
        return handle_other_prices(user_key)
    if is_cancel_command(text):
        return handle_cancel(user_key)
    if is_yesdelete_command(text):
        return handle_yesdelete_expense(user_key)
    if is_confirmdelete_command(text):
        return handle_confirm_delete_trip(user_key)
    if is_start_command(text):
        return handle_start()
    if is_help_command(text):
        return handle_help()
    # 「📷 怎麼拍收據」 button of the welcome and 說明 (4 Dec 2026).
    if is_photo_help(text):
        return handle_photo_help(platform)
    if is_status_command(text):
        return handle_status(user_key)
    # 「天數 5」: trip length for 「今天還能花」 (commands/pace.py).
    if is_days_command(text):
        return handle_days(user_key, text)

    # 「換算」「匯率」「比價」 alone, 「換算 JPY」, 「RATE KRW」: conversion table.
    table = table_request(text)

    if table is not None:
        return handle_rate_table(user_key, table)
    if is_rate_command(text):
        return handle_rate(text)
    if is_listprice_command(text):
        return handle_listprice()
    if is_newtrip_command(text):
        return handle_newtrip(user_key, text)
    if is_usedefault_command(text):
        return handle_usedefault(user_key)
    if is_mytrips_command(text):
        return handle_mytrips(user_key)
    if is_deletetrip_command(text):
        return handle_deletetrip(user_key, text)
    if is_spent_command(text):
        return handle_spent(user_key, platform, text)
    # 本月明細 / 本趟明細 / 上個月明細 / 「12/1」 / EXPENSE (commands/lists.py).
    if is_list_request(text):
        return handle_list(user_key, text)
    if is_expense_command(text):
        return handle_expense(user_key)
    if is_budget_command(text):
        return handle_budget(user_key, text)
    if is_recent_command(text):
        return handle_recent(user_key, text)
    if is_deleteexpense_command(text):
        return handle_deleteexpense(user_key, text)
    if is_resettrip_command(text):
        return handle_resettrip()
    if is_addprice_command(text):
        return handle_addprice(text)
    if is_updateprice_command(text):
        return handle_updateprice(text)
    if is_deleteprice_command(text):
        return handle_deleteprice(text)
    if is_twprice_command(text):
        return handle_twprice(user_key, text)
    if taiwan_price_only(text) is not None:
        # "台灣 450" after a price check = TWPRICE 450.
        return handle_twprice(user_key, f"TWPRICE {taiwan_price_only(text)}", raw_text=text)

    # 「內容 3」: translated receipt items of RECENT #3 (before the
    # expense rule, which would record "內容 3" as an expense).
    if is_receipt_details_command(text):
        return handle_receipt_details(user_key, text)

    # Spending summaries: 今天 / 昨天 / 本週 / 本月 / 上個月 / 本趟.
    period = report_period(text)

    if period:
        return handle_report(user_key, period)

    # Buttons and the one-line flow (Phase 2).
    if is_undo_command(text):
        return handle_undo(user_key, text)
    if is_record_button(text):
        return handle_record_button(user_key, text, handle_price_compare)
    if is_buy_button(text):
        return handle_buy(user_key, platform, text)
    if is_trip_choice(text):
        return handle_trip_choice(user_key, platform, text)
    if is_home_button(text):
        return handle_home_button(user_key, platform, text)
    if is_currency_choice(user_key, text):
        return handle_currency_choice(user_key, platform, text)

    # 「SGD 500 HKD」「JPY 3000」「3000」: convert, save nothing.
    conversion = parse_conversion(text)

    if conversion is not None:
        return handle_conversion(user_key, conversion)

    compare = compare_argument(text)

    if compare is not None:
        return handle_compare(user_key, compare, handle_price_compare)

    # Anything else with an amount is an expense: "拉麵 1200".
    return handle_quick_record(user_key, platform, text)


# -------------------------
# Webhooks
# -------------------------

@app.route("/", methods=["GET"])
def home():
    return "Travel Expense Tracker webhook is running."


@app.route("/webhook", methods=["POST"])
def telegram_webhook():
    if not telegram_security.is_request_from_telegram(request.headers):
        return jsonify({"error": "Forbidden"}), 403

    update = request.get_json(silent=True) or {}

    update_id = update.get("update_id")

    if update_id is not None and already_handled(f"telegram:{update_id}"):
        return jsonify({"ok": True})

    callback = update.get("callback_query")

    if callback:
        message = callback.get("message") or {}
        chat_id = (message.get("chat") or {}).get("id")
        telegram_button_tapped(
            callback.get("id"), chat_id, message.get("message_id"),
            callback.get("data", ""), message.get("reply_markup")
        )

        if chat_id is not None:
            reply = handle_text_message(f"telegram:{chat_id}", "Telegram", callback.get("data", ""))
            send_telegram_message(chat_id, reply)

        return jsonify({"ok": True})

    message = update.get("message")
    if not message:
        return jsonify({"ok": True})

    chat_id = message["chat"]["id"]
    media = telegram_media(message)

    if media and media[0] == "photo" and message.get("media_group_id"):
        # Album: wait for the other photos, then read them as one and
        # send the reply from the background (photo_groups.py).
        user_key = f"telegram:{chat_id}"

        def finish(fetches, chat_id=chat_id, user_key=user_key):
            send_telegram_message(
                chat_id, handle_media_message(user_key, "Telegram", chat_id, "photo", fetches)
            )

        photo_groups.add(
            f"telegram:{chat_id}:{message['media_group_id']}",
            message.get("message_id", 0), media[1], None, finish
        )
        return jsonify({"ok": True})

    if media:
        kind, fetch, seconds = media
        reply = handle_media_message(f"telegram:{chat_id}", "Telegram", chat_id, kind, fetch, seconds)
    else:
        reply = handle_text_message(f"telegram:{chat_id}", "Telegram", message.get("text", ""))

    send_telegram_message(chat_id, reply)
    return jsonify({"ok": True})


@app.route("/line-webhook", methods=["POST"])
def line_webhook():
    body = request.get_data()
    signature = request.headers.get("X-Line-Signature", "")

    if not verify_line_signature(body, signature):
        return jsonify({"error": "Invalid signature"}), 403

    payload = request.get_json(silent=True) or {}

    for event in payload.get("events", []):
        if already_handled(event.get("webhookEventId")):
            continue

        user_id = event.get("source", {}).get("userId", "unknown")

        if event.get("type") == "postback" and ((event.get("postback") or {}).get("params") or {}).get("date"):
            # 📆 選日期 (LINE date picker): show that day's records.
            year, month, day = event["postback"]["params"]["date"].split("-")[:3]
            text = f"明細 {int(year)}/{int(month)}/{int(day)}"
        elif event.get("type") == "follow":
            # Someone added the bot (or unblocked it): the welcome.
            text = "START"
        elif event.get("type") == "postback":
            # A quick-reply button was tapped.
            text = (event.get("postback") or {}).get("data", "")
        elif event.get("type") == "message" and event.get("message", {}).get("type") == "text":
            text = event["message"].get("text", "")
        elif event.get("type") == "message" and line_media(event.get("message") or {}):
            kind, fetch, seconds = line_media(event["message"])
            image_set = event["message"].get("imageSet") or {}

            if kind == "photo" and (image_set.get("total") or 1) > 1:
                # Several photos picked together: read them as one when the
                # last one is in; reply with the newest reply token.
                def finish(fetches, token=event.get("replyToken"), user_id=user_id):
                    send_line_message(
                        token, handle_media_message(f"line:{user_id}", "LINE", user_id, "photo", fetches)
                    )

                photo_groups.add(
                    f"line:{user_id}:{image_set.get('id')}",
                    image_set.get("index") or 0, fetch, image_set.get("total"), finish
                )
                continue

            reply = handle_media_message(f"line:{user_id}", "LINE", user_id, kind, fetch, seconds)
            send_line_message(event.get("replyToken"), reply)
            continue
        else:
            continue

        reply = handle_text_message(f"line:{user_id}", "LINE", text)
        send_line_message(event.get("replyToken"), reply)

    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
