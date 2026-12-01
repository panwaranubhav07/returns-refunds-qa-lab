# QA Regression & Evidence Report — Milestone 2

- **Date (UTC):** `2026-11-29`
- **Workspace:** `D:\projects\Software QA Lab`
- **Repository / Working Tree State:** Local Git repository initialized; `git status` raises `fatal: detected dubious ownership` (`BUILTIN\Administrators` vs `DESKTOP-BRPE7R0\Administrator`), left unchanged per scope. Working tree holds Milestone 1 application files plus Milestone 2 test expansions, browser evidence screenshots, and this report (no commits).
- **Pre-Edit Baseline (Captured Before Any Edits):**
  - `uv run ruff check .` → **Pass** (`All checks passed!`)
  - `uv run ruff format --check .` → **Pass** (`19 files already formatted`)
  - `uv run pytest -v` → **Pass** (`20 passed in 2.04s`)

## 1. Requirement Traceability Matrix (R01–R06)

| ID | Risk Covered | Test Identifiers & Verification Layer | Observed Outcome | Evidence |
|---|---|---|---|---|
| **R01** | Eligibility changes at the wrong UTC instant or allows >1 return per order | `tests/test_r01_eligibility_and_uniqueness.py`: `test_r01_one_second_before_and_exact_14_day_cutoff_succeed`, `test_r01_one_second_late_returns_409_and_persists_nothing`, `test_r01_seeded_expired_order_is_ineligible`, `test_r01_duplicate_return_rejected_and_preserves_original`, `test_r01_rejected_return_still_counts_toward_one_request_limit`, `test_r01_invalid_reason_and_missing_order` (API + `FixedClock` + direct SQLite counts) | **Pass** (6/6) | [test_r01_eligibility_and_uniqueness.py](file:///d:/projects/Software%20QA%20Lab/tests/test_r01_eligibility_and_uniqueness.py) |
| **R02** | Disallowed transitions mutate durable state or ledger | `tests/test_r02_transitions.py`: `test_r02_disallowed_transitions_return_409_and_preserve_state`, `test_r02_rejection_branch_blocks_refund_and_creates_no_ledger_row` (API + before/after SQLite snapshots) | **Pass** (2/2) | [test_r02_transitions.py](file:///d:/projects/Software%20QA%20Lab/tests/test_r02_transitions.py) |
| **R03** | Refund amount or currency diverges from persisted order | `tests/test_r03_r04_r06_refund_idempotency.py`: `test_r03_r04_r06_refund_and_same_key_replay_with_independent_sqlite_check`, `test_r03_nonzero_paise_amount_preserved_across_ledger_api_and_ui` (API + UI + SQLite integer paise `123456` → `INR 1,234.56`) | **Pass** (2/2) | [test_r03_r04_r06_refund_idempotency.py](file:///d:/projects/Software%20QA%20Lab/tests/test_r03_r04_r06_refund_idempotency.py) |
| **R04** | Replays or conflicting `Idempotency-Key` values duplicate refunds or break subsequent valid refunds | `tests/test_r03_r04_r06_refund_idempotency.py`: `test_r03_r04_r06_refund_and_same_key_replay_with_independent_sqlite_check`, `test_r04_different_key_on_already_refunded_return_returns_409`, `test_r04_reuse_key_across_different_approved_return_returns_409`, `test_r04_missing_blank_or_oversized_idempotency_key_returns_422` (API + direct SQLite row verification) | **Pass** (4/4) | [test_r03_r04_r06_refund_idempotency.py](file:///d:/projects/Software%20QA%20Lab/tests/test_r03_r04_r06_refund_idempotency.py) |
| **R05** | Browser UI fails to persist or display return/refund outcomes or breaks responsive layout | HTTP template tests in `tests/test_r05_ui_flows.py` (3/3) **plus** real headless `Chrome/158.0.8127.88` CDP walkthrough on disposable server `http://127.0.0.1:8001` at `1440×900`, `768×1024`, and `390×844` | **Pass** (3/3 pytest + live Chrome smoke) | [test_r05_ui_flows.py](file:///d:/projects/Software%20QA%20Lab/tests/test_r05_ui_flows.py), [desktop-overview-1440.png](file:///d:/projects/Software%20QA%20Lab/evidence/desktop-overview-1440.png), [desktop-receipt-1440.png](file:///d:/projects/Software%20QA%20Lab/evidence/desktop-receipt-1440.png), [tablet-review-768.png](file:///d:/projects/Software%20QA%20Lab/evidence/tablet-review-768.png), [mobile-receipt-390.png](file:///d:/projects/Software%20QA%20Lab/evidence/mobile-receipt-390.png) |
| **R06** | Ledger, return state, and audit trail diverge under concurrency or mid-transaction write failure | `tests/test_r06_concurrency_and_rollback.py`: `test_r06_concurrent_same_return_same_key_yields_one_201_and_one_200` (normal), `test_r06_concurrent_same_return_different_keys_yields_one_201_and_one_409` (normal), `test_r06_controlled_audit_write_failure_rolls_back_and_allows_clean_retry` (**controlled fault injection**) | **Pass** (3/3) | [test_r06_concurrency_and_rollback.py](file:///d:/projects/Software%20QA%20Lab/tests/test_r06_concurrency_and_rollback.py) |

*(Plus `tests/test_health_and_seed.py`, 4/4 **Pass**, covering `/health` 503/200 readiness and double-seed preservation.)*

## 2. QA Case Studies: Concurrency & Controlled Fault-Injection Rollback

### Case Study A — Simultaneous Refund Attempts (Normal Product Path)
- **Risk:** Two simultaneous `POST /api/returns/{return_id}/refund` requests could race past state/key checks and insert two ledger rows or emit two `REFUND_RECORDED` audit events.
- **Preconditions:** Fresh per-test SQLite database seeded with `FixedClock`; return created and approved (`status = 'APPROVED'`).
- **Coordination & Layer Tested:** Executed at the FastAPI HTTP boundary using two `ThreadPoolExecutor` workers, each constructing its own `TestClient(create_app(...))` (which opens a separate SQLite connection per request via `app.deps.get_db`) and synchronizing immediately before `POST` using `threading.Barrier(2, timeout=5.0)` without fixed sleeps.
- **Reproduction Command:** `uv run pytest tests/test_r06_concurrency_and_rollback.py -v`
- **Observed Outcome:**
  - *Same return, same key (`concurrent-same-key-01`):* HTTP statuses `{201, 200}`; both responses returned identical receipt JSON (`amount_paise = 449900`, `currency = "INR"`). Independent `sqlite3` connection verified `returns.status = 'REFUND_RECORDED'`, `COUNT(*) FROM refunds WHERE return_id = ?` = `1` with matching `idempotency_key`, and `COUNT(*) FROM audit_events WHERE return_id = ? AND event_type = 'REFUND_RECORDED'` = `1`.
  - *Same return, different keys (`concurrent-key-alpha` vs `concurrent-key-beta`):* HTTP statuses `{201, 409}` with error code `REFUND_ALREADY_RECORDED`; independent `sqlite3` query confirmed the persisted receipt belonged to the `201` response, with `1` refund row and `1` `REFUND_RECORDED` audit event.

### Case Study B — Audit-Write Failure Rollback & Clean Recovery (Controlled Fault Injection)
- **Risk:** In `app.workflow.record_refund`, `INSERT INTO refunds` and `UPDATE returns` execute before `INSERT INTO audit_events`. Without an enclosing `BEGIN IMMEDIATE` transaction and rollback boundary, a failure on the audit insert would leave an orphaned refund row or stuck `REFUND_RECORDED` state while blocking future retries.
- **Preconditions:** Disposable per-test SQLite database; `ORD-1001` return in `APPROVED` state; temporary test-only trigger `test_abort_refund_audit` (`BEFORE INSERT ON audit_events WHEN NEW.event_type = 'REFUND_RECORDED' SELECT RAISE(ABORT, 'injected audit write failure')`). This is **deliberate fault injection**, not a historical product defect.
- **Expected & Observed Outcome:**
  1. `POST /api/returns/{id}/refund` with `Idempotency-Key: fault-recovery-key-01` failed with HTTP `500` at the audit insert.
  2. Independent `sqlite3` check confirmed full rollback: `returns.status = 'APPROVED'`, `0` rows in `refunds` for `return_id`, `0` rows in `refunds` for `fault-recovery-key-01` (no key reservation), and `0` `REFUND_RECORDED` audit events.
  3. After dropping the temporary trigger in the same disposable DB and retrying with the **same** `Idempotency-Key: fault-recovery-key-01`, the API returned `201 Created` (`idempotent_replay = false`), transitioning `returns.status` to `REFUND_RECORDED` with `1` refund row and `1` `REFUND_RECORDED` audit event.

## 3. Browser Smoke Walkthrough & Viewport Evidence

- **Runner & Target:** Standalone headless `Chrome/158.0.8127.88` over CDP against disposable server `http://127.0.0.1:8001` backed by a freshly seeded disposable SQLite file (`smoke_m2.db`). Server was shut down after checks; the pre-existing demo server on `http://127.0.0.1:8000` was preserved untouched.
- **End-to-End Flow (`1440×900`):** Visited `/` → navigated to `/orders` → `/orders/ORD-1001` → verified keyboard focus on `#reason` select and submit button (`Submit return request`) → created `RET-B378A781` → approved in `/review/RET-B378A781` → recorded simulated refund (`RFD-F3F7AC16ED`, `INR 4,499.00`) → clicked `Replay with original key` (`?notice=refund_replayed`) → hard-reloaded (`Page.reload(ignoreCache=True)`) and confirmed `RFD-F3F7AC16ED`, `INR 4,499.00`, `REFUND_RECORDED` status pill, and `3` timeline events (`RETURN_REQUESTED`, `RETURN_APPROVED`, `REFUND_RECORDED`) persisted.
- **Responsive Checks:**
  - `1440×900` (`/` and `/review/RET-B378A781`): `scrollWidth = 1425`, `innerWidth = 1440`, `overflowX = false`, zero clipped buttons, all 5 nav links visible.
  - `768×1024` (`/orders`, `/orders/ORD-1001`, `/review/RET-B378A781`): `scrollWidth = 753`, `innerWidth = 768`, `overflowX = false`, zero clipped buttons, sidebar reflowed cleanly to horizontal top wrap.
  - `390×844` (`/orders`, `/orders/ORD-1001`, `/review/RET-B378A781`): `scrollWidth = 390`, `innerWidth = 390`, `overflowX = false`, zero clipped buttons, split detail columns and tables stacked cleanly.
- **Exploratory Note:** Visual legibility, glass-panel contrast, and `prefers-reduced-motion` behavior were observed visually on screenshots as exploratory checks; automated contrast/motion assertions remain outside Milestone 2.

## 4. Final Verification Commands & Representative Output

- `uv run ruff check .` → **Pass** (`All checks passed!`)
- `uv run ruff format --check .` → **Pass** (`20 files already formatted`)
- `uv run pytest tests/test_r06_concurrency_and_rollback.py -v` (run twice) → **Pass** (`3 passed` in `0.46s`, `3 passed` in `0.50s`)
- `uv run pytest -v` → **Pass** (`24 passed in 2.63s`)

Representative targeted output excerpt:
```text
tests/test_r06_concurrency_and_rollback.py::test_r06_concurrent_same_return_same_key_yields_one_201_and_one_200 PASSED [ 33%]
tests/test_r06_concurrency_and_rollback.py::test_r06_concurrent_same_return_different_keys_yields_one_201_and_one_409 PASSED [ 66%]
tests/test_r06_concurrency_and_rollback.py::test_r06_controlled_audit_write_failure_rolls_back_and_allows_clean_retry PASSED [100%]
======================== 3 passed, 1 warning in 0.46s =========================
```

## 5. Layering Guide for Milestone 3 (Playwright)

- **CLI Smoke (`app.seed`, `uvicorn`, `/health`):** Verifies repeatable idempotent seeding and DB readiness before traffic.
- **API Tests (`pytest` + `TestClient`):** Owns exact boundary rules (`R01` UTC seconds, `R02` transition matrix, `R04` idempotency HTTP status/error codes).
- **Direct SQLite Checks (`sqlite3`):** Proves durable invariants (single ledger row, key binding, atomic rollback on fault injection, constraint checks).
- **Browser Testing (Milestone 3 Playwright Suite):** Automate end-to-end UI workflows, `303` redirects, inline `409`/`422` validation banners, refresh persistence, keyboard navigation, and automated `1440px`/`768px`/`390px` overflow/accessibility assertions in CI.

