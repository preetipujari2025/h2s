# MediSync AI

**Medicine supply intelligence for a hospital network — a working, offline-capable demo.**

## The problem

Hospitals often run out of essential medicines at one facility while another facility holds surplus stock that will expire before it can be used. Manual stock registers, separate purchase files and spreadsheet forecasts make it hard to see those shortages and surpluses in time. MediSync AI is a working demo that forecasts demand, flags stockouts and expiry waste, proposes safe transfers, and turns the remaining gaps into purchase orders.

## What the demo shows

| Need from the problem statement | Page in the app | API behind it |
|---|---|---|
| See current stock, consumption and network health | **Overview** | `GET /api/summary`, `GET /api/dashboard/overview`, `GET /api/alerts` |
| Predict which facility/medicine will run out and when | **Stockout Predictions** | `GET /api/predictions/stockout`, `GET /api/explain/stockout/{facility_id}-{medicine_id}` |
| Find near-expiry batches and expected waste (FEFO) | **Expiry Intelligence** | `GET /api/predictions/expiry`, `GET /api/predictions/expiry/summary`, `GET /api/explain/expiry/{batch_id}` |
| Find reusable surplus and move it safely | **Surplus**, **Redistribution** | `GET /api/predictions/surplus`, `GET /api/transfers`, `POST /api/transfers/generate`, `POST /api/transfers/{id}/approve`, `POST /api/transfers/{id}/reject` |
| Plan purchases for the gaps redistribution cannot cover | **Procurement** | `GET /api/procurement/recommendations`, `GET /api/procurement/by-supplier`, `POST /api/procurement/generate`, `POST /api/procurement/{id}/approve` |
| Ask why a decision was made / ask plain questions | **AI Insights**, **Why?** buttons | `GET /api/explain/{kind}/{key}`, `POST /api/ask` |
| Test demand and lead-time scenarios | **Guided Demo** → “What if…?” | `POST /api/whatif` |
| Show the before/after value of the platform | **Guided Demo** → “Before vs after” | `GET /api/impact` |
| Respect roles and keep an audit trail | Sidebar role switch, **Audit Log** | `X-Role` header on decisions, `GET /api/audit-log` |
| Show whether the forecast is any good | **Stockout Predictions** → accuracy card | `GET /api/predictions/accuracy` |
| Demo the whole story in seven steps | **Guided Demo** | Uses the APIs above; `POST /api/demo/reset` restores clean data |

### Screenshots

All screenshots are from the production build served by FastAPI.

![Overview](docs/screenshots/overview-laptop.png)

![Stockout predictions](docs/screenshots/stockout.png)

![Expiry intelligence](docs/screenshots/expiry.png)

![Procurement](docs/screenshots/procurement.png)

![Guided demo result — partly fixed Cetirizine transfer](docs/screenshots/guided-demo-partial.png)

![Map with tiles blocked: markers, routes and fallback remain](docs/screenshots/offline-map.png)

## Run it with one command

Prerequisites: **Python 3.9+** and **Bun** (or npm). The demo is tested on Python 3.9 on Windows and is written to work the same way on macOS/Linux.

```bash
# Windows
py -3 run.py

# macOS / Linux
python3 run.py
```

The first run creates `backend/.venv`, installs the pinned backend requirements, installs the frontend packages and builds `frontend/dist`. Later runs reuse them. The script prints:

```
================================================================
  MediSync AI is ready
  Open: http://127.0.0.1:8000
  API docs: http://127.0.0.1:8000/docs
  Press Ctrl+C to stop.
================================================================
```

Open **http://127.0.0.1:8000**. The built frontend and the API are served by **one FastAPI process**; there is no second server to start. After changing frontend code, run `py -3 run.py --rebuild` (or delete `frontend/dist`).

**Login-free role switch:** use **Acting as** at the bottom of the sidebar. `Viewer` can read everything but cannot approve; `Authorised Personnel` can approve transfers/orders and reset the demo. This is a demo convenience, not real authentication.

**Offline:** after the first dependency install and build, the app needs no internet. Fonts and Swagger UI assets are local; map tiles are optional decoration. If tiles fail, the map shows a grid, facility markers, transfer routes and the notice “Map tiles unreachable — facility markers and transfer lines are still live.” Template explanations are the default. An optional Claude rewrite is used only when `ANTHROPIC_API_KEY` is configured.

**API docs:** `http://127.0.0.1:8000/docs` and `http://127.0.0.1:8000/openapi.json`. Swagger UI is served from local files, so it also works offline.

## Tests

```bash
cd backend
./.venv/Scripts/python.exe -m unittest discover -s tests   # Windows
# .venv/bin/python -m unittest discover -s tests           # macOS/Linux
```

To rebuild the simulated database without starting the server, run `cd backend` and then `./.venv/Scripts/python.exe -m app.seed` on Windows (or `.venv/bin/python -m app.seed` on macOS/Linux). Startup does this automatically when the database is missing or damaged.

The suite covers all five core features (stockout prediction, expiry intelligence, redistribution, procurement planning, AI explanations), plus API consistency, plain-language validation errors, startup data safety and a two-second API budget. The demo dataset is seeded **once per test class** and each test gets a fast copy through SQLite’s backup API, so the suite runs **81 tests in about 84 seconds** instead of the original **76 tests in 118.7 seconds** without weakening assertions. A dedicated test compares the optimized confidence score with `statistics.pstdev` on flat, rising, noisy and all-zero series.

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│ Browser — React 18 + Vite production build (frontend/dist)  │
│ Sidebar pages · Guided Demo · role switch · local Swagger   │
└───────────────────────────┬──────────────────────────────────┘
                            │ same-origin HTTP
┌───────────────────────────▼──────────────────────────────────┐
│ FastAPI — one process (backend/app/main.py)                  │
│                                                              │
│  startup: bootstrap → integrity/emptiness check → seed       │
│                                                              │
│  dashboard + alerts                                          │
│  predictions: stockout · expiry · surplus · accuracy         │
│  redistribution + procurement workflow                       │
│  demo: reset · what-if · impact (SQLite backup copies)       │
│  AI: template explainer (+ optional Claude rewrite)          │
│  audit log · validation handlers · static /docs and /        │
└───────────────────────────┬──────────────────────────────────┘
                            │ SQLAlchemy
┌───────────────────────────▼──────────────────────────────────┐
│ SQLite — backend/medisync.db                                 │
│ 8 facilities · 25 medicines · 379 batches · 36,000 rows      │
└──────────────────────────────────────────────────────────────┘
```

The database is created and seeded automatically when missing, empty or damaged. On a first start it contains no pending transfers, purchase orders or audit entries.

## How the algorithms work (in plain words)

### Weighted average demand
For each facility and medicine, take the last 30 days of consumption. Recent days count more: the newest day weighs 1.5× the oldest, with weights rising in a straight line. Divide by the total weight to get average units per day. This reacts faster to a rising ward than a simple 30-day average.

### Trend
A Holt double-exponential smoother (level α = 0.4, trend β = 0.1) tracks whether daily use is drifting up or down. The trend is used in procurement planning, but the displayed days-of-cover deliberately uses the steadier weighted average.

### Days of cover and risk
`days of cover = current usable stock ÷ weighted daily demand`. Risk is **CRITICAL** at 5 days or less, **HIGH** at 10 or less, **MEDIUM** at 20 or less, otherwise **LOW**. A pair also “runs out before a delivery could arrive” when its cover is shorter than the supplier lead time. Expired batches are excluded from usable stock.

### FEFO expiry intelligence
FEFO means **first-expire, first-out**. For every batch, the demo asks how many units the facility’s forecast demand can consume before that batch’s expiry date. Units left over are the expected waste. Batches within 90 days are brought forward; already-expired stock is reported separately and never counted as usable cover.

### Donor ranking for redistribution
For a shortage, every other facility holding the same medicine is considered. A donor must be within **25 km**, keep **45 days** of its own cover after donating, and have stock that survives the trip. Units that would expire unused at the donor are “free” to give away and are ranked first. Remaining candidates are sorted by distance, then deepest cover. The transfer quantity is the smallest of: the recipient’s need to reach 30 days, the donor’s surplus, an equal share when several facilities need the same medicine, the 100-unit transport cap, and the batch’s available quantity. Delivery time is `distance ÷ 25 km/h + 2 hours` handling.

### Reorder point for procurement
For each facility/medicine pair:

```
required   = daily demand × (30-day cover + 7-day safety stock)
             + positive trend × 15 days
gap        = required − current stock − approved incoming orders
order qty  = gap − promised incoming transfers − expiring waste
order by   = today + ceil(days until stockout) − supplier lead time
```

The order date is never earlier than today. An order is **URGENT** when stock runs out before a delivery could arrive or the last sensible order date has passed; **HIGH** and **MEDIUM** follow the next 7 and 14 days.

### What-if
The what-if endpoint first makes a private copy of SQLite with SQLite’s native backup. It scales historical consumption by the demand change and adds the supplier delay to every lead time, then reruns the stockout, transfer and procurement logic on that copy. Nothing is saved. A 0% / 0-day scenario therefore reproduces the current state exactly — the automated consistency test checks this.

### Impact
Impact also works on a private copy. It records the “without platform” state, generates and applies every pending transfer and draft order on the copy, and records the “with platform” state. The difference is reported as stockouts avoided and rupees of expiry waste avoided. Transfers that add cover but still leave less cover than the lead time are counted as **partly fixed** and the summary says a supplier order is still needed.

### Forecast accuracy
The backtest hides four separate 14-day windows, trains on the 30 days before each, and compares the app’s weighted average with a plain 30-day average and a damped-trend variant. The accuracy card shows mean absolute percentage error and the share of predictions within 20%.

## Assumptions

- Donor keeps **45 days** of cover after a transfer.
- Maximum delivery distance is **25 km**.
- Transit is **25 km/h** plus **2 hours** handling.
- Procurement keeps **7 days** of safety stock on top of **30 days** of cover.
- Near-expiry means within **90 days**; already-expired stock is separate.
- One transfer carries at most **100 units**.
- Risk thresholds are 5 / 10 / 20 days as above.
- Costs are in Indian rupees; the demo dataset is Bengaluru facilities.

## The simulated data

The seed is deterministic and represents **8 Bengaluru facilities**, **25 essential medicines**, **180 days** of daily consumption (36,000 rows), and **379 inventory batches**. The core demo scenario is deliberately designed around medicines X, Y and Z:

| Medicine | A · Victoria Hospital | B · Bowring & Lady Curzon | C · St. John’s Medical College |
|---|---|---|---|
| **X · Amoxicillin 500 mg** | 5 units · 3.9 days · CRITICAL | 100 units · 58.8 days · LOW (40.5 units projected to expire) | 20 units · 25.0 days · LOW |
| **Y · Ibuprofen 400 mg** | 80 units · 80.0 days · LOW | 10 units · 10.0 days · HIGH | 15 units · 7.5 days · HIGH |
| **Z · Cetirizine 10 mg** | 20 units · 6.7 days · HIGH | 15 units · 7.5 days · HIGH | 120 units · 60.0 days · LOW |

The Z row is the “partly fixed” case: St. John’s can spare 15 units for Victoria. After approval Victoria has 35 units (11.7 days) against a **12-day** supplier lead time, so the result page says **Partly fixed** and a supplier order is needed for the rest. **Cetirizine at Victoria is deliberately designed to demonstrate this partly-fixed shortage followed by a supplier order**; it is not an accident of the seed. The X case is the fully fixed walkthrough; Y illustrates a shortage with no same-city donor that passes the rules.

## Validation, errors and speed

- Invalid enums and filters return plain `400` messages, missing IDs return `404`, and malformed request bodies return a single readable `422` field message. Stack traces stay in the server log.
- The general error handler returns `Something went wrong on the server. Please retry.` instead of a traceback.
- The impact simulation was the slowest endpoint (about 3.0s). SQLite’s native backup copy, a versioned prediction cache and computing what-if demand as a multiplier reduced the slowest measured calls to about **1.0–1.7s** (impact), **1.6s** (what-if) and **1.5s** for the whole home page with all five API calls. API calls are covered by an automated **<2s** budget test.
- If the SQLite file is empty or corrupt at startup, it is rebuilt and re-seeded automatically. A fresh seed has no pending decisions.

## Honest limitations

- This is a **statistical forecast** (weighted moving average + Holt trend), not deep learning. It does not know about epidemics, holidays, patient mix or clinical guidelines.
- The role selector is **not real login or RBAC**. The API accepts the demo role header from the client; a production system would use authenticated sessions and server-side authorisation.
- Transport is a simple distance/speed/handling model, not live routing or traffic.
- All data is **simulated**. It is not hospital data and must not be used for clinical or purchasing decisions.
- The optional Claude rewrite mode was **not tested live** in this environment. Template explanations are the default and are covered by tests; the rewrite path requires the user’s own API key.
- SQLite and one FastAPI process are appropriate for a demo, not for multi-user production concurrency.
- Forecast accuracy is a backtest on simulated data, not clinical validation.
- Map tiles come from OpenStreetMap when online; the offline mode intentionally shows a grid with markers and routes instead.

## Future scope

- Integrate with real hospital/HIS inventory and consumption systems.
- Replace the statistical baseline with Prophet or LSTM models and richer seasonality.
- Add IoT shelf sensors for real-time stock counts.
- Use live traffic, route optimisation and cold-chain data for transfers.
- Connect supplier APIs for live prices, lead times and purchase orders.

## Verification checklist

**Verified in a browser (production build, Chromium):**

- Started the built app with the single FastAPI process and walked a clean reset.
- Guided Demo all seven steps; Amoxicillin fully-fixed result; Cetirizine St. John’s → Victoria transfer shows **11.7 days vs 12-day lead time**, “Partly fixed”, and a supplier order is needed.
- Clicked all 13 sidebar pages; no browser console errors and no failed local API requests.
- Checked 1366×768 and 390×844: no page-level horizontal overflow; the heatmap scrolls inside its own container; the procurement busy-label bug was found and fixed.
- Blocked every non-localhost request with a temporary service worker: 8 markers, 11 transfer routes, direction arrows and the tile fallback stayed visible.
- `/docs` and `/openapi.json` return 200; `/docs` loads local Swagger UI assets.
- Confirmed the one-command ready message and address, and the “Simulated data for demonstration” banner on every page.

**Tested only by automated tests:**

- All five core feature suites, API cross-view consistency after a clean reset, plain-language validation errors, and the two-second API budget.
- The suite runs **81 tests in about 84 seconds** (baseline was 76 tests in 118.7 seconds), including the confidence-score/`pstdev` equivalence test.

**Not verified:**

- Real login, sessions, RBAC or multi-user concurrency.
- A live Claude rewrite request.
- Real hospital data, supplier APIs or cold-chain integration.
- Browsers other than the packaged Chromium; physical phone hardware and touch gestures; production hosting or deployment.
- The empty/corrupt startup repair was verified manually with a temporary SQLite file, not added as an automated test.

## Repository layout

```
backend/
  app/
    main.py            FastAPI routes, static hosting, error handlers
    bootstrap.py       startup health check and automatic reseed
    generator.py       deterministic demo data
    demo.py            reset, what-if, impact
    dashboard.py       overview cards
    predictions/       stockout, expiry, redistribution, procurement, surplus, accuracy
    ai/                template explanations and optional Claude rewrite
    tests/             unittest suites, including cross-view consistency
  requirements.txt     pinned backend dependencies
run.py                 one-command launcher (Windows/macOS/Linux)
frontend/              React + Vite + Tailwind + Leaflet
docs/screenshots/      README screenshots
```
