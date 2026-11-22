# Travel Expense Tracker

## Project Overview

Travel Expense Tracker is a dual-platform chatbot running on:

* Telegram
* LINE

It helps users:

### Module A – Smart Shopping

Compare overseas prices against Taiwan reference prices.

Features:

* Currency conversion
* Taiwan price database
* BUY / NORMAL / DON'T BUY recommendations
* Multi-currency support

### Module B – Expense Tracking

Track travel and daily expenses.

Features:

* Daily mode
* Trip mode
* Budget management
* Expense summaries
* Recent expense review
* Expense deletion
* Trip deletion

---

# Architecture

## Frontend

Telegram Bot

LINE Bot

## Backend

Render

Python Flask

## Database

Google Sheets

## API Layer

Google Apps Script Web App

## Hosting & Traffic Flow

Render hosts the Python Flask backend, with source code maintained in this GitHub repository. Flask receives Telegram and LINE webhooks and sends replies through their respective messaging APIs. Deployment commands and automatic deployment behavior depend on the Render service configuration, which is managed outside this repository.

1. A user sends a message through Telegram or LINE.
2. The messaging platform forwards an HTTPS webhook request to the application on Render.
3. Flask reads the message and builds a platform-specific user key. The LINE handler verifies the request's HMAC-SHA256 signature using the channel secret.
4. `command_aliases.py` normalizes supported command aliases before `app.py` routes the message.
5. The router selects Smart Shopping (`commands/shopping.py`), Expense & Budget Tracking (`commands/expenses.py`), Trip Management (`commands/trips.py`), or a utility handler.
6. When required, `exchange.py` fetches exchange rates from ExchangeRate-API at `open.er-api.com`. Separately, `sheets_api.py` sends JSON POST requests to a Google Apps Script Web App for Google Sheets operations.
7. The handler builds the response using formatting helpers for prices, totals, budgets, and bucket labels.
8. Flask sends the response through Telegram's Bot API or LINE's Messaging API for delivery to the user.

Google Sheets provides persistent storage for Taiwan reference prices, expenses, budgets, and trip records. Temporary interaction state in `state.py` holds the last item awaiting a Taiwan price, recent-expense selections, and pending expense or trip deletions. This state is held in Python dictionaries, is lost when the process restarts, and is separate in each application process.

The implemented webhook signature check applies to LINE. Telegram webhook secret-token validation is absent from the Flask handler. The Python Sheets client sends no application authentication header or shared-secret field; Apps Script access controls depend on its separately managed deployment.

## Architecture Diagram

The diagram shows message processing, external service calls, and outbound replies. The dashed GitHub link identifies the source repository used for the hosted application. Render deployment settings determine how source changes reach the service.

```mermaid
flowchart TD
    user["User"]
    telegram["Telegram Bot API"]
    line["LINE Messaging API"]
    github["GitHub source repository"]

    user -->|"Message"| telegram
    user -->|"Message"| line

    subgraph render["Render - Python Flask backend"]
        webhooks["Incoming webhook handlers"]
        router["Command Normalizer & Router"]
        shopping["Smart Shopping"]
        expenses["Expense & Budget Tracking"]
        trips["Trip Management"]
        reply["Format result and send reply"]

        webhooks --> router
        router --> shopping
        router --> expenses
        router --> trips
        shopping --> reply
        expenses --> reply
        trips --> reply
    end

    telegram -->|"HTTPS webhook"| webhooks
    line -->|"HTTPS webhook - HMAC-SHA256 check"| webhooks
    github -.->|"Source code for hosted application"| webhooks

    fx["ExchangeRate-API - open.er-api.com"]
    script["Google Apps Script Web App"]
    data[("Google Sheets - persistent data")]
    outbound["Telegram Bot API / LINE Messaging API"]
    delivered["User receives bot reply"]

    shopping -->|"exchange.py - fetch rates"| fx
    expenses -->|"exchange.py - fetch rates"| fx
    shopping -->|"sheets_api.py - JSON POST"| script
    expenses -->|"sheets_api.py - JSON POST"| script
    trips -->|"sheets_api.py - JSON POST"| script
    script <-->|"Read and write records"| data
    reply -->|"Outbound sendMessage / reply API call"| outbound
    outbound --> delivered
```

---

# Project Structure

```text
app.py

config.py
state.py

command_aliases.py

currency_utils.py
sheets_api.py
formatters.py

commands/
├── __init__.py
├── utility.py
├── shopping.py
├── expenses.py
├── trips.py

services/
(data reserved)

data/
(reserved)

exchange.py
evaluator.py

requirements.txt
```

# Google Sheets Tabs

## TaiwanPrices

Stores Taiwan reference prices.

Columns:

* Item
* Taiwan Price
* Updated Time

---

## Expenses

Stores expense records.

Columns:

* Timestamp
* User Key
* Trip Name
* Platform
* Item
* Currency
* Original Price
* Converted TWD

---

## Budgets

Stores budget by trip.

Columns:

* User Key
* Trip Name
* Budget TWD

---

## Trips

Stores trip information.

Columns:

* User Key
* Trip Name
* Active Flag

---

# Commands

## General

START

HELP

STATUS

RATE USD

RATE JPY

RATE CNY

---

# Module A – Smart Shopping

## Compare Price

Example:

AirPods Pro USD 199

Result:

* Converted TWD
* Taiwan Price
* BUY / NORMAL / DON'T BUY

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

## Quick Taiwan Price Save

TWPRICE 7490

---

# Module B – Expense Tracking

## Daily Mode

USEDEFAULT

All expenses are stored in:

Default

---

## Create Trip

NEWTRIP Japan Okinawa Jun 2026

---

## View Buckets

MYTRIPS

---

## Record Expense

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

BUDGET 30000

---

## View Expense Summary

EXPENSE

Alias:

EXP

SUMMARY

---

## Recent Expenses

RECENT

RECENT 20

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

TWD

JPY

USD

EUR

KRW

HKD

SGD

MYR

THB

VND

PHP

KHR

CNY

Supported aliases:

RMB

YUAN

人民幣

---

# Current Version

Version 2.1

Modules:

✅ Smart Shopping

✅ Expense Tracking

Upcoming:

🔜 Wishlist

🔜 OCR Receipt Capture

🔜 Daily Reports

🔜 Monthly Reports

🔜 Analytics Dashboard
