# Travel Expense Tracker

## Project Overview

A chat bot on **Telegram** and **LINE** for Taiwan-based travellers. It is a personal tool for now (not a public product). Replies are in Traditional Chinese; command names may be English.

### Module A – Smart Shopping (比價 and 換算)

* Compare an overseas price with the Taiwan price: card price (+1.5% overseas fee), estimated tourist tax refund (Japan, Korea, Thailand), verdict 划算 / 價差不大 / 不划算
* Taiwan price typed in the shop (「比價 手帕 JPY 3000 台灣 450」) or found with the 🔎 查台灣價 (BigGo) button; saved for next time
* 🛒 買了 records the item as an expense
* Currency converter, any currency to any (「SGD 500 HKD」), with NT$ and card price; 換算 tables with 12 currency buttons

### Module B – Expense Tracking (記帳)

* Type 「拉麵 1200」 to record; several lines = several records; voice messages and receipt / price-tag photos (Google Gemini, free tier) with Chinese translation of receipt lines
* Any currency (JPY, GBP, 英鎊, £ …); trips remember their currency; a photo with no clear currency asks
* Categories, one-tap undo, 🏠 移到日常, trip end with summary
* 日常 (daily life) works by month; trips count everything in the trip
* Budgets: 日常 = monthly budget, trip = budget + days; 「今天還能花」 in 📊 統計 and 💰 預算
* 📊 統計: 今天 / 昨天 / 本週 / 本月 / 上個月 / 本趟 with category split
* 🧾 明細: last 10 records; 📅 本月明細 / 本趟明細 / 上個月明細 grouped by day; one day by typing 「12/1」 or the LINE 📆 選日期 calendar

---

# Architecture

| Part | What |
|---|---|
| Chat apps | Telegram bot (@travel_expense_helper_bot), LINE Official Account (Messaging API) |
| Backend | Python Flask on Render (free plan), gunicorn, one worker |
| Data | Google Sheets, reached only through a Google Apps Script web app (sheets_api.py) |
| Exchange rates | open.er-api.com (daily mid-market rates, cached 1 hour) |
| Photos and voice | Google Gemini API, free tier (ai_reader.py) |
| Deploys | Every commit to `main` on GitHub deploys to Render automatically |
| Keep-awake | cron-job.org + keep_awake.py self-ping + GitHub Actions backup: awake 11:00–14:00 and 18:00–20:00 Taipei; outside those hours the first message takes about 50 s |

## Traffic Flow

1. A user sends a message, photo or voice message on Telegram or LINE.
2. The platform calls the webhook on Render: `/webhook` (Telegram, checked with a secret token) or `/line-webhook` (LINE, checked with the `X-Line-Signature` HMAC). Anything else gets HTTP 403.
3. `app.py` skips events it has already handled (`SEEN_EVENTS`, for re-sent messages).
4. Photos and voice: `photo_groups.py` collects photos sent together, `ai_reader.py` downloads them and asks Gemini, and `commands/media.py` builds the draft. Nothing is saved until a button is tapped; a voice message is then handled like typed text.
5. Text and button taps: `menu.py` and `command_aliases.py` turn menu labels and aliases into plain words; `app.route_text_message` picks the handler in this order: commands, lists and reports, buttons, 換算, 比價, and finally 記帳 (any message with an amount).
6. Handlers read and write Google Sheets through `sheets_api.py` (JSON POST to the Apps Script, one call at a time) and convert money with `exchange.py`.
7. `replies.py` turns the answer into Telegram inline buttons or LINE quick replies (LINE also gets the 📆 選日期 date picker), and Flask sends it back.

Temporary choices (pending photo, currency question, price list, delete confirmation …) are kept in memory (`state.py`) for up to 30 minutes and are lost when the server restarts; the bot then asks again. Every saved record is in Google Sheets.

## Architecture Diagram

```mermaid
flowchart TD
    user["User on Telegram or LINE"]
    hooks["Webhooks on Render: /webhook (Telegram, secret token) and /line-webhook (LINE, signature)"]
    dedupe["app.py: skip re-sent events"]
    media["Photos and voice: photo_groups.py, commands/media.py"]
    router["app.py router: menu words, commands, buttons"]

    subgraph handlers["Handlers (commands/)"]
        quick["記帳 and record buttons: quick.py"]
        stats["統計 and 明細: reports.py, lists.py, pace.py"]
        money["換算 and 比價: convert.py, shopping.py"]
        other["預算, 內容, delete: expenses.py; 旅程: trips.py"]
    end

    reply["replies.py: Telegram buttons or LINE quick replies"]
    out["User gets the reply"]

    gemini["Google Gemini API, free tier"]
    fx["open.er-api.com exchange rates"]
    script["Google Apps Script web app"]
    sheets[("Google Sheets")]

    user -->|"HTTPS webhook"| hooks
    hooks --> dedupe
    dedupe -->|"photo or voice"| media
    dedupe -->|"text or button"| router
    media -->|"ai_reader.py"| gemini
    media -->|"button tap or voice text"| router
    media -->|"draft with buttons"| reply
    router --> handlers
    handlers -->|"exchange.py"| fx
    handlers -->|"sheets_api.py, one call at a time"| script
    script <-->|"read / write"| sheets
    handlers --> reply
    reply -->|"Telegram / LINE reply API"| out

    github["GitHub main branch"] -.->|"auto-deploy"| hooks
    wake["cron-job.org, GitHub Actions, self-ping"] -.->|"awake 11-14 and 18-20 Taipei"| hooks
```

---

# Project Structure

```text
app.py                 Flask app: webhooks, duplicate guard, router, usage counter
config.py              Settings (from Render environment) and the 13 common currencies
state.py               In-memory pending choices (lost on restart)
menu.py                Telegram keyboard, LINE rich menu, menu words
command_aliases.py     English command aliases
replies.py             Reply with buttons; Telegram / LINE button formats; LINE date picker
formatters.py          Shared text formats (bucket label, budget block)
currency_names.py      Any ISO currency, Chinese names (英鎊 …), symbols (£)
currency_utils.py      Reading amounts and currencies from text
exchange.py            Exchange rates (open.er-api.com, cached 1 hour)
evaluator.py           Card fee, tax refund, 比價 verdict
categories.py          Category guess from the item name
sheets_api.py          All Google Sheets calls (Apps Script web app)
ai_reader.py           Gemini: photos, voice, name translation
photo_groups.py        Photos sent together (Telegram album / LINE image set)
keep_awake.py          Self-ping during the awake hours
telegram_security.py   Telegram webhook secret
gunicorn.conf.py       60 s request limit
taiwan_prices.json     Old seed list of Taiwan prices (the sheet is the real list)

commands/
├── quick.py           記帳 one-liner, several lines, undo, category / 改成比價 / 移到日常 buttons
├── media.py           Photo and voice drafts, currency question, 其他價格
├── reports.py         📊 統計 reports; 日常 monthly totals
├── lists.py           📅 本月明細 / 本趟明細 / 上個月明細, one day (「12/1」)
├── pace.py            「今天還能花」: trip days and the 日常 monthly budget
├── expenses.py        預算, 🧾 明細 (RECENT), 內容, delete, SPENT
├── convert.py         換算 (any currency to any) and tables
├── shopping.py        比價 and Taiwan prices
├── trips.py           NEWTRIP, MYTRIPS, trip end, DELETETRIP
└── utility.py         START, HELP, STATUS, RATE

static/                LINE rich menu pictures (v3 is live) and the scripts that draw them
.github/workflows/     wake.yml: backup wake-up at 11:00 and 18:00 Taipei
```

Tests are kept outside the repository (simulations with a fake Apps Script, fake Gemini and fake Telegram / LINE).

# Google Sheets Tabs

Spreadsheet: "Travel Expense Tracker". The bound Apps Script (Extensions → Apps Script, Code.gs, Version 11) is the only code that writes to it. Python never assumes column positions; it sends and reads named fields.

| Tab | Columns, left to right | Purpose |
|---|---|---|
| Sheet1 | Timestamp, Item, Currency, Original Price, Converted TWD, Taiwan Price, Difference %, Decision, Raw Message | Log of every 比價 |
| TaiwanPrices | item, taiwan_price | Taiwan reference prices (shared by all users) |
| Expenses | timestamp, user_key, trip_name, item, currency, original_price, converted_twd, platform, category (I), details (J) | Records; category from 1 Dec 2026, translated receipt lines from 2 Dec 2026 (Version 10) |
| Budget | user_key, trip_name, budget_twd, last_updated, days (E) | Budget per trip, or the 日常 monthly budget; days = trip length (Version 11) |
| Trips | user_key, trip_name, is_active, created_at, last_updated | Trips and the active trip (日常 = "Default") |

# Quick Command Reference

| Want to | Type or tap |
|---|---|
| Record | 拉麵 1200 · 拉麵 JPY 1200 · Tesco GBP 55.30 · several lines at once · a photo or voice message |
| Undo / fix | ↩️ 取消這筆 and category buttons under each record |
| Today's spending | 📊 統計 (= 今天), then 昨天 · 本週 · 本月 · 本趟 |
| Records | 🧾 明細 (last 10) · 本月明細 · 本趟明細 · 上個月明細 · 12/1 · 📆 選日期 (LINE) · 內容 N (receipt lines) |
| Budget | 💰 預算 · BUDGET 20000 (日常, per month) · BUDGET 30000 5天 (trip) · 天數 5 |
| Convert | 💱 換算・比價 · SGD 500 HKD · JPY 3000 · 換算 KRW |
| Compare with Taiwan | 比價 AirPods Pro JPY 39800 · 比價 手帕 JPY 3000 台灣 450 · 台灣 450 |
| Trips | 🧳 旅程 (MYTRIPS) · NEWTRIP 北海道 2027 · 結束旅程 · DELETETRIP 名稱 |
| Help | 📖 說明 (HELP) · STATUS |

---

# Reliability rules (since 1 Dec 2026)

* The bot says a save, change or delete worked only after Google Sheets confirms it (`success: true`).
* If Google Sheets cannot be read, the bot says so ("暫時無法連線 Google Sheets") instead of showing zero expenses, no budget, or switching to Daily.
* `YESDELETE` re-checks that the chosen row still holds the same expense before deleting. If the list changed, nothing is deleted and you are asked to run `RECENT` again.
* `ADDPRICE` and `TWPRICE` add a new item or update an existing one; they never create duplicate rows.
* Price checks show "比對項目" when the saved item that matched is not exactly the name you typed, because the price lookup matches names loosely.
* Amounts with thousands separators (`12,000`, `1,234.56`) are read correctly. Negative amounts and zero prices are refused.
* Exchange-rate lookups give up after 8 seconds and the bot says the conversion failed. Nothing is recorded.
* Messages sent while the server is asleep: Telegram re-sends them by itself. LINE re-sends them only when "Webhook redelivery" is on (LINE Developers Console > Messaging API tab). Without it, a LINE message that wakes the server can be lost (seen 1 Dec 2026 16:01). Each LINE event (`webhookEventId`) and Telegram update (`update_id`) is handled once, so a re-sent message is never recorded twice (last 1000 kept in memory, app.SEEN_EVENTS).

# Security

* **Telegram:** at start-up the bot registers a secret (derived from `TELEGRAM_BOT_TOKEN`) with Telegram. Telegram sends it on every webhook call, and `/webhook` answers HTTP 403 to anything without it. If registration fails, the log says "check stays OFF" and the bot keeps working unprotected. Look for "Telegram secret: registered, check is ON" in the Render log after each deploy.
* **LINE:** `/line-webhook` checks LINE's `X-Line-Signature` with `LINE_CHANNEL_SECRET` and answers 403 to anything else.
* **Apps Script:** protected only by its long, unguessable URL, kept in the Render setting `SHEETS_WEBHOOK_URL` and never printed to the logs. Never put this URL in GitHub.

---

# Commands

## General

START · HELP (📖 說明) · STATUS

RATE JPY, 換算 KRW (table of round amounts with card prices) · SGD 500 HKD (any currency to any) · JPY 3000 (NT$ and card price)

---

# Module A – Smart Shopping

## Compare Price

Start the message with 比價 (or compare / check / cmp):

比價 AirPods Pro USD 199

During a trip the currency can be left out: 比價 AJ 球鞋 8999

A message without 比價 is recorded as an expense (since 1 Dec 2026).

Result (since 1 Dec 2026, Version 2.6):

* Local price and converted TWD
* 刷卡實付: converted TWD + 1.5% overseas card fee (Taiwan cards: about 1% card network + 0.5% bank fee). Not added for TWD prices.
* Taiwan price and the difference
* Verdict, based on the card price (the refund is not guaranteed): 划算 (BUY, 15% or more cheaper), 價差不大 (NORMAL, up to 10% dearer), 不划算 (DON'T BUY)
* Estimated tourist tax refund, with its own verdict, when the currency has a rule in evaluator.py `TAX_REFUND`:

| Currency | Country | Refund used | Minimum (tax included, one shop, one day) | Notes |
|---|---|---|---|---|
| JPY | Japan | 10/110 of price (up to about 9%) | ¥5,500 (= ¥5,000 before tax) | Since 1 Nov 2026 you pay full price and claim the tax at customs when leaving Japan |
| KRW | Korea | about 6% | ₩15,000 | 10% VAT, about 5–8% back after operator fees; some shops deduct it at the till |
| THB | Thailand | about 5% | ฿2,000 | 7% VAT, about 4–6% back after fees; ฿5,000 total per trip |

  Below the minimum the reply shows the threshold instead. Rates are estimates checked in December 2026; update `TAX_REFUND` if the rules change.
* Button "🛒 買了，記一筆" (data `BUY <CUR> <amount> <item>`, item shortened to fit 64 bytes) records the item as an expense in the active trip, with the usual category and undo buttons (no 改成比價 button, since it already came from a price check). It is also offered when there is no Taiwan price yet.
* Price-check logs in Sheet1 keep the same columns; "decision" and "difference_percent" now use the card price.

---

## Add Taiwan Price

ADDPRICE AirPods Pro 7490

Bulk:

ADDPRICE

AirPods Pro 7490

Sony XM6 10990

---

## Update Taiwan Price

UPDATEPRICE AirPods Pro 6990

---

## Delete Taiwan Price

DELETEPRICE AirPods Pro

---

## List Database

LISTPRICE

---

## Taiwan Price Without Preparing (since 1 Dec 2026, Version 2.7)

No need to save Taiwan prices before a trip:

* One line: `比價 手帕 JPY 3000 台灣 450` (also `台灣價 450`, `TW 450`, `台灣 NT$450`). The verdict is shown at once and the Taiwan price is saved (add or update) for next time.
* When a 比價 has no Taiwan price, the reply has a "🔎 查台灣價" link button. It opens BigGo's 購物網 tab for the item name (`https://biggo.com.tw/s/<item>?m=def`), which lists new items from momo, Shopee Mall, PChome, Yahoo and others without second-hand listings. Then reply just `台灣 450` (same as `TWPRICE 450`): the price is saved and the verdict shown straight away.
* The pending check is kept in memory (state.LAST_PENDING_CHECK); if the server restarts before the reply, the bot asks for the one-line form instead.
* Link buttons: in replies.py any button whose data starts with https:// is a Telegram url button / LINE uri action. LINE for PC shows no quick-reply buttons.
* Decided 1 Dec 2026: no automatic Taiwan price lookup. momo has no public product API, Shopee's official API is for sellers (its affiliate API needs an application), and scraping is blocked or paid. The owner's rule is no spending.

---

# Module B – Expense Tracking

## Daily Mode (日常)

USEDEFAULT (also 結束旅程, 旅程結束, 回家, 回台灣, endtrip) ends the trip and returns to 日常.

日常 records are stored under the trip name "Default". Since 4 Dec 2026 日常 works by month: the running total under each record (「🏠 日常｜本月 NT$X」), the budget, STATUS and the MYTRIPS 日常 line count the current month only (Taipei time). Older months stay in the sheet and can be seen with 上個月明細 or a date.

## Photos and Voice (since 2 Dec 2026, Version 3.0)

Reads photos and voice messages with Google's Gemini API, free tier (no card). Files: ai_reader.py (download from Telegram / LINE, Gemini call), commands/media.py (replies), gunicorn.conf.py (60 s request limit).

* Off until the Render setting `GEMINI_API_KEY` is set (key from Google AI Studio, owner's Google account). Without it, a photo or voice gets 「照片和語音功能還沒開啟」 and nothing is downloaded. Optional `GEMINI_MODELS` (default `gemini-3.5-flash-lite,gemini-3.1-flash-lite`): the second model is used only when the first is retired (404) or its free daily quota is used up (429).
* Photo (Telegram photo or image file; LINE image): Gemini returns receipt / price tag / other, item, amount, currency. The bot shows what it read with buttons ✅ 記帳, 🔍 比價, 取消 (price tags show 🔍 比價 first). NOTHING is saved until a button is tapped. The buttons send the same text a user would type (「一蘭拉麵 JPY 1200」, 「比價 一蘭拉麵 JPY 1200」), so currency rules, categories, the still-on-trip check and undo all apply, and the buttons still work after a restart. 取消 sends `PHOTO NO`.
* Voice uses `GEMINI_VOICE_MODELS` (default `gemini-3.5-flash-lite,gemini-3.1-flash-lite`). gemini-3.8-flash was tried first on 2 Dec 2026 and dropped: on the free tier it answered "503 high demand" or hung every time; Flash-Lite answers in about 1 s. The voice prompt lists words to prefer: the user's own item names (current trip or 日常, newest first), the saved Taiwan-price items (both read from Google Sheets at most every 30 minutes, optional) and a built-in list of common brands, snacks and shops (ai_reader.COMMON_WORDS). The next model is tried after 400, 404, 429, 5xx or a timeout (one try at most 12 s, all tries 25 s); not after 401 / 403. The log shows "Gemini read: <model> <seconds>" (never the content).
* Voice (Telegram voice / audio as audio/ogg etc.; LINE audio as audio/mp4), up to 60 s: Gemini returns what was heard and one action: expense, compare (with an optional Taiwan price), report (今天 … 本趟), end_trip, multiple, unclear. Expense, compare and report are handled exactly as the typed line (an expense is recorded at once, with ↩️ 取消這筆). end_trip only asks with the 🏁 button. multiple / unclear save nothing.
* Replies start with 🎤 「what was heard」. Failures (quota, timeout, download, other) say so and save nothing. The bot shows typing dots (Telegram) or the loading animation (LINE) while reading.
* Privacy: on the free tier Google may use what is sent to improve its products (accepted by the owner, 2 Dec 2026). The bot token is never printed in logs.
* No sheet or Apps Script change. HELP shows the photo / voice lines only when the key is set.

---

## Trip End (since 1 Dec 2026, Version 2.8)

* Ending a trip (any word above) shows a closing summary: dates, total, category split, budget result; then Daily mode.
* If the active trip's last expense is more than 3 days old (`TRIP_GAP_DAYS` in commands/quick.py), a new one-line expense is not recorded straight away. The bot asks "還要記在這趟旅程嗎？" with buttons 🧳 還在旅程 (`TRIP STAY`, record in the trip as before) and 🏠 回到日常 (`TRIP END`, end the trip with the summary and record the expense in Daily mode, TWD unless a currency was typed). The waiting expense is kept in memory (state.PENDING_TRIP_CHECK); after a restart the bot asks to type it again.
* 本趟 report during a trip has a 🏁 結束旅程 button (first button). It sends 結束旅程. (Version 2.11)
* Loose wording without an amount (any message containing 結束, 回台, 回國, 回家, 到家, 返台, 返國, e.g. 「我回台灣了」「旅程結束了」) does not end the trip; the bot asks 「要結束「trip」旅程，回到日常模式嗎？」 with a 🏁 結束旅程 button. In Daily mode it answers 🏠 目前已經是日常模式。 The exact words above still end the trip at once. With an amount (「回家 120」) it is still an expense. (Version 2.11)
* A TWD expense recorded during a trip gets the button "🏠 已回台灣：移到日常" (`HOME TWD <amount>`), placed first in the button row so it is visible on LINE without scrolling: it ends the trip and moves that expense to Daily mode (log in Default first, then delete the trip row; each step is checked and reported).
* Not covered: an expense typed without currency the morning after coming home (gap under 3 days) still goes into the trip in its currency; the reply shows the trip name, so undo and retype. SPENT and 🛒 買了 do not ask.
* No sheet or Apps Script change.

---

## Create Trip

NEWTRIP Japan Okinawa Jun 2026

---

## View Buckets

MYTRIPS

---

## Record Expense

Just type the item and amount (since 1 Dec 2026):

拉麵 1200

拉麵 JPY 1200

Currency when none is typed: Daily mode always uses TWD. A trip uses the currency of its most recent foreign expense, so it follows you from country to country (TWD expenses do not change it). On a trip with no foreign expense yet, the bot asks once with currency buttons. Typing a currency always overrides.

Every record reply has a "↩️ 取消這筆" button. It sends `UNDO <CUR> <amount>`, which deletes the newest matching expense in the active trip recorded in the last 24 hours.

Typed words close to a command (e.g. "recnt 5") are not recorded; the bot suggests the command instead.

Categories: 餐飲, 交通, 住宿, 購物, 娛樂, 其他. The bot guesses one from the item name (categories.py) and saves it in Expenses column I ("category"). Buttons under each record change it (`CAT <category> <CUR> <amount>`). Foreign-currency records also get "🔍 改成比價" (`CMP <CUR> <amount>`), which removes the record and runs a price check instead. Changing a category needs the Apps Script `set_category` action.

The old form still works:

SPENT Lunch MYR 59.9

SPENT Flight TWD 17000

---

## Bulk Expense

SPENT

Lunch MYR 59.9

Taxi MYR 20

Coffee TWD 80

---

## Set Budget

* 日常: `BUDGET 20000` = monthly budget, counted again from the 1st of each month.
* Trip: `BUDGET 30000 5天` (budget and days), or `BUDGET 30000` then the 「這趟幾天？」 buttons; `天數 5` changes only the days.
* 「今天還能花」 = (budget − spent before today) ÷ days left (trip days, or days left in the month for 日常). Shown in 📊 統計 (今天) and 💰 預算, never under records.
* 💰 預算 alone shows the budget, what is spent and today's allowance.

---

## Menus

* Six buttons on both apps: 📊 統計 · 🧾 明細 · 🧳 旅程 / 💱 換算・比價 · 💰 預算 · 📖 說明.
* Telegram: a keyboard that stays in place of the normal one; "/" shows /stats, /details, /trips, /convert, /budget, /help (old /today, /trip, /month, /recent still work).
* LINE: rich menu "travel-menu-v3" (static/line_menu_v3.jpg, drawn from static/line_menu_v3.html by static/make_line_menu_v3.sh). The bot creates it and sets it as the default on start-up when `LINE_RICH_MENU_ENABLED = True` in config.py.
* Every button sends a plain word (統計, 明細, 旅程, 換算, 預算, 說明), so typing the word works too.
* LINE for PC (Mac, Windows, Chrome) does not show rich menus or quick-reply buttons (LINE limitation); on desktop LINE, type the words.
* Usage counter: each handled message writes one log line with the command name and app only (「Used: 明細 LINE」), never amounts or items; used to choose future menu buttons.

## Spending Reports (📊 統計)

Type one word or tap the buttons under any report:

今天 · 昨天 · 本週 · 本月 · 上個月 · 本趟

(English: TODAY, YESTERDAY, WEEK, MONTH, LASTMONTH, TRIP)

Each report covers the current bucket (the active trip, or 日常) and shows the total, the split by category, the average per day (week, month, trip) and the three biggest expenses. 本趟 shows the trip budget; in 日常, 本趟 shows this month and 本月 shows the monthly budget. 今天 ends with 「今天還能花」 when a budget is set, and with a hint to look up a day. Days run midnight to midnight, Taipei time; weeks start on Monday.

Buttons under each report: the 明細 of the same period first (📋 當天明細, 📅 本月明細, 📅 上個月明細, 📅 本趟明細), then 📆 選日期 (LINE only), then all five periods in a fixed order with the current one marked 「✓ 今天」 (🏁 結束旅程 comes first on 本趟 during a trip).

## Lists by Period (明細)

* `本月明細` (日常) / `本趟明細` (trip) / `上個月明細`: every record of the period, grouped by day (newest day first) with each day's total and the budget.
* One day: `12/1`, `明細 12/1`, `12月1日`, `今天明細`, `昨天明細`, or LINE's 📆 選日期 button (opens LINE's own calendar). ◀ 前一天 / 後一天 ▶ buttons.
* `EXPENSE` and `全部明細` (old words) open 本月明細 in 日常 and 本趟明細 on a trip.
* Numbers in a list are used by `內容 N` (translated receipt lines). Only the current bucket is listed.

---

## Recent Expenses (🧾 明細)

明細 (= RECENT): the last 10 records, newest first, with a 📅 本月明細 / 📅 本趟明細 button. RECENT 20 shows more (up to 30). DELETEEXPENSE uses these numbers.

Aliases:

LAST

LATEST

---

## Delete Expense

DELETEEXPENSE 2

Confirm:

YESDELETE

Cancel:

CANCEL

Aliases:

DELEXPENSE

DELEXP

DELETE EXPENSE

---

## Delete Trip

DELETETRIP Japan Okinawa Jun 2026

Confirm:

CONFIRMDELETE

Cancel:

CANCEL

---

# Supported Currencies

Any ISO 4217 currency that the exchange-rate service knows (about 160), since 4 Dec 2026:

* Common ones in any letter case and by name: TWD, JPY (yen, 円, 日幣, 日元), USD (美金, 美元), EUR (€, 歐元), KRW (₩, 韓元), HKD (港幣), SGD (新幣), MYR (RM, 馬幣), THB (฿, 泰銖), VND (越盾), PHP (披索), KHR, CNY (RMB, 人民幣).
* Any other code in capitals (`Tesco GBP 55.30`), or by Chinese name or symbol (英鎊, £, 澳幣, 加幣, 紐幣, 瑞郎, 印尼盾 …). GBP, AUD, CAD, NZD, CHF, IDR, INR and AED also work in small letters.
* Codes that are everyday English words (ALL, TOP, CUP, PEN, MAD, SOS, GEL, BOB, NAD, BAM, TVD, SHP) are never read from text, so 「UNIQLO TOP 590」 stays an item name.
* Photos: a clear symbol wins; otherwise the trip's currency when it is certain; otherwise the bot asks with 💱 buttons (its guess first).

---

# Current Version

Version 3.20 (4 Dec 2026): bot intros for testers (owner: "ok follow your lead"). At start-up the bot sets its Telegram About (setMyShortDescription, menu.TELEGRAM_ABOUT, max 120) and Description (setMyDescription, menu.TELEGRAM_DESCRIPTION, shown before Start, max 512), and writes the LINE bot's public ID to the log ("LINE bot ID: @…", GET /v2/bot/info) for invitations. A LINE follow event (someone adds or unblocks the bot) gets the welcome (same as START, a free reply). START is refreshed: 旅遊記帳小幫手, photos / voice lines when Gemini is on, 比價, 換算, 統計, NEWTRIP, a pointer to 說明 and the test note (data in the developer's Google Sheet). The LINE status message is set by hand in LINE Official Account Manager. No sheet or Apps Script change.

Version 3.21 (4 Dec 2026): Daily mode named in the intros (owner: "yes, do it now"). START / LINE welcome tag line is 「日常＋出國記帳・比價・換算，打一句話就好」 with a new line 「🏠 平常在台灣也能記帳，每月預算、今天還能花」; Telegram About starts with 「日常＋」 and the Description has a 「・日常：…」 line. Suggested LINE status message: 「日常＋出國記帳・比價・換算」 (set by hand in LINE Official Account Manager). No sheet or Apps Script change.

Version 3.22 (4 Dec 2026): 「30 秒上手」 picture (static/brand/quickstart.jpg, source quickstart.html; preview quickstart_preview.jpg). The welcome (Telegram /start, LINE follow) and 📖 說明 now send the picture first, then the text. Welcome buttons: ✏️ 試記一筆 (records 午餐 120, undo with ↩️) / 📷 怎麼拍收據 / 📊 今天花多少; 說明 buttons: 📷 怎麼拍收據 / 📊 今天花多少 / 📅 本月明細 (no 試記一筆 there: on a trip 120 would be in the trip currency). 「拍照教學」 / 「怎麼拍收據」 give two lines of photo tips per platform. Replies can carry a picture: Reply(text, buttons, image=(full_url, preview_url)); Telegram sendPhoto before sendMessage (a failed picture never stops the text), LINE image message first in the same free reply. Pictures are served by Flask from static/ at RENDER_EXTERNAL_URL; bump QUICKSTART_VERSION in commands/utility.py when the picture changes (Telegram caches by URL). static/brand/ also keeps the LINE / Telegram profile photo, LINE cover and Telegram description picture with their HTML sources. No sheet or Apps Script change.

Version 3.23 (8 Dec 2026): Telegram picture fix. With a picture URL, Telegram downloads it from our server while our single gunicorn worker is still waiting for sendPhoto, so the download is never answered and only the text arrived (LINE was fine: it downloads after our reply). Telegram pictures are now uploaded from static/ (multipart) and Telegram's file_id is reused afterwards (app.TELEGRAM_PHOTO_IDS, in memory; a refused id is dropped and the next send uploads again). Errors now log Telegram's description. LINE unchanged.

Version 3.19 (4 Dec 2026): 📊 統計 buttons and finding a day (owner 12:38: 「今天」 seemed missing on the 今天 report; agreed 12:52). Every report shows all five periods in the same order (今天 · 昨天 · 本週 · 本月 · 本趟), the one shown marked 「✓ 今天」 (tapping it refreshes), after the period's 明細 button (and 🏁 on 本趟 during a trip). The 今天 report (what the menu opens) ends with 「📆 查某一天：輸入日期，例如 12/3」. LINE: 📆 選日期 button on every report and list opens LINE's own date picker (datetime picker action, mode date, max = today Taipei); the chosen date arrives as a postback with params.date and app.py turns it into 「明細 2026/12/1」. Telegram has no built-in date picker for bots, so replies.telegram_markup leaves that button out (typed dates work on both). replies.DATE_PICKER / DATE_PICKER_BUTTON. 13:05 (owner: the button was off-screen at the end of the LINE row): 📆 選日期 is now second, right after the period's 明細 button, and on LINE the hint reads 「📆 查某一天：按下方「📆 選日期」，或輸入日期，例如 12/3」 (reports.for_line, applied in app.handle_text_message). No sheet or Apps Script change.

Version 3.18 (4 Dec 2026): 日常 by month; lists by period (owner: "u may do it all"; wording agreed 11:49). (1) 日常 is one bucket that never ends, so its running total and budget now cover the CURRENT MONTH (Taipei): record replies say 「🏠 日常｜本月 NT$X｜預算剩 …」 (trips keep 累計); BUDGET in 日常 is a monthly budget (「每月 1 號重新計算」, same Budget row, nothing changed in the sheet); 💰 預算, 📊 統計 今天 and the 本月 report show it, with 「今天還能花」 = (budget − spent this month before today) ÷ days left in the month (pace.month_line); STATUS and the MYTRIPS 日常 line (「🏠 日常（本月）」, one extra read) use this month. Helpers: reports.counted_rows / bucket_total / bucket_totals / total_word. (2) commands/lists.py: 📅 本月明細 (日常) / 📅 本趟明細 (trip) / 📅 上個月明細: every record grouped by day, newest day first, day totals, budget block; 「12/1」「明細 12/1」「12月1日」「今天明細」「昨天明細」: one day with ◀ 前一天 / 後一天 ▶. Numbers run from the top and 「內容 N」 follows them; DELETEEXPENSE still uses 🧾 明細 (最近 10 筆). EXPENSE / 全部明細 (old words) open 本月明細 in 日常, 本趟明細 on a trip. Only the current bucket is listed. Lists are cut at about 3,800 characters with a hint to type a date. (3) Buttons: 🧾 明細 → 📅 本月明細 / 📅 本趟明細 (was 📋 全部明細, read as "all of 明細"); 📊 統計 今天 / 昨天 → 📋 當天明細, 本月 → 📅 本月明細, 上個月 → 📅 上個月明細, 本趟 → 📅 本趟明細 (after 🏁). LINE menu picture unchanged. HELP updated. No sheet or Apps Script change.

Version 3.17 (4 Dec 2026): any currency; ask when a photo shows none; repeated receipt lines; usage counter (owner: "u may do it all"). (1) Any ISO 4217 currency can be recorded, not only the 13 in config.SUPPORTED_CURRENCIES: typed as a capital code (「Tesco GBP 55.30」), a Chinese name or symbol (英鎊, 澳幣, £; currency_names.EXTRA_NAMES), or in small letters for GBP AUD CAD NZD CHF IDR INR AED. Codes that are English words (ALL, TOP, CUP, PEN, MAD, SOS, GEL, BOB, NAD, BAM, TVD, SHP) are never taken from text. Lists shared with the converter (currency_names.py). Photo prompt knows £, A$, C$, NZ$, CHF, ₹ and the shop's country (Tesco -> GBP). (2) Photo currency: a clear symbol wins; otherwise the usual currency (the trip's, or TWD in 日常) when the AI agrees, or on a trip when it has no guess / guesses TWD, or the tag shows only $ / 元; otherwise the bot asks 「❓ 看不出是哪種幣別」 with up to 8 💱 buttons (AI guess first, then the usual one) and nothing is shown to record until one is picked (「PHOTO CUR GBP」, or a typed code / Chinese name, 30 minutes, state.PENDING_PHOTO). Owner's Tesco receipt 11:24 was about to be saved in the trip currency. (3) Receipt lines read twice: one block of 2+ lines is dropped only when every line in it appears earlier AND the remaining lines then equal the total to the cent (「重複讀到的 N 行已略過」); real repeats are kept because removing them breaks the match. The amount saved is always the 合計. (4) Usage counter: one log line per handled message, command name and platform only ("Used: 明細 LINE", "Used: 統計:today Telegram", "Used: 照片 LINE"); never amounts or item names. For choosing the next menu. No sheet or Apps Script change.

Version 3.16 (4 Dec 2026): price-tag names left in katakana. Owner's LINE photo 10:56: 「興和 新ウナコーワAC E L」 and 「matsukiyokiyo リードベートGX」 stayed in Japanese although the second, text-only request ran (Japanese product lines with no Chinese name come back unchanged). Now a price-tag name still in kana / hangul after that request (or when it fails) becomes the brand (first word, if it has no kana) + the first part of the 💡 line: 「興和 止癢液」, 「matsukiyokiyo 止癢消炎軟膏」; no brand → 「止癢液」. Without a 💡 line the name stays as read. Receipt lines and shop names are unchanged (no 💡 line). Log line now: "Translate names: N left in kana / hangul, answered|kept, M still in kana / hangul". The exact Japanese product name is no longer shown for such tags (owner agreed: the price and the list number identify it). No sheet or Apps Script change.

Version 3.15 (4 Dec 2026): several price tags on LINE, follow-up. Owner's LINE test 10:56: after ✅ 記帳 1 and a category tap he could not reach the other products. The 🏷️ 其他價格 button was last in the quick-reply row (off-screen behind the category buttons) and was not offered again after a category tap. Now it is the FIRST quick reply, the reply adds 「🏷️ 同一張照片還有 N 個價格沒記帳：按「🏷️ 其他價格」」, and it is offered again after the record's own buttons (category, ↩️ 取消這筆, 🔍 改成比價). ↩️ / 改成比價 of a product puts it back on the list. Each such tap restarts the 30-minute limit. Unrelated messages get no button. Telegram unchanged. No sheet or Apps Script change.

Version 3.14 (4 Dec 2026): 「今天還能花」 daily budget for trips (commands/pace.py). Trip length saved with the budget: 「BUDGET 30000 5天」, or 「BUDGET 30000」 then the 「這趟幾天？」 buttons (send 「天數 N」), or 「天數 5」 / 「BUDGET 5天」 to change only the days. Day 1 = date of the trip's first expense (Taipei). Today's allowance = (budget − spent before today) ÷ days left including today; shown only in 📊 統計 (今天) and 💰 預算, never under records; says when today is over (and the new daily amount), when the budget is used up, or when the trip runs past its days. Needs Apps Script Version 11 (Budget column E "days"); with Version 10 the bot says the days were not saved and shows no line. sheets_api.get_budget_info returns (budget, days); days are read back after saving. Apps Script Version 11 deployed 4 Dec 2026 10:38 (same deployment ID); checked on Telegram the same day: 「BUDGET 5000 3天」 on 香港快閃1日遊 saved the days (no warning) and 預算 / 今天 showed the daily line (that trip was already over budget, so the line read 「預算已用完（第 3/3 天）」). Rollback: Manage deployments → edit → Version 10 (the bot then says the days were not saved).

Version 3.13 (3 Dec 2026): the conversion table offers 12 currency buttons (JPY KRW USD HKD SGD MYR THB VND PHP CNY EUR GBP / AUD) and says any 3-letter code can be typed (換算 GBP). LINE rich menu version 3 (travel-menu-v3, static/line_menu_v3.jpg, 💱 換算・比價 button sending 換算) approved by the owner and made the default on start.

Version 3.12 (3 Dec 2026): currency converter (commands/convert.py), saves nothing. 「SGD 500 HKD」「500 新幣 換 港幣」「100 USD to JPY」: any currency to any (Chinese names for common currencies, any ISO code in capitals), with the NT$ value. 「JPY 3000」「5萬日幣」, or just 「3000」 on a trip abroad: NT$ and card price (1.5% fee); 「NT$1000」 on a trip: local money. 「換算」「匯率」「比價」 alone, 「換算 KRW」, 「RATE JPY」, /convert: a table of round amounts (about NT$20 to NT$20,000) with card prices, plus how to convert and compare. Menu button 🔍 比價 → 💱 換算・比價 (Telegram now; the old label still works). LINE picture version 3 drawn (static/line_menu_v3.html / .jpg) and waiting for the owner's OK; until then the LINE menu keeps 比價, which shows the same reply. exchange.get_rates caches each base currency for an hour (one request for a table). Rates are daily mid-market rates.

Version 3.11 (3 Dec 2026): 「內容 N」 uses the numbers of the list the user saw last: EXPENSE counts oldest first, 明細 newest first (owner typed 內容 5 after EXPENSE and got 明細's #5). Kept in memory for 30 minutes (state.LAST_SHOWN_LIST); otherwise 明細's numbers. EXPENSE and 明細 footers name the receipt's real number. A one-word typo of a command (「espenses」) gets 「你是不是要輸入 EXPENSE？」 with a button (button only for commands that change nothing). Multi-photo prompt: overlapping lines between photos listed once, item sum checked against the total.

Version 3.10 (3 Dec 2026): long receipts fully listed and translated (owner's 3-photo 松本清 receipt: the list stopped at 40 lines, about half the items missing, and some names stayed in Japanese). Up to 80 items. A discount printed under an item in the shop's language (クーポン割引 5%, 値引, 할인) is folded into that item: 「洗面乳 ×4（折 64）　1,188」; a discount Gemini names in Chinese stays its own line. Names Gemini leaves in kana / hangul (shop, items, products) are sent once more in one short text-only request (ai_reader.translate_names, at most 10 s); if that fails the names stay as read. The draft list is cut to fit one chat message (「…還有 N 項（全部會保存）」); 「內容」 shows up to about 3,800 characters. No sheet or Apps Script change.

Version 3.9 (3 Dec 2026): several price tags in one photo can all be handled, one by one. Telegram: after a tap the message keeps the other products' buttons (✅ 記帳 N removes 比價 N and 記帳 N; 🔍 比價 N removes only itself; 取消 removes all; other messages still lose all buttons after a tap). LINE (quick replies disappear after any tap): the list is kept in memory for 30 minutes (state.PENDING_PRODUCTS) and the reply after 比價 N / 記帳 N / 🛒 買了 / 「台灣 450」 gets a 🏷️ 其他價格 button that lists the products not yet recorded, with their original numbers. Typing 「其他價格」 works on both. After a server rest or 30 minutes the bot asks to take the photo again. No sheet or Apps Script change.

Version 3.8 (3 Dec 2026): several lines in one message are several records (「午酒雞 250」 newline 「羊肉爐 500」 → two records, each with its own ↩️ button; up to 10 lines; lines that cannot be read are listed, not saved). Before, the lines were joined into ONE wrong record (「午酒雞 250 羊肉爐」 NT$500). SPENT bulk uses the same path, so a currency per line is optional. A trip with only TWD expenses (trip inside Taiwan) now reuses TWD instead of asking the currency every time. The expired-choice message explains that the server rested.

Version 3.7 (2 Dec 2026): several photos and several price tags. Photos sent together (Telegram album: same media_group_id; LINE: imageSet with index / total) are collected by photo_groups.py (Telegram: until no new photo for 2.5 s; LINE: until the last of the set, or the same wait) and read in ONE Gemini request (up to 5 photos): parts of one long receipt give one receipt with every line once and the real 合計; separate price tags give a product list. One photo with several price tags: Gemini returns "products" (up to 5); the reply lists each with price and 💡 這是什麼, with buttons 🔍 比價 N / ✅ 記帳 N and 取消. The log line is now "Photo read: photos=N type=… amount=… items=N products=N". No sheet or Apps Script change.

Version 3.6 (2 Dec 2026): receipts and price tags explained in Chinese. Receipt photo: Gemini also returns every purchased line translated into Traditional Chinese (discounts as negative lines); the draft lists them, and ✅ 記帳 saves ONE expense for the total plus the list in Expenses column J "details" (Apps Script Version 10; older versions ignore it and the reply says the list was not saved). The list waits in memory (state.PENDING_RECEIPT_DETAILS, 30 minutes) until the tap. 明細 and EXPENSE mark such records with 📄; 「內容 N」 shows the list of 明細 record N, 「內容」 alone the newest list. Receipt shop names are written the way Taiwanese travellers know them (ダイコクドラッグ → 大國藥妝), never in kana or hangul. Price-tag photo: 「💡 這是什麼：…」 line. A receipt photo without its 合計 (long receipt cut off) uses the sum of the items, clearly marked; the log line "Photo read: type=… amount=yes|no items=N" shows what was read (no content). Each item as its own expense was rejected (discount lines, totals not matching the card charge, clutter, many slow writes).

Version 3.5 (2 Dec 2026): new menu on Telegram and LINE (owner approved the layout): 📊 統計 (today's report with buttons for 昨天 / 本週 / 本月 / 本趟) · 🧾 明細 (latest 10 with 📋 全部明細 = EXPENSE) · 🧳 旅程 (MYTRIPS, with 🏁 結束旅程 on a trip) · 🔍 比價 · 💰 預算 (BUDGET) · 📖 說明. New LINE picture static/line_menu_v2.jpg, dark theme chosen by the owner (drawn as HTML/SVG in static/line_menu_v2.html, themes light / #dark / #vivid, rendered with headless Chrome by static/make_line_menu_v2.sh; JPEG because the PNG is over LINE's 1 MB limit); rich menu name travel-menu-v2. Old labels and slash commands (📊 今天, /today, /recent …) keep working. HELP: 「EXPENSE → 目前旅程（或日常）的全部明細」.

Version 3.4 (2 Dec 2026): photo currency decided by rules, not by the AI's guess. Gemini reports the symbol printed beside the price ("currency_symbol"). A clear symbol (NT$, HK$, US$, S$, RM, ¥/円, ₩, ฿, €, ₫, ₱, RMB …) wins; "$", "元" or nothing is unclear, so on a trip the trip currency is used (「用本趟幣別 HKD」), otherwise the AI's guess is shown as a guess (「判斷為 JPY；不對請取消」). The draft and its buttons always show the currency that will be used.

Version 3.3 (2 Dec 2026): voice amounts are converted by fixed rules from the words as spoken (Gemini returns "amount_said"; commands/media.spoken_amount: 一百五 = 150, 一千二 = 1200, 一萬八 = 18000, 一百零五 = 105), because Gemini turned 「一百五」 into 1500 (owner's Telegram test 13:10). The 🎤 line shows numbers as spoken. Photos: a plain "$" without a country is treated as unknown currency (trip currency used), because a Hong Kong price tag was read as TWD.

Version 3.2 (2 Dec 2026): voice back to Flash-Lite first (gemini-3.8-flash was overloaded on the free tier: 503 or hanging, so Telegram voice timed out); a model that hangs is now skipped and the next one tried; "AJ 球鞋" added to the word list. Later the same day: voice keeps the brand with the product (「Adidas Stan Smith」 was saved as "Stan Smith"), and "Nike Air", "Air Force 1", "Air Max", "Stan Smith" added to the word list.

Version 3.1 (2 Dec 2026): EXPENSE shows foreign expenses as 「藥妝店 JPY 39,315 ≈ NT$8,084」 (like RECENT). Voice: stronger model (gemini-3.8-flash, Flash-Lite as fallback) and a word list from the user's own items, saved price items and common brands / snacks, after the owner's test (「Air Jordan」 heard as AirPods, 「乖乖」 as 妖怪屋).

Version 3.0 (2 Dec 2026): photos and voice (Phase 3). Receipt and price-tag photos are read by the free Gemini API and shown with ✅ 記帳 / 🔍 比價 / 取消 buttons (nothing saved until tapped); voice messages are handled like the typed line. Off until GEMINI_API_KEY is set on Render. Request limit raised to 60 s (gunicorn.conf.py).

Version 2.11 (2 Dec 2026): easier trip end after the guided LINE test. 🏁 結束旅程 button on the 本趟 report during a trip; loose wording like 「我回台灣了」 (no amount) asks with a 🏁 button instead of 看不懂; the 🏠 已回台灣：移到日常 button is now first on TWD records during a trip. Bot only, no sheet or Apps Script change.

Version 2.10 (2 Dec 2026): MYTRIPS uses the new Apps Script action `trip_totals` (Apps Script Version 9): one call returns every trip's total and budget, instead of two calls per trip. If the deployed Apps Script does not know the action ("Unknown action"), the bot falls back to the old per-trip reads. Do not run Apps Script calls in parallel: tried 2 Dec 2026, calls timed out.

Version 2.9 (1 Dec 2026): all replies short and Chinese-first (RECENT, EXPENSE, BUDGET, STATUS, RATE, NEWTRIP, MYTRIPS, DELETETRIP, DELETEEXPENSE, price database, errors); command names stay English. SPENT uses the same reply and buttons as one-line recording. DELETEEXPENSE and DELETETRIP confirmations have 🗑️ 確定刪除 / 取消 buttons (typing YESDELETE / CONFIRMDELETE / CANCEL still works).

Version 2.8 (1 Dec 2026): trip end — summary, 結束旅程/回家 words, "still on the trip?" after 3 quiet days, 移到日常 button on TWD records during a trip.

Version 2.7 (1 Dec 2026): 比價 without preparing — "台灣 450" in the same line or as a reply, 🔎 查台灣價 BigGo link button.

Version 2.6 (1 Dec 2026): smarter 比價 — card fee, tax refund estimate (JPY, KRW, THB), 🛒 買了 button, Chinese replies.

Version 2.5 (1 Dec 2026): 今天 / 昨天 / 本週 / 本月 / 上個月 / 本趟 reports by category.

Version 2.4 (1 Dec 2026): expense categories with buttons, 改成比價 button.

Version 2.3 (1 Dec 2026): one-line recording, undo button, 比價 prefix, buttons on Telegram and LINE.

Version 2.2 (1 Dec 2026): reliability fixes, see "Reliability rules".

Modules:

✅ Smart Shopping

✅ Expense Tracking

Upcoming:

🔜 Wishlist

🔜 OCR Receipt Capture

🔜 Daily Reports

🔜 Monthly Reports

🔜 Analytics Dashboard
