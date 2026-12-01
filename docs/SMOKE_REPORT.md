# Smoke & Verification Report — Milestone 1

- **Date (UTC):** `2026-11-29`
- **Workspace Root:** `D:\projects\Software QA Lab`
- **Revision / Git State:** Initial local repository (`git init`, uncommitted working tree)
- **Local Server URL:** `http://127.0.0.1:8000/`

## 1. Automated Verification Summary

| Check | Command | Outcome | Notes |
|---|---|---|---|
| Dependency sync | `uv sync --python 3.12` | **Pass** | Installed 32 packages in `.venv` (`CPython 3.12.10`) |
| Lint check | `uv run ruff check .` | **Pass** | `All checks passed!` |
| Format check | `uv run ruff format --check .` | **Pass** | `18 files already formatted` |
| Unit & Integration Suite | `uv run pytest -v` | **Pass** | `20 passed` in `4.88s` (isolated `tmp_path` SQLite DBs + `FixedClock`) |
| Idempotent Seed CLI | `uv run python -m app.seed` (x2) | **Pass** | First run `+5` orders, `+1` return; second run `+0` orders, `+0` returns |
| Live HTTP Smoke Walkthrough | `uv run python .../http_smoke.py` against `http://127.0.0.1:8000` | **Pass** | Verified `/health` (`200`), `/docs`, `/static/styles.css`, `/static/app.js`, `/`, `/orders`, `/orders/ORD-1001..1003`, `/review`, `/review/RET-1005`, `ORD-1003` 409 expiry, `ORD-1001` return -> approve -> refund (`RFD-D8BC135296`, `INR 4,499.00`) -> same-key replay -> refresh persistence, and `ORD-1002` rejection |
| Browser UI & Viewport Screenshots | Chrome DevTools (`browser` subagent) at `1440px`, `768px`, `390px` | **Not run (Blocked)** | Chrome remote debugging was unavailable (`DevToolsActivePort` ENOENT at `C:\Users\Administrator\AppData\Local\Google\Chrome\User Data\DevToolsActivePort`). Visual browser interactions and desktop/mobile screenshot captures remain unverified. |

## 2. Test Coverage Breakdown (`20 passed`)

- `tests/test_health_and_seed.py` (4 tests): `/health` `503` on missing/incomplete DB, `200` on seeded DB, and double-seed preservation of completed refunds.
- `tests/test_r01_eligibility_and_uniqueness.py` (6 tests): exact `14 * 24h` UTC cutoff, `+1s` late `409 RETURN_WINDOW_EXPIRED`, seeded `ORD-1003` expiry, duplicate return `409 DUPLICATE_RETURN`, rejected return still blocking second return, `422 INVALID_RETURN_REASON`, `404 ORDER_NOT_FOUND`.
- `tests/test_r02_transitions.py` (2 tests): disallowed transitions returning `409 INVALID_STATE_TRANSITION` with preserved state, rejection branch blocking refunds with zero `refunds` rows and zero `REFUND_RECORDED` audit events.
- `tests/test_r03_r04_r06_refund_idempotency.py` (5 tests): `201` refund creation + `200` same-key replay verified independently via direct `sqlite3` inspection (`1` ledger row, `1` `REFUND_RECORDED` event, `INR 4,499.00`), `409 REFUND_ALREADY_RECORDED`, `409 IDEMPOTENCY_KEY_CONFLICT`, `422 INVALID_IDEMPOTENCY_KEY`, and SQLite CHECK constraints.
- `tests/test_r05_ui_flows.py` (3 tests): HTML rendering of all routes, end-to-end UI form submissions + `303` PRG redirects + hidden token replay, and inline `409` feedback on expired `ORD-1003`.

## 3. Known Limits & Next Step

- Live browser visual verification and `1440px` / `768px` / `390px` screenshot captures could not run because Google Chrome was not running with remote debugging enabled (`chrome://inspect/#remote-debugging`).
- After running the live HTTP smoke check, `data/returns_lab.db` was re-seeded cleanly with `--fresh` so the demo starts ready for interactive walkthroughs.

