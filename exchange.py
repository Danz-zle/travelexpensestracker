import threading
import time

import requests

BASE_URL = "https://open.er-api.com/v6/latest/"

# Seconds to wait for the exchange-rate service before giving up.
REQUEST_TIMEOUT = 8

# The free service updates its rates about once a day, so one answer per
# base currency is kept for an hour: a conversion table or several
# conversions in a row need one request, not one per line.
CACHE_SECONDS = 60 * 60

_CACHE = {}
_LOCK = threading.Lock()


def get_rates(base_currency):
    """
    All rates for one base currency: {"TWD": 0.206, "USD": 0.0067, ...}
    (how much of each currency 1 unit of the base buys).

    Returns None when the rates cannot be obtained for any reason
    (service slow, service down, bad reply, unknown currency).
    """
    base = (base_currency or "").upper()

    if not base:
        return None

    with _LOCK:
        cached = _CACHE.get(base)

        if cached and time.time() - cached[0] < CACHE_SECONDS:
            return cached[1]

    try:
        response = requests.get(BASE_URL + base, timeout=REQUEST_TIMEOUT)

        if response.status_code != 200:
            print("Exchange rate API error: HTTP", response.status_code)
            return None

        data = response.json()

        rates = data.get("rates") if isinstance(data, dict) else None

        if not isinstance(rates, dict) or not rates:
            # An unknown base currency answers {"result": "error", ...}.
            print("Exchange rate API error: no rates in reply")
            return None

        rates = {str(code).upper(): float(value) for code, value in rates.items()}

    except Exception as e:
        print("Exchange rate API error:", type(e).__name__)
        return None

    with _LOCK:
        _CACHE[base] = (time.time(), rates)

    return rates


def get_rate(from_currency, to_currency):
    """How much to_currency 1 unit of from_currency buys, or None."""
    if (from_currency or "").upper() == (to_currency or "").upper():
        return 1.0

    rates = get_rates(from_currency)

    if not rates:
        return None

    return rates.get((to_currency or "").upper())


def convert_currency(amount, from_currency, to_currency="TWD"):
    """
    Convert an amount between two currencies.

    Returns the converted amount rounded to 2 decimals.
    Returns None when the rate cannot be obtained for any reason
    (service slow, service down, bad reply, unknown currency).
    Callers already treat None as "conversion failed".
    """
    rate = get_rate(from_currency, to_currency)

    if rate is None:
        return None

    return round(amount * float(rate), 2)
