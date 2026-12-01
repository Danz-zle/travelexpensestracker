"""
Telegram webhook protection.

Telegram can attach a secret header (X-Telegram-Bot-Api-Secret-Token) to
every webhook call, so the bot can reject requests that did not come
from Telegram.

No new setting is needed: the secret is derived from TELEGRAM_BOT_TOKEN,
which only Render and Telegram know. At start-up the bot re-registers
its existing webhook address with Telegram, adding the secret.

The check is switched on only after Telegram has accepted the secret.
If registration fails, the bot keeps working exactly as before
(unprotected), so it can never lock itself out.
"""

import hashlib
import hmac
import os

import requests

from config import TELEGRAM_BASE_URL, TELEGRAM_BOT_TOKEN

SECRET_HEADER = "X-Telegram-Bot-Api-Secret-Token"

# True once Telegram has confirmed it will send the secret header.
ENFORCED = False


def derive_secret():
    if not TELEGRAM_BOT_TOKEN:
        return None

    # Telegram allows A-Z, a-z, 0-9, _ and -, up to 256 characters.
    return hmac.new(
        TELEGRAM_BOT_TOKEN.encode("utf-8"),
        b"travelexpensestracker-webhook-secret-v1",
        hashlib.sha256
    ).hexdigest()


def expected_webhook_url():
    """
    The address this service receives Telegram updates on.
    Render sets RENDER_EXTERNAL_URL automatically.
    """
    base = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")

    if not base:
        return None

    return base + "/webhook"


def register_secret_with_telegram():
    """
    Called once at start-up. Never raises.
    """
    global ENFORCED

    secret = derive_secret()
    expected_url = expected_webhook_url()

    if not secret or not expected_url:
        print("Telegram secret: not set up (missing token or service URL)")
        return

    try:
        info = requests.get(
            TELEGRAM_BASE_URL + "/getWebhookInfo",
            timeout=10
        ).json()

        if not info.get("ok"):
            print("Telegram secret: getWebhookInfo failed")
            return

        current = info.get("result", {})
        current_url = current.get("url", "")

        # Only touch the webhook if it already points at this service.
        if current_url != expected_url:
            print("Telegram secret: webhook points elsewhere, left unchanged")
            return

        params = {
            "url": current_url,
            "secret_token": secret,
            "drop_pending_updates": False
        }

        if current.get("max_connections"):
            params["max_connections"] = current["max_connections"]

        # Messages plus button taps (inline keyboard callbacks).
        allowed = set(current.get("allowed_updates") or [])
        params["allowed_updates"] = sorted(allowed | {"message", "callback_query"})

        result = requests.post(
            TELEGRAM_BASE_URL + "/setWebhook",
            json=params,
            timeout=10
        ).json()

        if result.get("ok"):
            ENFORCED = True
            print("Telegram secret: registered, check is ON")
        else:
            print("Telegram secret: setWebhook refused, check stays OFF")

    except Exception as e:
        # Print only the error type: the request URL contains the bot token.
        print("Telegram secret: error", type(e).__name__, "- check stays OFF")


def is_request_from_telegram(headers):
    if not ENFORCED:
        return True

    secret = derive_secret()
    received = headers.get(SECRET_HEADER, "")

    return bool(secret) and hmac.compare_digest(received, secret)
