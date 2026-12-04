LAST_PENDING_ITEM = {}

LAST_RECENT_EXPENSES = {}

PENDING_EXPENSE_DELETE = {}

PENDING_TRIP_DELETE = {}

# Quick record waiting for the user to pick a currency (new trip).
PENDING_QUICK_RECORD = {}

# Last price check without a Taiwan price: {"item", "price", "currency"}.
# Replying "台灣 450" (or TWPRICE 450) saves the price and shows the verdict.
LAST_PENDING_CHECK = {}

# Expense waiting for "still on the trip?" after a long gap (Phase 2 #8):
# {"item", "amount", "currency" (typed or None), "trip_name"}.
PENDING_TRIP_CHECK = {}

# Translated receipt items waiting for the ✅ 記帳 tap on a receipt photo:
# {"item", "currency" (or None), "amount", "details", "time"}. Saved with
# the expense (column J) when the tap records that same item and amount.
PENDING_RECEIPT_DETAILS = {}

# Several price tags read from one photo: {"time", "currency", "entries"
# (numbered products with their button texts), "recorded" (numbers)}.
# 「其他價格」 shows the ones not yet recorded, for 30 minutes.
PENDING_PRODUCTS = {}

# The numbered list the user saw last (EXPENSE or 明細): {"time", "trip",
# "items": {number: expense}}. 「內容 N」 uses these numbers for 30 minutes.
LAST_SHOWN_LIST = {}

# A photo whose currency could not be told (4 Dec 2026): {"time", "data"
# (what was read), "options" (codes offered)}. The next 「PHOTO CUR GBP」
# button or a typed code / Chinese name picks it, for 30 minutes.
PENDING_PHOTO = {}
