"""
A reply with optional tap buttons.

Handlers may return a plain string (no buttons) or a Reply.
Each button is (label, data). Tapping it sends `data` back to the bot
as if the user had typed it, so every button is also a typed command.

Platform limits respected here:
- Telegram inline buttons: callback data up to 64 bytes.
- LINE quick replies: up to 13 buttons, label up to 20 characters,
  postback data up to 300 characters.
"""


class Reply:
    def __init__(self, text, buttons=None):
        self.text = text
        self.buttons = []

        for label, data in (buttons or [])[:13]:
            if len(data.encode("utf-8")) <= 64:
                self.buttons.append((label[:20], data))

    def __str__(self):
        return self.text


def as_reply(value):
    if isinstance(value, Reply):
        return value

    return Reply(str(value) if value is not None else "")


def telegram_markup(reply):
    """Inline keyboard: up to 4 buttons per row."""
    if not reply.buttons:
        return None

    rows = []
    row = []

    for label, data in reply.buttons:
        row.append({"text": label, "callback_data": data})

        if len(row) == 4:
            rows.append(row)
            row = []

    if row:
        rows.append(row)

    return {"inline_keyboard": rows}


def line_quick_reply(reply):
    if not reply.buttons:
        return None

    return {
        "items": [
            {
                "type": "action",
                "action": {
                    "type": "postback",
                    "label": label,
                    "data": data,
                    "displayText": label
                }
            }
            for label, data in reply.buttons
        ]
    }
