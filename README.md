# Max Crosslist

An iPhone app that turns photos of an item into finished eBay and Depop listings: AI identifies the item,
you type the measurements once, and it crosslists to both marketplaces. When the item sells on one, the
other listing is taken down.

```
ios/        SwiftUI iPhone app (+ Share Sheet extension, unit tests, XcodeGen project file)
backend/    Python API server: AI, marketplace integrations, sold-item sync, push notifications
docs/       Setup, credentials, deployment, building from Windows, costs, testing status
.github/    Cloud builds: backend tests, iOS build on a hosted Mac, TestFlight upload
```

## How it fits together

```
iPhone app  ──HTTPS + app token──▶  your server  ──▶  ChatGPT (vision + writing)
 (photos, review, tap Crosslist)        │        ──▶  eBay APIs (listings, orders, comps)
                                         │        ──▶  Depop Selling API (listings, orders, webhooks)
                                         └─ background sync loop ──▶ Apple push notifications
```

The server exists for three reasons: API keys never live in the app, sold-item sync keeps running while the
phone is locked, and marketplaces need a public HTTPS address to fetch photos and send webhooks.

## Start here

0. [docs/SIDELOAD.md](docs/SIDELOAD.md) – **the simple route**: free sideload, server on your own PC.
1. [docs/SETUP.md](docs/SETUP.md) – the whole path from zero to a listing, in order.
2. [docs/CHATGPT-SIGNIN.md](docs/CHATGPT-SIGNIN.md) – use your ChatGPT plan instead of an API key.
2. [docs/CREDENTIALS.md](docs/CREDENTIALS.md) – getting ChatGPT (OpenAI), eBay, Depop and Apple keys.
3. [docs/BUILD-IOS.md](docs/BUILD-IOS.md) – building and installing the app from a Windows PC.
4. [docs/STATUS.md](docs/STATUS.md) – what is tested, what is not, and what needs marketplace approval.
5. [docs/COSTS.md](docs/COSTS.md) – monthly running costs.

## What works without any marketplace approval

Photo capture and editing, AI identification, the measurement screen, both generated listings, AI price
estimates, inventory, sales tracking, the dashboard, and the **manual workflow**: one-tap copy of each
field, open the marketplace, paste, then mark it listed.

Automatic publishing, verified price comparisons, sold detection and automatic removal switch on per
marketplace as soon as its keys are added. No code changes are needed.

## Running the server locally (Windows)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
copy .env.example .env   # then fill in APP_API_TOKEN and OPENAI_API_KEY
.venv\Scripts\python -m pytest -q
.venv\Scripts\python -m uvicorn app.main:app --port 8000
```

## Adding another marketplace later

Write one class in `backend/app/marketplaces/` that implements `Marketplace` (see `base.py`), register it in
`backend/app/marketplaces/__init__.py`, and add a case to the `Marketplace` enum in `ios/MaxCrosslist/Core/Models.swift`.
Publishing, duplicate prevention, sold sync and the manual workflow are marketplace-agnostic.
