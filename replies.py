"""
A reply with optional tap buttons.

Handlers may return a plain string (no buttons) or a Reply.
Each button is (label, data):
- Normal buttons: tapping sends `data` back to the bot as if the user
  had typed it, so every button is also a typed command.
- Link buttons: when `data` starts with https:// the button opens that
  web page instead (Telegram url button, LINE uri action).

Platform limits respected here:
- Telegram inline buttons: callback data up to 64 bytes.
- LINE quick replies: up to 13 buttons, label up to 20 characters,
  postback data up to 300 characters, links up to 1000 characters.
- LINE for PC does not show quick replies at all (LINE limitation).
"""

MAX_DATA_BYTES = 64
MAX_URL_CHARS = 1000

# A button with this data opens LINE's own calendar (datetime picker,
# mode date). The chosen date comes back in the postback event and the
# LINE webhook turns it into 「明細 2026/12/1」. Telegram has no built-in
# date picker for bots, so it never shows this button. (4 Dec 2026)
DATE_PICKER = "DATEPICK"
DATE_PICKER_BUTTON = ("📆 選日期", DATE_PICKER)


def is_link(data):
    return str(data).startswith("https://")


def taipei_today():
    import datetime as dt
    return dt.datetime.now(dt.timezone(dt.timedelta(hours=8))).date()


class Reply:
    """text + optional buttons + optional picture.

    image: (full_url, preview_url) of a JPEG served by the bot itself
    (static/). The picture is sent BEFORE the text: Telegram sendPhoto,
    LINE image message in the same reply. Used by the welcome and 說明
    for the 「30 秒上手」 picture (4 Dec 2026)."""

    def __init__(self, text, buttons=None, image=None):
        self.text = text
        self.buttons = []
        self.image = image

        for label, data in (buttons or [])[:13]:
            if is_link(data):
                if len(data) <= MAX_URL_CHARS:
                    self.buttons.append((label[:20], data))
            elif len(data.encode("utf-8")) <= MAX_DATA_BYTES:
                self.buttons.append((label[:20], data))

    def __str__(self):
        return self.text


def as_reply(value):
    if isinstance(value, Reply):
        return value

    return Reply(str(value) if value is not None else "")


def telegram_markup(reply):
    """Inline keyboard: up to 4 buttons per row."""
    if not [b for b in reply.buttons if b[1] != DATE_PICKER]:
        return None

    rows = []
    row = []

    for label, data in reply.buttons:
        if data == DATE_PICKER:
            continue

        if is_link(data):
            row.append({"text": label, "url": data})
        else:
            row.append({"text": label, "callback_data": data})

        if len(row) == 4:
            rows.append(row)
            row = []

    if row:
        rows.append(row)

    return {"inline_keyboard": rows}


def line_action(label, data):
    if data == DATE_PICKER:
        today = taipei_today().isoformat()
        return {"type": "datetimepicker", "label": label, "data": DATE_PICKER,
                "mode": "date", "initial": today, "max": today}

    if is_link(data):
        return {"type": "uri", "label": label, "uri": data}

    return {
        "type": "postback",
        "label": label,
        "data": data,
        "displayText": label
    }


def line_quick_reply(reply):
    if not reply.buttons:
        return None

    return {
        "items": [
            {"type": "action", "action": line_action(label, data)}
            for label, data in reply.buttons
        ]
    }
