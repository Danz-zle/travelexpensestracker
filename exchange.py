import requests

BASE_URL = "https://open.er-api.com/v6/latest/"

# Seconds to wait for the exchange-rate service before giving up.
REQUEST_TIMEOUT = 8


def convert_currency(amount, from_currency, to_currency="TWD"):
    """
    Convert an amount between two currencies.

    Returns the converted amount rounded to 2 decimals.
    Returns None when the rate cannot be obtained for any reason
    (service slow, service down, bad reply, unknown currency).
    Callers already treat None as "conversion failed".
    """
    url = BASE_URL + from_currency.upper()

    try:
        response = requests.get(url, timeout=REQUEST_TIMEOUT)

        if response.status_code != 200:
            print("Exchange rate API error: HTTP", response.status_code)
            return None

        data = response.json()

        rates = data.get("rates") if isinstance(data, dict) else None

        if not isinstance(rates, dict):
            print("Exchange rate API error: no rates in reply")
            return None

        rate = rates.get(to_currency.upper())

        if rate is None:
            return None

        return round(amount * float(rate), 2)

    except Exception as e:
        print("Exchange rate API error:", type(e).__name__)
        return None
