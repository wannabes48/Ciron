# Ciron — POS & business management for Kenyan retail and wholesale shops

Multi-tenant SaaS: every business gets its own account, served at `<shop>.ciron.co.ke`, with its own
products, prices, tax settings, branches, staff and payment methods. The public website (home, pricing,
contact, legal) is served from `ciron.co.ke`.

| Layer | Tech |
|---|---|
| Backend | Django 6 + Django REST Framework, JWT (SimpleJWT), Django Channels (WebSockets) |
| Database | PostgreSQL in production (`DATABASE_URL`), SQLite fallback for local dev; Redis for live updates/cache |
| Frontend | React 19 + Vite + Tailwind CSS 4, Recharts, lucide icons, ZXing (camera scanning), IndexedDB (offline till) |
| Documents | ReportLab (PDF), openpyxl (Excel) |
| Integrations | Safaricom Daraja (STK Push, C2B), KRA eTIMS (OSCU), Africa's Talking SMS, WhatsApp Cloud API, SMTP |

## Quick start (local)

```powershell
# Backend
cd backend
.venv\Scripts\Activate.ps1          # or: python -m venv .venv; pip install -r requirements.txt
copy .env.example .env
python manage.py migrate
python manage.py seed_demo          # shop "demo", users owner / cashier, password demo1234
python manage.py runserver          # ASGI (daphne): HTTP + WebSockets on :8000
python manage.py run_jobs --loop    # optional, second terminal: alerts, summaries, eTIMS retries

# Frontend (another terminal)
cd frontend
npm install
npm run dev                         # http://localhost:5173 (proxies /api, /ws, /media to :8000)
```

Website at http://localhost:5173. Sign in at `/login` with shop `demo`, user `owner` (or `cashier`), password
`demo1234`. Platform console: `python manage.py create_platform_admin <name>` then `/platform/login`.

Tests: `cd backend; python manage.py test tests` — 47 end-to-end API tests (tenancy, RBAC, pricing, checkout,
credit, returns, purchasing, wholesale orders, PDFs/exports, M-Pesa, eTIMS, serials, jobs, backup/restore,
offline sync, WebSockets, billing).

Production: see [DEPLOY.md](DEPLOY.md) (Docker Compose: Postgres, Redis, API, worker, nginx with wildcard TLS,
nightly dumps).

## Modules

- **Public website** (`frontend/src/site/`): home with the receipt-printer checkout demo, pricing, contact form
  (`POST /api/public/contact/`, read in the platform console), terms, privacy, refunds, cookies.
- **POS**: search, USB/Bluetooth and **camera** barcode scanning, product grid by category / top sellers,
  retail + wholesale pricing, packs (carton/dozen), discounts, VAT, split payments, **M-Pesa STK push** and
  incoming paybill payments, credit within limits, hold/resume, quotations, receipts with **eTIMS QR**, shifts,
  **serial/IMEI capture**, keyboard shortcuts, and an **offline mode** (catalogue cached in IndexedDB, sales
  queued and synced idempotently, app shell cached by a service worker).
- **Wholesale orders**: sales orders priced by the engine, proforma invoice PDF, partial deliveries, each
  delivery invoiced (tax invoice PDF) and recorded on a delivery note PDF with signature lines, close short,
  convert quotations to orders, stock availability per line.
- **Purchasing**: purchase orders, submit, receive in parts with batches/expiry/serials, actual invoice prices,
  supplier invoice no./date, landed cost (transport spread), pay on receipt or later, returns to supplier, close
  short, pending/overdue tracking, delivery (GRN) history, PO PDF.
- **Inventory**: immutable stock ledger, FEFO batches, adjustments with approval, transfers, stocktakes,
  reorder suggestions, serial-number look-up.
- **Customers & suppliers**: credit limits, terms, aging, statements (PDF), SMS reminders, loyalty, supplier
  balances and payments.
- **Expenses**: categories, receipts, approval, **recurring expenses** created automatically.
- **Reports**: dashboard (live-updating), sales by any dimension, P&L, inventory, cashier cash-up; export to
  **CSV, Excel and PDF**.
- **Notifications**: bell in the app plus email / SMS / WhatsApp: low stock, expiry, overdue debts (weekly),
  daily summary at a chosen hour, recurring bills, customer debt reminders.
- **KRA eTIMS**: device initialisation, every sale and credit note signed via OSCU, retries with back-off,
  CU invoice number + QR on receipts and invoices.
- **Billing**: plans (Starter / Growth / Wholesale / Enterprise), 14-day trial with everything unlocked, plan
  limits and features, read-only after expiry (data always viewable and exportable), payments via Ciron's
  paybill matched automatically by shop address.
- **Backup**: owners download a full ZIP of their shop and can restore it into a new shop (IDs remapped).
- **Platform console**: shops, subscription status, MRR, payments, suspend/activate, extend trials, website
  enquiries.

## Architecture notes

**Tenancy.** Shared database; every tenant table has a `business` FK (`core.TenantModel`). The tenant comes from
the authenticated user; the subdomain (Host or `X-Business`) must match. Related-object fields are scoped
(`TenantModelSerializer`, `TenantPKField`). Third-party credentials are encrypted at rest (`core.crypto`).

**Pricing engine** (`catalog/pricing.py`): customer price → quantity tier → wholesale → retail; minimum price
enforced. The offline till carries a JavaScript copy (`frontend/src/lib/offlinePricing.js`); the server
re-prices every synced sale.

**Stock** only changes through `inventory.services.move_stock()`. **Sales** through `sales.services.checkout()`
(also used to invoice wholesale deliveries). Checkout is idempotent by `client_id`.

**Jobs** (`notify/jobs.py`) are idempotent per period (`JobMark`), so the worker can restart freely.

**Live updates**: `core.live.broadcast()` after commit → Channels group per shop → `ciron:live` browser events.

## API map (all under `/api/`)

`auth/*` · `settings` · `branches` · `users` · `shifts` · `categories|brands|units` ·
`products` (+ `pos_search|pos_catalog|offline_catalog|quote|import_csv|export_csv|upload_image`) · `customer-prices` ·
`stock/movements|batches|serials|adjustments|transfers|stocktakes|insights` · `customers` · `suppliers` ·
`sales` (+ `checkout|price_preview|held|void|return|receipt`) · `payments` · `returns` ·
`sales-orders` (+ `preview|edit|confirm|dispatch|deliveries|availability|close|cancel|from-quotation`) · `deliveries` ·
`purchase-orders` (+ `submit|receive|return|close|cancel|receipts|summary`) · `expenses` · `expense-categories` ·
`documents/<invoice|quotation|proforma|delivery-note|purchase-order|statement>/<id>/` ·
`reports/dashboard|sales|profit-loss|inventory|cashiers` (`?export=csv|xlsx|pdf`) ·
`mpesa/config` · `mpesa/transactions` (+ `stk`) · `etims/config` · `etims/invoices` (+ `send|send_all`) ·
`notifications` · `notifications/settings` · `messages` (+ `remind_customer|run_now`) · `backup` · `billing` ·
`platform/*` · `public/contact` · hooks: `hooks/pay/<token>/stk|c2b/confirm|c2b/validate`, `hooks/billing/<token>/` ·
WebSocket: `/ws/live/?token=<access>`

## POS keyboard shortcuts

F2 search/scan · Enter add · `12*barcode` add 12 · F3 customer · F4 wholesale toggle · F6 hold · F7 resume · F8 sale
discount · F9 pay · +/− quantity · ↑/↓ select line · Del remove · Esc clear.

## Before launch

- Fill the placeholders in `frontend/src/site/config.js` (company name, phone, WhatsApp, address).
- Have an advocate review the legal pages (`frontend/src/site/Legal.jsx`).
- Ciron must be approved by KRA as an eTIMS (OSCU) integrator before shops use eTIMS live.
- WhatsApp alerts outside a 24-hour conversation need approved Meta message templates.
