"""
Keep the bot awake during the day, for free.

Render's free plan puts a service to sleep after 15 minutes without
traffic, and the first message after that waits ~50 seconds. During
AWAKE_HOURS the bot calls its own public address every 10 minutes,
which counts as traffic, so it stays awake.

Free plan budget: 750 instance hours a month for the whole Render
workspace. fourd-engine-bot stays awake 07:00-01:00 (~560 h), leaving
~190 h. This bot uses two meal-time windows, 11:00-14:00 and
18:00-20:00 Taipei (12:00-15:00 and 19:00-21:00 in Japan/Korea):
about 155 h a month. Going over 750 suspends ALL free services in the
workspace until next month, so do not widen these windows without
checking the Render billing page first.

A sleeping service cannot wake itself. cron-job.org ("Travel bot
keep-awake") calls the bot every 10 minutes in the same windows; this
self-ping is the backup. Outside the windows the bot still answers,
after a ~50 s wake-up.
"""

import datetime as dt
import os
import threading
import time

import requests

TAIPEI = dt.timezone(dt.timedelta(hours=8))

# Taipei hours during which the bot keeps itself awake:
# 11:00-14:00 and 18:00-20:00.
AWAKE_HOURS = {11, 12, 13, 18, 19}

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
    print("keep-awake: on, 11:00-14:00 and 18:00-20:00 Taipei", flush=True)
