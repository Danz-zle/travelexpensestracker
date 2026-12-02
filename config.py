import os

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
SHEETS_WEBHOOK_URL = os.environ.get("SHEETS_WEBHOOK_URL")

LINE_CHANNEL_SECRET = os.environ.get("LINE_CHANNEL_SECRET")
LINE_CHANNEL_ACCESS_TOKEN = os.environ.get("LINE_CHANNEL_ACCESS_TOKEN")

TELEGRAM_BASE_URL = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"

# Photo and voice reading (ai_reader.py). Off until the key is set on
# Render. Free tier of the Gemini API (no card). The second model is a
# fallback when the first is retired or its free daily quota is used up.
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
GEMINI_MODELS = [
    m.strip()
    for m in os.environ.get("GEMINI_MODELS", "gemini-3.5-flash-lite,gemini-3.1-flash-lite").split(",")
    if m.strip()
]

# Voice models, tried in order. Flash-Lite first: it answers in about 1 s
# and, with the word list, heard 乖乖 right (owner's test 2 Dec 2026).
# gemini-3.8-flash was tried first on 2 Dec 12:31-12:47 and on the free
# tier it answered "503 high demand" or hung every time, so it is not used.
GEMINI_VOICE_MODELS = [
    m.strip()
    for m in os.environ.get(
        "GEMINI_VOICE_MODELS",
        "gemini-3.5-flash-lite,gemini-3.1-flash-lite"
    ).split(",")
    if m.strip()
]

# Create and show the LINE rich menu (menu.py). Picture approved by the
# owner on 1 Dec 2026 (static/line_menu.png).
LINE_RICH_MENU_ENABLED = True

SUPPORTED_CURRENCIES = {
    "TWD": ["twd", "ntd", "nt$", "nt", "台幣", "新台幣"],
    "JPY": ["jpy", "yen", "¥", "円", "日幣"],
    "USD": ["usd", "usd$", "us$", "$", "美金"],
    "EUR": ["eur", "euro", "€"],
    "KRW": ["krw", "won", "₩", "韓元"],
    "HKD": ["hkd", "hk$", "港幣"],
    "SGD": ["sgd", "s$", "新幣"],
    "MYR": ["myr", "rm", "ringgit", "馬幣"],
    "THB": ["thb", "baht", "฿", "泰銖"],
    "VND": ["vnd", "dong", "₫", "越盾"],
    "PHP": ["php", "peso", "₱", "披索"],
    "KHR": ["khr", "riel", "៛", "柬幣"],
    "CNY": ["cny", "rmb", "yuan", "renminbi", "人民幣", "人民币", "人民元"]
}
