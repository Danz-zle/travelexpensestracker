"""
Photos sent together are read as one (2 Dec 2026).

- Telegram sends an album as separate messages with the same
  media_group_id and does not say how many there are: wait until no new
  photo has come for GROUP_WAIT_SECONDS, then read them all.
- LINE sends photos picked together as separate image events with
  imageSet {id, index, total}: read them as soon as the last one is in
  (or after the same wait if one never arrives).

The reading happens in one Gemini request (ai_reader.read_photo with
several images), so a long receipt in 3 photos gives one reply with one
total. Kept in memory: if the server restarts in between, the photos
are lost and the user sends them again.
"""

import threading

GROUP_WAIT_SECONDS = 2.5

_lock = threading.Lock()
GROUPS = {}


def add(key, order, fetch, total, finish):
    """
    key:    the group id (per user)
    order:  position of this photo in the group
    fetch:  function returning (bytes, mime_type) for this photo
    total:  number of photos in the group if known (LINE), else None
    finish: function(list of fetch functions in order); the newest one is
            used, so LINE replies with the newest reply token
    """
    with _lock:
        group = GROUPS.setdefault(key, {"photos": {}, "timer": None})
        group["photos"][order] = fetch
        group["finish"] = finish

        if group["timer"]:
            group["timer"].cancel()

        complete = bool(total) and len(group["photos"]) >= total

        if not complete:
            timer = threading.Timer(GROUP_WAIT_SECONDS, _run, args=(key,))
            timer.daemon = True
            group["timer"] = timer
            timer.start()
            return

    # Last photo of a LINE set: read now, inside this webhook request.
    _run(key)


def _run(key):
    with _lock:
        group = GROUPS.pop(key, None)

    if not group:
        return

    fetches = [group["photos"][order] for order in sorted(group["photos"])]

    try:
        group["finish"](fetches)
    except Exception as e:
        print("Photo group error:", type(e).__name__, flush=True)
