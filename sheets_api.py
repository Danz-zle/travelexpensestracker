import requests

from config import SHEETS_WEBHOOK_URL


class SheetsUnavailable(Exception):
    """
    Raised when Google Sheets cannot be read.

    A failed read must never look like "no data" (zero expenses,
    no budget, empty price list) or like "Default" bucket.
    app.py catches this and tells the user to try again.
    """
    pass


def call_sheets_api(data):
    """
    Send one action to the Apps Script web app.

    Returns the JSON reply as a dict, or None when the call failed
    for any reason (no URL, network error, timeout, HTTP error,
    Apps Script crash page, reply that is not JSON).
    """
    if not SHEETS_WEBHOOK_URL:
        print("Google Sheets API error: SHEETS_WEBHOOK_URL is not set")
        return None

    try:
        response = requests.post(
            SHEETS_WEBHOOK_URL,
            json=data,
            timeout=10
        )

        if response.status_code != 200:
            print(
                "Google Sheets API error:",
                data.get("action"),
                "HTTP",
                response.status_code
            )
            return None

        result = response.json()

        if not isinstance(result, dict):
            print("Google Sheets API error:", data.get("action"), "reply is not an object")
            return None

        return result

    except Exception as e:
        # Print only the error type, so the endpoint URL never reaches the logs.
        print("Google Sheets API error:", data.get("action"), type(e).__name__)
        return None


def is_success(result):
    return isinstance(result, dict) and result.get("success") is True


def read_or_raise(data):
    """
    For reads: return the reply, or raise SheetsUnavailable.
    """
    result = call_sheets_api(data)

    if result is None:
        raise SheetsUnavailable(data.get("action"))

    return result


def read_success_or_raise(data):
    """
    For reads whose reply carries success: true.
    """
    result = read_or_raise(data)

    if not is_success(result):
        raise SheetsUnavailable(data.get("action"))

    return result


# -------------------------
# Taiwan Price DB
# -------------------------

def find_taiwan_price_from_sheet(item_name):
    """
    Returns (taiwan_price, matched_item) when found,
    (None, None) when the item is genuinely not in the database.
    Raises SheetsUnavailable when the lookup itself failed.

    The Apps Script matches loosely (either name may contain the
    other), so matched_item is returned for the reply to show.
    """
    result = read_or_raise({
        "action": "find_price",
        "item": item_name
    })

    if result.get("found") is True:
        try:
            return float(result.get("taiwan_price")), result.get("item", "")
        except (TypeError, ValueError):
            raise SheetsUnavailable("find_price: bad price")

    if result.get("found") is False:
        return None, None

    raise SheetsUnavailable("find_price: unexpected reply")


def list_taiwan_prices_from_sheet():
    result = read_success_or_raise({
        "action": "list_prices"
    })

    return result.get("items", [])


def upsert_taiwan_price_in_sheet(item_name, taiwan_price):
    """
    Add the item, or change its price if it already exists.
    Uses the Apps Script update_price action, which never creates
    a duplicate row.

    Returns (ok, updated_existing).
    """
    result = call_sheets_api({
        "action": "update_price",
        "item": item_name.lower().strip(),
        "taiwan_price": taiwan_price
    })

    if not is_success(result):
        return False, False

    return True, result.get("updated_existing") is True


def delete_taiwan_price_from_sheet(item_name):
    """
    Returns the number of rows deleted (0 = not found),
    or None when the call failed.
    """
    result = call_sheets_api({
        "action": "delete_price",
        "item": item_name.lower().strip()
    })

    if not is_success(result):
        return None

    try:
        return int(result.get("deleted_count", 0))
    except (TypeError, ValueError):
        return None


def log_price_check_to_sheet(result, raw_message):
    if "error" in result:
        return False

    reply = call_sheets_api({
        "action": "log",
        "item": result["item"],
        "currency": result["currency"],
        "original_price": result["original_price"],
        "converted_twd": result["converted_twd"],
        "taiwan_price": result["taiwan_price"],
        "difference_percent": result["difference_percent"],
        "decision": result["decision"],
        "raw_message": raw_message
    })

    return is_success(reply)


# -------------------------
# Trips / Buckets
# -------------------------

def get_active_trip(user_key):
    """
    Raises SheetsUnavailable on failure, instead of silently
    returning "Default" (which filed trip expenses under Daily).
    """
    result = read_success_or_raise({
        "action": "get_active_trip",
        "user_key": user_key
    })

    trip_name = result.get("trip_name")

    if trip_name is None or str(trip_name).strip() == "":
        return "Default"

    return trip_name


def set_active_trip(user_key, trip_name):
    """
    Returns True only when Google Sheets confirmed the change.
    """
    result = call_sheets_api({
        "action": "set_active_trip",
        "user_key": user_key,
        "trip_name": trip_name
    })

    return is_success(result)


def list_trips(user_key):
    result = read_success_or_raise({
        "action": "list_trips",
        "user_key": user_key
    })

    return result.get("trips", [])


def delete_trips(user_key, trip_names):
    return call_sheets_api({
        "action": "delete_trips",
        "user_key": user_key,
        "trip_names": trip_names
    })


# -------------------------
# Expenses
# -------------------------

def log_expense(user_key, trip_name, platform, item, currency, original_price, converted_twd, category=""):
    """
    Returns True only when Google Sheets confirmed the row was saved.
    category is saved in column I by Apps Script versions that support
    it; older versions ignore the field.
    """
    return is_success(log_expense_result(
        user_key, trip_name, platform, item, currency, original_price, converted_twd, category
    ))


def log_expense_result(user_key, trip_name, platform, item, currency, original_price,
                       converted_twd, category="", details=""):
    """
    Like log_expense, but returns Apps Script's answer (or None).
    details (translated receipt items) is saved in column J by Apps Script
    Version 10, which answers "details_saved": true; older versions ignore it.
    """
    data = {
        "action": "log_expense",
        "user_key": user_key,
        "trip_name": trip_name,
        "platform": platform,
        "item": item,
        "currency": currency,
        "original_price": original_price,
        "converted_twd": converted_twd,
        "category": category
    }

    if details:
        data["details"] = details

    return call_sheets_api(data)


def set_expense_category(user_key, expense, category):
    """
    Change the category of one saved expense. The Apps Script checks the
    row still holds the same expense (user, timestamp, item) before
    writing. Returns True only when it confirms. An Apps Script without
    the set_category action answers success: false.
    """
    result = call_sheets_api({
        "action": "set_category",
        "user_key": user_key,
        "row_number": expense.get("row_number"),
        "timestamp": expense.get("timestamp"),
        "item": expense.get("item"),
        "category": category
    })

    return is_success(result)


def list_expenses(user_key, trip_name):
    result = read_success_or_raise({
        "action": "list_expenses",
        "user_key": user_key,
        "trip_name": trip_name
    })

    return result.get("expenses", [])


def recent_expenses(user_key, trip_name, limit=10):
    result = read_success_or_raise({
        "action": "recent_expenses",
        "user_key": user_key,
        "trip_name": trip_name,
        "limit": limit
    })

    return result.get("expenses", [])


def delete_expense(user_key, row_number):
    return call_sheets_api({
        "action": "delete_expense",
        "user_key": user_key,
        "row_number": row_number
    })


def to_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def calculate_total_expenses(user_key, trip_name):
    expenses = list_expenses(user_key, trip_name)
    total = 0

    for expense in expenses:
        total += to_number(expense.get("converted_twd", 0))

    return total, expenses


def trip_totals(user_key):
    """
    Every trip's expense total and budget for one user, in ONE Apps Script
    call (action trip_totals, Apps Script Version 9). Used by MYTRIPS.

    Returns (totals, budgets): {trip_name: total_twd}, {trip_name: budget}.
    Returns None when the deployed Apps Script does not know the action yet,
    so the caller can fall back to one list_expenses + get_budget per trip.
    Raises SheetsUnavailable when the call fails.

    Do not replace this with parallel calls: several Apps Script calls at
    once slow it down past the 10 s timeout (seen 2 Dec 2026).
    """
    result = call_sheets_api({
        "action": "trip_totals",
        "user_key": user_key
    })

    if result is None:
        raise SheetsUnavailable("trip_totals")

    if result.get("success") is not True:
        if result.get("error") == "Unknown action":
            return None

        raise SheetsUnavailable("trip_totals")

    totals = {
        str(name): to_number(value)
        for name, value in (result.get("totals") or {}).items()
    }

    budgets = {}

    for name, value in (result.get("budgets") or {}).items():
        try:
            budgets[str(name)] = float(value)
        except (TypeError, ValueError):
            raise SheetsUnavailable("trip_totals: bad budget")

    return totals, budgets


# -------------------------
# Budget
# -------------------------

def set_budget(user_key, trip_name, budget_twd, days=None):
    """
    Returns True only when Google Sheets confirmed the budget was saved.
    days (trip length) is stored by Apps Script Version 11 and later;
    older versions ignore it, so callers check it with get_budget_info.
    """
    payload = {
        "action": "set_budget",
        "user_key": user_key,
        "trip_name": trip_name,
        "budget_twd": budget_twd
    }

    if days:
        payload["days"] = int(days)

    result = call_sheets_api(payload)

    return is_success(result)


def get_budget_info(user_key, trip_name):
    """
    (budget, days): budget is None when no budget is set; days is None
    when the trip length was never set (or Apps Script is older than
    Version 11). Raises SheetsUnavailable when the lookup failed.
    """
    result = read_success_or_raise({
        "action": "get_budget",
        "user_key": user_key,
        "trip_name": trip_name
    })

    if result.get("found") is not True:
        return None, None

    try:
        budget = float(result.get("budget_twd"))
    except (TypeError, ValueError):
        raise SheetsUnavailable("get_budget: bad budget")

    try:
        days = int(float(result.get("days")))
    except (TypeError, ValueError):
        days = None

    if days is not None and not 1 <= days <= 99:
        days = None

    return budget, days


def get_budget(user_key, trip_name):
    """
    Returns the budget, or None when no budget is set.
    Raises SheetsUnavailable when the lookup failed.
    """
    return get_budget_info(user_key, trip_name)[0]
