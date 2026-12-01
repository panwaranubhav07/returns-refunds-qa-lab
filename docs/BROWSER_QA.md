# Playwright Browser QA Suite — Milestone 3

- **Suite Location:** [tests_browser/](file:///d:/projects/Software%20QA%20Lab/tests_browser/test_browser_journeys.py) (separated from `tests/` so `uv run pytest` remains fast and browser-free)
- **Browser & Engine:** Playwright `1.65.2` / `pytest-playwright 0.10.0` launching Chromium `159.0.8154.6` (`chromium-1255`)
- **Accessibility Engine:** Local version-pinned `axe-core 4.14.0` bundled in `axe-playwright-python==0.1.9` (locked in `uv.lock`, zero CDN)
- **Server Isolation:** Every browser test boots its own `uvicorn app.main:app` on an ephemeral `127.0.0.1` port against a freshly seeded `tmp_path` SQLite DB (`RETURNS_LAB_DB`) and waits on `GET /health` before testing. The interactive demo on port `8000` (`data/returns_lab.db`) is never targeted.

## 1. Commands (PowerShell & Linux CI)

### Install Dependencies & Chromium
```powershell
uv sync --python 3.12
uv run playwright install chromium
```
*(In Linux CI, use `uv run playwright install --with-deps chromium`.)*

### Run Full Browser Suite (with JUnit XML & Failure Artifacts)
```powershell
uv run pytest tests_browser -v --junitxml=test-results/browser-junit.xml --output=test-results/playwright-artifacts --tracing=retain-on-failure --screenshot=only-on-failure
```

### Repeatability & Single-Scenario Commands
```powershell
# Run an individual scenario (e.g. B01)
uv run pytest tests_browser/test_browser_journeys.py -k test_b01 -v

# Non-browser API, concurrency, and SQLite suite (runs without browser binary)
uv run pytest -v
```

### Inspecting JUnit Output & Traces
- **JUnit XML report:** `test-results/browser-junit.xml`
- **Axe audit JSON:** `test-results/axe-audit-summary.json`
- **Failure traces & screenshots:** Saved under `test-results/playwright-artifacts/<test-name>/` when a test fails. Open a trace with:
  ```powershell
  uv run playwright show-trace test-results/playwright-artifacts/<test-name>/trace.zip
  ```
  *(In the two post-fix verification runs, all 7/7 tests passed, so no failure traces were retained.)*

## 2. Browser & Accessibility Evidence Matrix

| ID / Check | Scope | Browser & Viewport | Status | Observed Result & Evidence |
|---|---|---|---|---|
| **B01** | `ORD-1001` customer return → reviewer approve → simulated refund (`INR 4,499.00`) → `Replay with original key` → reload persistence & single `REFUND_RECORDED` event | Chromium `159.0.8154.6`, `1440×900` | **Pass** | Verified `REQUESTED` → `APPROVED` → `REFUND_RECORDED`, replay notice, reload persistence, 3 timeline items (`1` `REFUND_RECORDED`). Screenshot: [playwright-desktop-receipt-1440.png](file:///d:/projects/Software%20QA%20Lab/evidence/playwright-desktop-receipt-1440.png) |
| **B02** | `ORD-1002` return → reviewer rejection → terminal lock in reviewer & customer views across reloads | Chromium `159.0.8154.6`, `1440×900` | **Pass** | Confirmed `REJECTED` in both views after reload, no actionable `Record simulated refund` button, disabled `Refund unavailable (rejected)`, and no second return form |
| **B03** | `ORD-1003` expired 14-day UTC order | Chromium `159.0.8154.6`, `1440×900` | **Pass** | Confirmed `EXPIRED` badge, visible UTC expiry explanation, absent reason selector, and disabled `Return request unavailable (expired)` button |
| **B04** | Responsive navigation & layout across widths + full mobile mutating flow on `ORD-1004` | Chromium `159.0.8154.6`, `1440×900`, `768×1024`, `390×844` | **Pass** | Zero horizontal overflow (`scrollWidth <= innerWidth + 1`), all nav links visible, zero clipped controls, mobile refund receipt `INR 3,299.00`. Screenshot: [playwright-mobile-receipt-390.png](file:///d:/projects/Software%20QA%20Lab/evidence/playwright-mobile-receipt-390.png) |
| **A11y — Keyboard** | `Tab` navigation, visible focus rings, `ArrowDown` selection, `Enter` form submission on `/orders/ORD-1001` | Chromium `159.0.8154.6`, `1440×900` | **Pass** | Focus moved via `Tab` to `#reason` and `Submit return request` with visible outline and keyboard-submitted `REQUESTED` return |
| **A11y — Reduced Motion** | `prefers-reduced-motion: reduce` context check on `/` | Chromium `159.0.8154.6`, `1440×900` | **Pass** | `matchMedia('(prefers-reduced-motion: reduce)').matches === true`; `.nav-link` and `.btn-primary` computed `transitionDuration === '0s'` and `animationDuration === '0s'` |
| **A11y — `axe-core`** | Automated WCAG audit (`violations`, `incomplete`, `passes`) on `/`, `/orders/ORD-1001`, `/review/RET-1005` | Chromium `159.0.8154.6`, `1440×900`, `axe-core 4.14.0` | **Pass** | `0` violations across all 3 pages (`29`, `33`, `35` passed rules). `1` `incomplete` manual-review finding (`color-contrast`, `serious`) on translucent glass sidebar/topbar elements (`65`/`38`/`37` nodes over `rgba(255,255,255,0.72)` + radial canvas) |

*(Prior Milestone 2 CDP screenshots remain preserved separately at [evidence/desktop-overview-1440.png](file:///d:/projects/Software%20QA%20Lab/evidence/desktop-overview-1440.png), [evidence/desktop-receipt-1440.png](file:///d:/projects/Software%20QA%20Lab/evidence/desktop-receipt-1440.png), [evidence/tablet-review-768.png](file:///d:/projects/Software%20QA%20Lab/evidence/tablet-review-768.png), and [evidence/mobile-receipt-390.png](file:///d:/projects/Software%20QA%20Lab/evidence/mobile-receipt-390.png).)*

## 3. Run History & Discrepancy Log

- **Initial Run (pre-fix):** `5 passed, 2 failed` (`25.53s`) — `test_b03` failed because `locator("aside")` matched both the sidebar `<aside>` and main `<aside>`; `test_b04` failed because `get_by_role("link", name="Review Queue")` matched both sidebar `"Review Queue"` and header `"Switch to Review Queue"`. Both test locators were scoped to `page.get_by_role("main").locator("aside")` and `page.get_by_role("navigation", name="Workbench sections")`. No application source files required edits.
- **Clean Run 1 (post-fix):** `7 passed in 25.81s` (`browser-junit.xml` generated).
- **Repeatability Run 2 (fresh run):** `7 passed in 25.25s` (`browser-junit.xml` regenerated cleanly).

