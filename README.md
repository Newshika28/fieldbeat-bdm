# FieldBeat

FieldBeat gives Business Development Managers (BDMs) a phone-friendly ranked outlet beat, a quick shop brief, and a short visit checklist. Managers get a territory summary, flagged visit review, and a follow-up queue. It is a local FastAPI and SQLite app with a single-page vanilla JavaScript frontend styled with Tailwind CSS from its CDN.

## Quick start

Use Python 3.10 or newer from the project folder. Python 3.10 is required by the `str | None` type syntax in `seed.py`. A working `pip` and an internet connection are needed when packages have to be installed.

The launcher command is:

```bash
python run.py
```

`run.py` checks for and installs `fastapi`, `uvicorn`, and `pydantic`; uses an existing `fieldbeat.db` if present; otherwise runs `seed.py`; then starts Uvicorn at `http://127.0.0.1:8000` and opens that address in the default browser. Stop the server with `Ctrl+C`. If the browser opens before the server is ready, refresh the page.

**Fresh-machine dependency caveat:** `seed.py` imports `pandas`, but `requirements.txt` and the launcher's dependency check do not include it. If `pandas` is not already installed and `fieldbeat.db` is absent, the launcher will fail while seeding. Install it once before launching:

```bash
python -m pip install pandas
python run.py
```

So the app starts with one command after that prerequisite, but the repository as it stands does not provide a fully one-command clean Python setup. There is no hosted app or live link in this repository; it is intended to run locally.

With Python and `pip` ready, a normal first setup should fit within 15 minutes; the local seed build is small, while package download time depends on the network.

The launcher reuses an existing database and does not refresh it from CSVs. To rebuild the data, remove `fieldbeat.db` and run the launcher again; `seed.py` also rebuilds the database when run directly from the project folder.

## Demo accounts

| Username | Password | Access |
| --- | --- | --- |
| `manager` | `manager123` | Manager overview |
| `BDM001`–`BDM012` | `bdm123` | The matching BDM workspace and assigned territory |

There is no public signup page: this is an internal B2B field tool, and the demo accounts are created by the API at startup from the manager account and BDM records. These shared demo passwords are for local demonstration only.

## What is implemented

- **BDM workspace:** choose a BDM territory (locked to the signed-in BDM), view the ranked beat, open an outlet brief with billing history and recent visit records, complete an outlet-type checklist, and save a visit with outcome, purpose, duration, and remarks.
- **Shared-location check:** outlets with the same rounded coordinates are shown as peers. The BDM manually selects the storefront; this is not GPS verification.
- **Manager view:** outlet counts by status and 6-month value, visit totals and trust flags by BDM, the top quiet outlets, a follow-up queue, and a filterable flagged-visit list.
- **Authentication:** the API issues bearer tokens at login. The browser keeps the token in local storage; BDM API calls are restricted to that BDM's assigned beat and primary outlet records, and manager endpoints require a manager account.
- **API:** `/api/auth/login`, `/api/auth/logout`, `/api/auth/me`, `/api/bdms`, `/api/bdms/{bdm_code}/beat`, `/api/outlets/{outlet_code}`, `/api/visits`, `/api/manager/overview`, and `/api/manager/anomalies`.

## What I assumed

- The source `visit-log.csv` records are historical and are not proof of a location-verified visit. They are loaded with `source = historical_csv` and `cluster_confirmed = 0`.
- An outlet is **Never Billed** when its 6-month total is zero; **Quiet** when its 6-month total is positive and its latest-month value is zero; otherwise it is **Active**.
- Shared-location clusters are formed by rounding latitude and longitude to four decimal places and grouping identical pairs. The code describes this as roughly an 11-metre scale; it is a proximity heuristic, not evidence that two shops share a wall.
- “Rapid-fire” means consecutive visits by the same BDM are less than five minutes apart. Historical and new visits can both have anomaly flags.
- Outlet assignment is based on a case-insensitive town-to-territory match. The seed script normalizes `Madras` to Chennai and `Trichy` to Tiruchirappalli.
- Priority scores use code-defined weights: +45 for Quiet or +20 for Never Billed; +25 for a month-over-month drop of at least 30%; +20 at ₹15 lakh of 6-month value or +10 at ₹5 lakh; +5 for a shared-coordinate cluster; and +5 for missing GPS, capped at 100. These weights are implementation choices, not confirmed policy.
- Territory assignment only normalizes `Madras` and `Trichy` before matching towns to BDM territories. In the supplied data, `Cbe`, `Mdu`, `Nellai`, `Tanjore`, and `Tiruppur` do not match a territory and leave 103 outlets without an assigned BDM.
- SQLite is stored locally in `fieldbeat.db`. Demo passwords are fixed in `main.py`; this is not a production credential setup.

### Open questions for business confirmation

- Should the four-decimal coordinate grouping be treated as a shared-wall signal, and how should a BDM handle a peer assigned to another territory?
- Are the Active, Quiet, and Never Billed definitions and the priority-score weights suitable for field planning?
- Who should own outlets whose town does not match a BDM territory?
- What information and timing should be required for follow-ups, and who closes them?
- What session lifetime and production identity/password policy are required?

## What I left out

- Public registration and an admin UI for creating or managing users.
- Offline use, queued visits, and later sync; the frontend depends on live API requests.
- Live GPS capture, GPS-based visit proof, camera or QR scanning, and photo uploads.
- A closed-loop follow-up workflow with owners, due dates, status changes, and closure history. The manager view only lists visits matching the follow-up query.
- A hosted deployment or public live link.
- An automated test suite; the repository contains data-inspection helpers, not application tests.
- Production security and database hardening. In particular, the included accounts use fixed demo passwords and the API uses local SQLite.

## What I would do next

1. Add a real outlet identity check for shared locations, such as a QR code tied to the outlet, with a clear fallback when scanning is unavailable.
2. Add offline-first visit capture and sync conflict handling for field use with unreliable connectivity.
3. Turn follow-ups into owned actions with due dates, reminders, status, and closure history.
4. Add manager tools for user access, territory assignment, and credential management.
5. Harden production authentication, secrets, session expiry, database deployment, backups, and audit logging.
6. Add automated tests for seeding, API permissions, visit flags, and the key browser flows.

## Data findings

Counts below were verified by rebuilding a temporary database from the four checked-in CSVs with `seed.py`:

| Measure | Count |
| --- | ---: |
| BDMs | 12 |
| Outlets | 820 |
| Active outlets | 279 |
| Quiet outlets | 213 |
| Never Billed outlets | 328 |
| Historical visits | 5,904 |
| Flagged visit records | 1,760 |
| Shared-coordinate clusters | 20 |
| Outlets in shared-coordinate clusters | 40 |
| Outlets without a matched BDM assignment | 103 |
| Monthly billing rows | 2,142 |

The billing data spans six months, from `2026-02` through `2026-07`. A flagged visit may have more than one anomaly flag, so the flagged-visit total is a count of records, not a sum of anomaly categories.

## Repository files

- `main.py` — FastAPI app, bearer-token auth, SQLite queries, and API routes.
- `index.html` — single-file frontend served at `/`.
- `seed.py` — imports and normalizes CSV data, derives outlet status, priority, coordinate clusters, and historical visit flags, then rebuilds `fieldbeat.db`.
- `run.py` — local launcher.
- `requirements.txt` — currently lists `fastapi`, `uvicorn`, and `pydantic`; it omits the `pandas` dependency used by `seed.py`.
- `bdms.csv`, `outlets.csv`, `billing-monthly.csv`, `visit-log.csv` — source data used by the seed script.
- `check_missing.py`, `profile_data.py` — exploratory scripts for checking data completeness, profiles, and patterns; they are not run by the launcher. They use `pandas`, and `profile_data.py` also imports `numpy`.
