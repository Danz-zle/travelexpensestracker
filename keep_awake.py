"""
Keep the bot awake during the day, for free.

Render's free plan puts a service to sleep after 15 minutes without
traffic, and the first message after that waits ~50 seconds. During
AWAKE_HOURS the bot calls its own public address every 10 minutes,
which counts as traffic, so it stays awake.

Free plan budget: 750 instance hours a month for the whole Render
workspace, shared with fourd-engine-bot (awake 16:00-24:00, ~250 h).
08:00-22:00 here is about 435 hours a month. Going over 750
suspends ALL free services in the workspace until next month.

A sleeping service cannot wake itself. The first message after 08:00
(or the cron-job.org / GitHub Actions wake-up call) starts it; after
that it stays awake until about 22:10.
"""

import datetime as dt
import os
import threading
import time

import requests

TAIPEI = dt.timezone(dt.timedelta(hours=8))

# Taipei hours during which the bot keeps itself awake (08:00-22:00).
AWAKE_HOURS = set(range(8, 22))

PING_EVERY_SECONDS = 600

_started = False


def _loop(base_url):
    while True:
        time.sleep(PING_EVERY_SECONDS)

        if dt.datetime.now(TAIPEI).hour not in AWAKE_HOURS:
            continue

        try:
            requests.get(base_url + "/?keepalive", timeout=30)
        except Exception as e:
            print("keep-awake ping failed:", type(e).__name__, flush=True)


def start():
    """Start the background pinger once. Never raises."""
    global _started

    if _started:
        return

    base_url = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")

    if not base_url:
        return

    _started = True
    threading.Thread(target=_loop, args=(base_url,), daemon=True).start()
    print("keep-awake: on, 08:00-22:00 Taipei", flush=True)
