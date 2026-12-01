# Returns & Refunds Software QA Lab

**Can retrying a refund create a second ledger record?**

Built by **Anubhav Panwar**, this local FastAPI + SQLite + Jinja2 workbench models an e-commerce return and refund lifecycle where both the browser UI and JSON API share one transactional workflow: **a customer requests a return within 14 UTC days, a reviewer approves or rejects it, and recording a refund guarantees at most one ledger entry even under simultaneous retries or partial write failures.**

> **Demo Scope & Simulated Money:** All people, orders, and products are synthetic, Customer and Reviewer are predefined demo views, and amounts represent **simulated INR currency** stored as integer paise in one local SQLite database. Authentication, external payment gateways, and public deployment are outside this local portfolio scope.
>
> **CI Workflow Status:** GitHub Actions CI is configured at [.github/workflows/ci.yml](.github/workflows/ci.yml) (`quality-and-api` and `playwright-browser` jobs); a hosted remote CI run has **not yet been executed or verified** for this local working tree.

![Simulated Refund Receipt and Audit Timeline (1440px)](evidence/playwright-desktop-receipt-1440.png)

*Desktop (`1440×900`) Playwright capture of a persisted simulated refund receipt and audit timeline after same-key replay. See also the [Mobile (`390×844`) receipt capture](evidence/playwright-mobile-receipt-390.png) and [Desktop overview capture](evidence/desktop-overview-1440.png).*

## Proof Summary (Observed Results)

| Scenario | Layer & Method | Return Status | HTTP / UI Outcome | Durable SQLite Outcome |
|---|---|---|---|---|
| **Simultaneous same-key refund** | 2 `ThreadPoolExecutor` `TestClient`s + `threading.Barrier` | `REFUND_RECORDED` | One `201 Created` + one `200 OK` (identical `RFD-...` receipt, `INR 4,499.00`) | `1` row in `refunds` (`idempotency_key` preserved), `1` `REFUND_RECORDED` row in `audit_events` |
| **Audit-write failure rollback** *(controlled fault injection)* | Temporary SQLite `BEFORE INSERT` trigger aborting `REFUND_RECORDED` audit insert | Stays `APPROVED` on failure; `REFUND_RECORDED` on retry | Failed write returns `500`; removing fault and retrying same key returns `201 Created` | On failure: `0` `refunds` rows, `0` key reservations, `0` `REFUND_RECORDED` events; after retry: `1` row + `1` event |
| **Browser UI replay & reload** | Playwright Chromium (`1440×900`) on `ORD-1001` | `REFUND_RECORDED` | `Replay with original key` shows replay banner and identical `RFD-...` receipt after `page.reload()` | `1` `REFUND_RECORDED` entry in `ol.timeline` (`3` total audit events) |

## Quickstart (PowerShell on Windows)

1. **Install locked dependencies (Python 3.12 + `uv`):**
   ```powershell
   uv sync --locked --dev
   ```

2. **Seed an isolated demo database (recommended for fresh walkthroughs):**
   ```powershell
   $env:RETURNS_LAB_DB = "data/fresh_demo.db"
   uv run python -m app.seed --fresh
   ```
   *(Or omit `$env:RETURNS_LAB_DB` to seed the default `data/returns_lab.db`.)*

3. **Start the local workbench:**
   ```powershell
   uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
   - **UI:** `http://127.0.0.1:8000/`
   - **Swagger API Docs:** `http://127.0.0.1:8000/docs`
   - **Readiness Check:** `http://127.0.0.1:8000/health`

## Shortest Isolated Demo Walkthrough

Using a freshly seeded database (`ORD-1001` through `ORD-1005`):
1. Open `http://127.0.0.1:8000/` (**Overview**) and click **View orders** → **`ORD-1001`** (*Aarav Mehta*, `INR 4,499.00`).
2. Select *Item arrived damaged or broken* and click **Submit return request** (`REQUESTED`).
3. Click **Inspect in Review Queue** → **Approve return** (`APPROVED`) → **Record simulated refund** (`REFUND_RECORDED`, receipt `RFD-...`).
4. Click **Replay with original key** and refresh the browser: the replay banner appears and the exact same `RFD-...` receipt and single `REFUND_RECORDED` timeline entry remain persisted.
5. Inspect **`ORD-1003`** (delivered 18 days ago) to see the 14-day UTC cutoff lock, or reject **`ORD-1002`** to see terminal rejection blocking refunds and repeat returns.

## Automated QA Commands

```powershell
# Lint & formatting gates
uv run ruff check .
uv run ruff format --check .

# Fast non-browser API, eligibility, concurrency & rollback suite (24 tests; no browser needed)
uv run pytest tests -v --junitxml=test-results/non-browser-junit.xml

# Focused concurrency & controlled rollback suite (3 tests)
uv run pytest tests/test_r06_concurrency_and_rollback.py -v

# Provision Chromium & run repeatable Playwright browser + accessibility suite (7 tests)
uv run playwright install chromium
uv run pytest tests_browser -v --junitxml=test-results/browser-junit.xml --output=test-results/playwright-artifacts --tracing=retain-on-failure --screenshot=only-on-failure
```

## Seeded Reference Orders

| Order ID | Customer | Item | Amount | Initial Seed State | Purpose |
|---|---|---|---|---|---|
| `ORD-1001` | Aarav Mehta | Astra Mechanical Keyboard (Tactile) | `INR 4,499.00` | `ELIGIBLE` (2d ago) | Happy-path return → approve → refund → replay |
| `ORD-1002` | Priya Nair | Nilgiri Ceramic Pour-Over Set | `INR 1,850.00` | `ELIGIBLE` (5d ago) | Rejection walkthrough & terminal lock |
| `ORD-1003` | Rohan Kulkarni | Monsoon Weatherproof Laptop Sleeve | `INR 1,299.00` | `EXPIRED` (18d ago) | 14-day UTC cutoff verification (`R01`) |
| `ORD-1004` | Ananya Iyer | Kaveri Noise-Isolating Earbuds | `INR 3,299.00` | `ELIGIBLE` (3d ago) | Mobile (`390px`) flow & cross-key conflict |
| `ORD-1005` | Vikram Deshmukh | Solstice USB-C GaN Charger 65W | `INR 2,199.00` | `RET-1005` (`REQUESTED`) | Pre-seeded item ready in Review Queue |

## Documentation & Evidence Index

- [Workflow & HTTP Contract (R01–R06)](docs/CONTRACT.md) — Rules, state machine, error codes, HTTP examples
- [QA Regression & Concurrency Case Studies](docs/QA_REGRESSION.md) — `R01`–`R06` traceability, barrier concurrency, controlled fault-injection rollback
- [Playwright Browser & Accessibility QA](docs/BROWSER_QA.md) — `B01`–`B04`, keyboard, reduced-motion, `axe-core`, and CI artifact commands
- [Release Review & Portfolio Handoff](docs/RELEASE_REVIEW.md) — Local GO verdict, hosted CI status, contrast follow-up, and interview pitch/demo kit
- [Milestone 1 Smoke Report](docs/SMOKE_REPORT.md) — Initial build verification log
- [GitHub Actions CI Workflow](.github/workflows/ci.yml) — Locked `uv`, Ruff, API/SQLite, and Linux Playwright gates

## Project Structure

```text
.github/workflows/ci.yml  # Two-job CI workflow (quality-and-api + playwright-browser)
app/                      # FastAPI entry point, SQLite schema/transactions, shared workflow, Jinja UI & CSS
docs/                     # Contract, regression evidence, browser QA, smoke report, release review
evidence/                 # Retained desktop (1440px), tablet (768px), and mobile (390px) screenshots
tests/                    # 24 fast non-browser tests (API, UTC boundaries, SQLite concurrency & rollback)
tests_browser/            # 7 isolated Playwright Chromium tests (B01–B04 + keyboard, reduced-motion, axe-core)
```
