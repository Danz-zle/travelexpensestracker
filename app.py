import hmac
import base64
import hashlib
import requests
from flask import Flask, request, jsonify

from command_aliases import normalize_command_text
from config import LINE_CHANNEL_ACCESS_TOKEN, LINE_CHANNEL_SECRET, TELEGRAM_BASE_URL
from sheets_api import SheetsUnavailable
import telegram_security
import keep_awake

from commands.utility import *
from commands.shopping import *
from commands.trips import *
from commands.expenses import *

app = Flask(__name__)

# Ask Telegram to sign its webhook calls. Never raises; if it fails,
# the webhook keeps working without the check.
telegram_security.register_secret_with_telegram()

# Stay awake 08:00-23:00 Taipei on Render's free plan (see keep_awake.py).
keep_awake.start()

SHEETS_UNAVAILABLE_REPLY = (
    "⚠️ Google Sheets is not responding / 暫時無法連線 Google Sheets\n\n"
    "Your data could not be read, so nothing was changed.\n"
    "無法讀取資料，這次沒有做任何變更。\n\n"
    "Please try again in a minute.\n"
    "請一分鐘後再試。"
)

UNEXPECTED_ERROR_REPLY = (
    "❌ Something went wrong / 發生錯誤\n\n"
    "Please check with RECENT whether your last action was saved before sending it again.\n"
    "重傳之前，請先用 RECENT 確認上一個動作是否已儲存。"
)


def send_telegram_message(chat_id, text):
    try:
        requests.post(
            TELEGRAM_BASE_URL + "/sendMessage",
            data={"chat_id": chat_id, "text": text},
            timeout=10
        )
    except Exception as e:
        print("Telegram send error:", type(e).__name__)


def send_line_message(reply_token, text):
    try:
        requests.post(
            "https://api.line.me/v2/bot/message/reply",
            headers={"Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}", "Content-Type": "application/json"},
            json={"replyToken": reply_token, "messages": [{"type": "text", "text": text}]},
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


def handle_cancel(user_key):
    return (
        handle_cancel_expense_delete(user_key)
        or handle_cancel_trip_delete(user_key)
        or "Nothing to cancel.\n目前沒有等待取消的操作。"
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
    text = normalize_command_text(text or "")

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

    return handle_price_compare(user_key, text) or handle_help()


@app.route("/", methods=["GET"])
def home():
    return "Travel Expense Tracker webhook is running."


@app.route("/webhook", methods=["POST"])
def telegram_webhook():
    if not telegram_security.is_request_from_telegram(request.headers):
        return jsonify({"error": "Forbidden"}), 403

    update = request.get_json(silent=True) or {}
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
        if event.get("type") != "message":
            continue
        message = event.get("message", {})
        if message.get("type") != "text":
            continue

        user_id = event.get("source", {}).get("userId", "unknown")
        reply = handle_text_message(f"line:{user_id}", "LINE", message.get("text", ""))
        send_line_message(event.get("replyToken"), reply)

    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=10000)
