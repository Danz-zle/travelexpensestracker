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
import keep_awake
import menu

from commands.utility import *
from commands.shopping import *
from commands.trips import *
from commands.expenses import *
from commands.reports import handle_report, report_period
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
    "無法讀取資料，這次沒有做任何變更。請一分鐘後再試。\n"
    "(Google Sheets is not responding. Nothing was changed.)"
)

UNEXPECTED_ERROR_REPLY = (
    "❌ 發生錯誤\n"
    "重傳之前，請先用 RECENT 確認上一個動作是否已儲存。\n"
    "(Something went wrong. Check RECENT before sending again.)"
)


# -------------------------
# Sending
# -------------------------

def send_telegram_message(chat_id, reply):
    reply = as_reply(reply)
    payload = {"chat_id": chat_id, "text": reply.text}

    # A message can carry either inline buttons or the menu keyboard.
    # The menu keyboard stays on screen once sent, so it only needs to
    # ride along with replies that have no inline buttons.
    payload["reply_markup"] = telegram_markup(reply) or menu.telegram_keyboard()

    try:
        requests.post(TELEGRAM_BASE_URL + "/sendMessage", json=payload, timeout=10)
    except Exception as e:
        print("Telegram send error:", type(e).__name__)


def telegram_button_tapped(callback_id, chat_id, message_id):
    """Stop the spinner on the button and remove the buttons, so each
    button can only be used once."""
    try:
        requests.post(
            TELEGRAM_BASE_URL + "/answerCallbackQuery",
            json={"callback_query_id": callback_id},
            timeout=10
        )

        if chat_id and message_id:
            requests.post(
                TELEGRAM_BASE_URL + "/editMessageReplyMarkup",
                json={"chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}},
                timeout=10
            )
    except Exception as e:
        print("Telegram callback error:", type(e).__name__)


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
            json={"replyToken": reply_token, "messages": [message]},
            timeout=10
        )
    except Exception as e:
        print("LINE send error:", type(e).__name__)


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
        return route_text_message(user_key, platform, text)
    except SheetsUnavailable as e:
        print("Sheets unavailable during:", e)
        return SHEETS_UNAVAILABLE_REPLY
    except Exception as e:
        print("Unexpected error:", type(e).__name__, e)
        return UNEXPECTED_ERROR_REPLY


def route_text_message(user_key, platform, text):
    text = normalize_command_text(menu.menu_word(text or ""))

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
    if is_status_command(text):
        return handle_status(user_key)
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
        telegram_button_tapped(callback.get("id"), chat_id, message.get("message_id"))

        if chat_id is not None:
            reply = handle_text_message(f"telegram:{chat_id}", "Telegram", callback.get("data", ""))
            send_telegram_message(chat_id, reply)

        return jsonify({"ok": True})

    message = update.get("message")
    if not message:
        return jsonify({"ok": True})

    chat_id = message["chat"]["id"]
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

        if event.get("type") == "postback":
            # A quick-reply button was tapped.
            text = (event.get("postback") or {}).get("data", "")
        elif event.get("type") == "message" and event.get("message", {}).get("type") == "text":
            text = event["message"].get("text", "")
        else:
            continue

        reply = handle_text_message(f"line:{user_id}", "LINE", text)
        send_line_message(event.get("replyToken"), reply)

    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
