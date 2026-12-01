# Release Review & Portfolio Handoff — Milestone 4

- **Date (UTC):** `2026-11-30` (`2026-11-29` UTC evening / `2026-11-30 00:20 IST`)
- **Workspace Root:** `D:\projects\Software QA Lab`
- **Repository Identification:** Local Git repository (`git init`, uncommitted working tree; `git status` emits `fatal: detected dubious ownership` under `BUILTIN\Administrators` vs `DESKTOP-BRPE7R0\Administrator`, left untouched). No remote branch exists; `.github/workflows/ci.yml` assumes `main`.
- **`uv.lock` SHA-256:** `AE2F21ADE9BB9550E5774E458C4FC8C1706F1AE347CF48377F6BEDBE74ECF666`
- **Runtime & Toolchain Verified:** Windows (`win32`), `CPython 3.12.10`, `uv 0.13.7`, `FastAPI 0.165.0`, `Playwright 1.65.2` (`Chromium 159.0.8154.6`), `axe-core 4.14.0`.

---

## 1. Decision Summary

| Dimension | Verdict | Rationale |
|---|---|---|
| **Local Demo** | **GO** | Locked install (`uv sync --locked --dev`), Ruff lint/format (`25 files`), `24/24` API/SQLite/concurrency/rollback tests, `7/7` Playwright browser/a11y tests, fresh isolated README quickstart rehearsal (`ORD-1001` → `RET-74D499DA` → `RFD-FBC1AA7DDF`), and Chromium composited glass contrast check all passed. Demo server on port `8000` remains healthy (`orders_count: 5`). |
| **Hosted CI Status** | **Not verified (Local only)** | `.github/workflows/ci.yml` is implemented with SHA-pinned official actions (`actions/checkout` `v4.2.2`, `astral-sh/setup-uv` `v7.6.0`, `actions/upload-artifact` `v4.6.2`), read-only `contents: read` permission, and validated via `yaml.safe_load` + structural assertions (`actionlint` is not installed locally). No remote repository push or hosted Linux runner execution occurred. |
| **Portfolio Handoff** | **Ready for local / repo sharing** | All docs, proof tables, desktop/tablet/mobile screenshots, JUnit XML outputs, and interview pitch/Q&A materials are verified against current run outputs. Only remote push + first hosted GitHub Actions run remain before adding a live CI badge. |

---

## 2. Acceptance Criteria & Final Gate Results

| Check | Exact Command | Outcome | Observed Counts & Artifact |
|---|---|---|---|
| **Locked install** | `uv sync --locked --dev` | **Pass** | `Resolved 40 packages`, `Checked 38 packages` |
| **Lint & format** | `uv run ruff check .` ; `uv run ruff format --check .` | **Pass** | `All checks passed!`, `25 files already formatted` |
| **Non-browser API & SQLite regression** | `uv run pytest tests -v --junitxml=test-results/non-browser-junit.xml` | **Pass** | `24 passed, 0 failed, 0 skipped` (`2.669s` in XML) — includes `R01` UTC cutoffs, `R02` matrix, `R03` paise precision, `R04` key conflicts, `R06` concurrency & fault-injection rollback |
| **Playwright browser & a11y suite** | `uv run playwright install chromium` ; `uv run pytest tests_browser -v --junitxml=test-results/browser-junit.xml --output=test-results/playwright-artifacts --tracing=retain-on-failure --screenshot=only-on-failure` | **Pass** | `7 passed, 0 failed, 0 skipped` (`26.263s` in XML) on Chromium `159.0.8154.6` across `1440×900`, `768×1024`, `390×844` |
| **Failure-artifact retention check** | Disposable test-only failure outside suite (`--output=test-results/disposable-artifacts --tracing=retain-on-failure --screenshot=only-on-failure`) | **Pass** | Exercised deliberate failure on `/` → verified `test-failed-1.png` (`246,687` bytes) and `trace.zip` (`72,810` bytes) created, then removed disposable folder and reran clean suite |
| **README quickstart rehearsal** | Isolated seed (`rehearsal_m4.db --fresh`) + Uvicorn port `8002` walkthrough | **Pass** | `ORD-1001` → `RET-74D499DA` → `RFD-FBC1AA7DDF` (`INR 4,499.00`) → `Idempotent replay` → reload persisted |
| **CI workflow syntax validation** | `yaml.safe_load` + Python schema check (`.github/workflows/ci.yml`) | **Pass (Local)** | `CI_YAML_VALID ['quality-and-api', 'playwright-browser']` (`actionlint` unavailable locally) |
| **Linux Playwright provisioning & hosted CI** | `uv run playwright install --with-deps chromium` on `ubuntu-latest` | **Not run** | Configured in `.github/workflows/ci.yml`; unverified locally on Windows |

---

## 3. Glass-Interface Contrast Follow-Up (WCAG 2.2 SC 1.4.3)

- **Trigger:** `axe-core 4.14.0` passed with `0` violations across `/` (`29` passes), `/orders/ORD-1001` (`33` passes), and `/review/RET-1005` (`35` passes), but flagged `1` `incomplete` (`color-contrast`, `serious`) finding on translucent sidebar/topbar nodes (`65`/`38`/`37` nodes) because static DOM inspection cannot composite `backdrop-filter: blur(18px)` over radial gradients.
- **Measurement Method:** In Chromium (`1440×900` desktop and `390×844` mobile), each target element's text/inline-dot descendants were temporarily made transparent (`color: transparent`) to screenshot the exact composited glass/gradient backdrop without sampling antialiased glyph edge pixels, and foreground RGB from `getComputedStyle(el).color` was compared against the worst-case interior sample pixel under WCAG 2.2 SC 1.4.3 (`4.5:1` minimum for regular text; `.brand-mark` at `15.2px` bold `< 18.67px` also requires `4.5:1`).
- **Initial Findings & Targeted CSS Fix:**
  - `.brand-mark` (`#ffffff` on `linear-gradient(135deg, #0066cc, #3b82f6)`) dropped below `4.5:1` at the `#3b82f6` gradient stop (`3.68:1` analytical; `2.33:1` worst corner-edge sample).
  - `--accent-primary` (`#0066cc`) on tinted glass (`.demo-mark` over `rgba(0, 102, 204, 0.1)` + radial glow) sat near the `4.5:1` boundary.
  - **Fix applied in [app/static/styles.css](file:///d:/projects/Software%20QA%20Lab/app/static/styles.css):** Deepened `.brand-mark` gradient to `#004999 → #005cb8`, added `--accent-text: #004e9e` for text links/active nav/demo badge, and tuned `--glass-bg` from `0.72` to `0.80` while preserving the frosted glass finish.
- **Post-Fix Re-Measurement (`1440×900` & `390×844`):**
  - `.brand-mark`: **`6.93:1`** (desktop & mobile)
  - `.nav-link.is-active`: **`6.43:1`** (`1440` & `390`)
  - `.demo-mark`: **`6.66:1`** (`1440`) / **`6.68:1`** (`390`)
  - `.nav-link` normal / hover / focus: **`7.97:1`–`15.93:1`** (`2px solid` focus ring verified)
  - `.brand-title` / `.brand-subtitle` / `.topbar` metadata / `.sidebar-note`: **`6.04:1`–`16.94:1`**
- **Scope Limit:** Measurements cover representative sidebar/topbar elements on `/` at `1440×900` and `390×844` with `axe-core` still enabled (`color-contrast` remains `incomplete` statically). This is a scoped verification, not an app-wide WCAG conformance claim.

---

## 4. Known Limitations

1. Remote GitHub Actions execution and Linux `playwright install --with-deps chromium` are unverified locally (Windows workstation, no remote push authorized).
2. `actionlint` binary is not installed locally; workflow verification used `PyYAML` parsing and explicit key/SHA/exit-masking checks.
3. Git repository ownership remains under `BUILTIN\Administrators`, leaving `git status` blocked locally until the repo owner adds a `safe.directory` rule or commits under matching ownership.

---

## 5. Interview & Portfolio Handoff Kit

### 30-Second Project Pitch
> "I built the Returns & Refunds Software QA Lab—a local FastAPI, SQLite, and Jinja2 application—to answer one core reliability question: can retrying or racing a refund ever create a second ledger row? Both the web UI and API share a single transactional workflow that enforces a 14-day UTC eligibility window, an explicit state machine, and idempotent INR refunds inside SQLite `BEGIN IMMEDIATE` locks. I backed it with 24 API and database tests—including barrier-synchronized concurrent requests and a controlled audit-write fault injection—plus 7 isolated Playwright Chromium and accessibility tests wired into a two-job GitHub Actions CI workflow."

### 90-Second Demo Sequence
1. **Context (15s):** Open `http://127.0.0.1:8000/` (**Overview**) and point out the live SQLite counters, `Local demo` mark, and UTC clock.
2. **Eligibility & Lifecycle (25s):** Open **`ORD-1003`** to show the expired 14-day UTC cutoff lock (`R01`), then open **`ORD-1001`** (`INR 4,499.00`), submit a return (`REQUESTED`), and jump to **Review Queue** to approve (`APPROVED`).
3. **Idempotent Refund & Replay (30s):** Click **Record simulated refund** to generate the `RFD-...` receipt and `REFUND_RECORDED` audit event, then click **Replay with original key** and reload the browser to show the exact same receipt persists with a single refund audit event.
4. **Automated Proof (20s):** Show [docs/QA_REGRESSION.md](docs/QA_REGRESSION.md) and run `uv run pytest tests/test_r06_concurrency_and_rollback.py -v` + `uv run pytest tests_browser -v` to demonstrate concurrent barrier tests, controlled rollback recovery, and multi-viewport Playwright evidence.

### Two Resume Bullets
- Built **Returns & Refunds Software QA Lab** (Python 3.12, FastAPI, SQLite, Jinja2), enforcing a 14-day UTC return window, explicit return state machine, and atomic `BEGIN IMMEDIATE` idempotent INR refund ledger shared across API and UI.
- Authored a layered QA suite of **24 pytest API/SQLite tests** (barrier-coordinated concurrent refund races and controlled audit-trigger fault injection proving full transaction rollback) and **7 Playwright Chromium E2E/accessibility tests** across `1440px`, `768px`, and `390px` viewports with local `axe-core` and GitHub Actions CI.

### Likely Interviewer Questions & Short Answers
1. **Why test in both Playwright and direct `sqlite3` instead of just one layer?**
   *Answer:* Playwright verifies what users see and interact with—form navigation, disabled expired controls, `303` redirects, receipt persistence across reloads, keyboard focus, and zero horizontal overflow across `1440px`/`768px`/`390px`. Direct API and `sqlite3` tests verify invariants the browser cannot prove alone: 1-second UTC boundary math, `threading.Barrier` race serialization (`{201, 200}` and `{201, 409}`), and exact single-row ledger/audit counts.
2. **Why did you deliberately inject a failing SQLite audit trigger in your regression suite?**
   *Answer:* In `record_refund`, the `refunds` insert runs before the `audit_events` insert. A controlled `BEFORE INSERT` trigger aborting `REFUND_RECORDED` proves that the enclosing `BEGIN IMMEDIATE` transaction rolls back both the refund row and idempotency key reservation when the final write fails—leaving the return `APPROVED` so a subsequent retry with the same key succeeds cleanly once.

