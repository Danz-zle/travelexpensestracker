"""
Permanent menus, so users never need to remember a command.

- Telegram: a keyboard with six buttons that stays in place of the
  normal keyboard (sent with every reply that has no inline buttons),
  and the "/" command list (setMyCommands).
- LINE: a rich menu (a picture with six tap areas) at the bottom of the
  chat, created once through the Messaging API. Switched on by
  LINE_RICH_MENU_ENABLED in config.py.

Every menu button sends a plain word the bot already understands.
"""

import os
import threading

import requests

from config import (
    LINE_CHANNEL_ACCESS_TOKEN,
    LINE_RICH_MENU_ENABLED,
    TELEGRAM_BASE_URL,
    TELEGRAM_BOT_TOKEN
)

# (button label, what it sends). Same order as the LINE picture:
# top row left to right, then bottom row.
# Version 2 (2 Dec 2026, owner approved the layout): the three report
# buttons became one 📊 統計 (today, with buttons for the other periods).
# 3 Dec 2026: 🔍 比價 became 💱 換算・比價 (conversion table + how to
# compare). The LINE picture keeps the old label until the owner approves
# a new one; its area sends 比價, which shows the same reply.
MENU = [
    ("📊 統計", "統計"),
    ("🧾 明細", "明細"),
    ("🧳 旅程", "旅程"),
    ("💱 換算・比價", "換算"),
    ("💰 預算", "預算"),
    ("📖 說明", "說明"),
]

# Labels of the first menu (still on screen for some users until their
# chat refreshes): keep them working.
OLD_MENU_LABELS = {
    "🔍 比價": "比價",
    "📊 今天": "今天",
    "🧳 本趟": "本趟",
    "📅 本月": "本月",
    "🧾 最近": "最近",
}

# Telegram "/" commands -> the word they stand for.
SLASH_COMMANDS = {
    "/stats": ("統計", "花費統計（今天）"),
    "/details": ("明細", "最近明細"),
    "/trips": ("旅程", "我的旅程"),
    "/budget": ("預算", "預算"),
    "/convert": ("換算", "換算・比價"),
    "/today": ("今天", "今天花費"),
    "/trip": ("本趟", "本趟合計"),
    "/month": ("本月", "本月花費"),
    "/help": ("說明", "使用說明"),
}

# Old slash commands that still work but are no longer listed.
OLD_SLASH_COMMANDS = {"/recent": "最近"}

# Words that open existing commands.
WORD_ALIASES = {
    "統計": "今天",
    "统计": "今天",
    "旅程": "MYTRIPS",
    "預算": "BUDGET",
    "预算": "BUDGET",
    "明細": "RECENT",
    "明细": "RECENT",
    "全部明細": "EXPENSE",
    "最近": "RECENT",
    "說明": "HELP",
    "说明": "HELP",
    "選單": "HELP",
    "menu": "HELP",
}


def menu_word(text):
    """
    Turn a menu button label or slash command into the plain word.
    "📊 今天" -> "今天", "/today" -> "今天", "/today@my_bot" -> "今天",
    "最近" -> "RECENT". Anything else is returned unchanged.
    """
    stripped = (text or "").strip()

    for label, word in MENU:
        if stripped == label:
            stripped = word
            break

    stripped = OLD_MENU_LABELS.get(stripped, stripped)

    command = stripped.split("@", 1)[0].lower()

    if command in SLASH_COMMANDS:
        stripped = SLASH_COMMANDS[command][0]
    elif command in OLD_SLASH_COMMANDS:
        stripped = OLD_SLASH_COMMANDS[command]

    return WORD_ALIASES.get(stripped.lower(), WORD_ALIASES.get(stripped, stripped))


# -------------------------
# Telegram
# -------------------------

def telegram_keyboard():
    labels = [label for label, _ in MENU]

    return {
        "keyboard": [
            [{"text": label} for label in labels[:3]],
            [{"text": label} for label in labels[3:]],
        ],
        "resize_keyboard": True,
        "is_persistent": True,
        "input_field_placeholder": "記帳：拉麵 1200",
    }


def register_telegram_commands():
    """Set the "/" command list. Never raises."""
    if not TELEGRAM_BOT_TOKEN:
        return

    try:
        result = requests.post(
            TELEGRAM_BASE_URL + "/setMyCommands",
            json={
                "commands": [
                    {"command": cmd.lstrip("/"), "description": desc}
                    for cmd, (_, desc) in SLASH_COMMANDS.items()
                ]
            },
            timeout=10
        ).json()

        print("Telegram commands:", "set" if result.get("ok") else "not set", flush=True)

    except Exception as e:
        print("Telegram commands: error", type(e).__name__, flush=True)


# -------------------------
# LINE rich menu
# -------------------------

# A new name makes the bot create the new menu and make it the default
# on the next start; the old "travel-menu-v1" stays unused in the account.
RICH_MENU_NAME = "travel-menu-v2"
LINE_API = "https://api.line.me/v2/bot"
LINE_DATA_API = "https://api-data.line.me/v2/bot"
IMAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "line_menu_v2.jpg")


def rich_menu_definition():
    width, height = 2500, 843
    col_edges = [0, 833, 1666, 2500]
    row_edges = [0, 421, 843]
    areas = []

    for index, (label, word) in enumerate(MENU):
        col, row = index % 3, index // 3
        areas.append({
            "bounds": {
                "x": col_edges[col],
                "y": row_edges[row],
                "width": col_edges[col + 1] - col_edges[col],
                "height": row_edges[row + 1] - row_edges[row],
            },
            "action": {"type": "message", "label": word, "text": word},
        })

    return {
        "size": {"width": width, "height": height},
        "selected": True,
        "name": RICH_MENU_NAME,
        "chatBarText": "選單 Menu",
        "areas": areas,
    }


def _line_headers(content_type="application/json"):
    return {
        "Authorization": f"Bearer {LINE_CHANNEL_ACCESS_TOKEN}",
        "Content-Type": content_type,
    }


def setup_line_rich_menu():
    """
    Create the rich menu once and make it the default for all users.
    Safe to run on every start: an existing menu with the same name is
    reused. Never raises; prints only outcomes, never tokens.
    """
    if not (LINE_RICH_MENU_ENABLED and LINE_CHANNEL_ACCESS_TOKEN):
        return

    try:
        listing = requests.get(f"{LINE_API}/richmenu/list", headers=_line_headers(), timeout=10)

        if listing.status_code != 200:
            print("LINE menu: list failed, HTTP", listing.status_code, flush=True)
            return

        menu_id = None

        for menu in listing.json().get("richmenus", []):
            if menu.get("name") == RICH_MENU_NAME:
                menu_id = menu.get("richMenuId")
                break

        if not menu_id:
            created = requests.post(
                f"{LINE_API}/richmenu",
                headers=_line_headers(),
                json=rich_menu_definition(),
                timeout=10
            )

            if created.status_code != 200:
                print("LINE menu: create failed, HTTP", created.status_code, flush=True)
                return

            menu_id = created.json().get("richMenuId")

            with open(IMAGE_PATH, "rb") as image:
                uploaded = requests.post(
                    f"{LINE_DATA_API}/richmenu/{menu_id}/content",
                    headers=_line_headers("image/jpeg" if IMAGE_PATH.endswith(".jpg") else "image/png"),
                    data=image.read(),
                    timeout=20
                )

            if uploaded.status_code != 200:
                # A menu without a picture cannot be shown; remove it.
                requests.delete(f"{LINE_API}/richmenu/{menu_id}", headers=_line_headers(), timeout=10)
                print("LINE menu: image upload failed, HTTP", uploaded.status_code, flush=True)
                return

            print("LINE menu: created", flush=True)

        current = requests.get(f"{LINE_API}/user/all/richmenu", headers=_line_headers(), timeout=10)
        current_id = current.json().get("richMenuId") if current.status_code == 200 else None

        if current_id == menu_id:
            print("LINE menu: already the default", flush=True)
            return

        made_default = requests.post(
            f"{LINE_API}/user/all/richmenu/{menu_id}",
            headers=_line_headers(),
            timeout=10
        )

        if made_default.status_code == 200:
            print("LINE menu: set as default", flush=True)
        else:
            print("LINE menu: set default failed, HTTP", made_default.status_code, flush=True)

    except Exception as e:
        print("LINE menu: error", type(e).__name__, flush=True)


def start():
    """Register menus in the background so start-up is not delayed."""
    def run():
        register_telegram_commands()
        setup_line_rich_menu()

    threading.Thread(target=run, daemon=True).start()
