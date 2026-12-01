"""Playwright end-to-end user journey and responsive layout tests (B01–B04)."""

from __future__ import annotations

import re
from pathlib import Path

from playwright.sync_api import Page, expect

from tests_browser.conftest import ServerHandle

EVIDENCE_DIR = Path(__file__).resolve().parent.parent / "evidence"


def _assert_no_horizontal_overflow_and_clipped_controls(page: Page, width: int) -> None:
    metrics = page.evaluate(
        """() => {
            const docW = document.documentElement.scrollWidth;
            const winW = window.innerWidth;
            const navLinks = Array.from(document.querySelectorAll('.nav-link')).map(el => {
                const r = el.getBoundingClientRect();
                return {
                    text: el.textContent.trim(),
                    visible: r.width > 0 && r.height > 0,
                    inViewportX: r.left >= -1 && r.right <= winW + 1
                };
            });
            const clippedControls = Array.from(
                document.querySelectorAll('a.btn, button.btn, select, input, textarea')
            ).filter(el => {
                const r = el.getBoundingClientRect();
                return r.width > 0 && (r.right > winW + 1 || r.left < -1);
            }).map(el => el.textContent.trim() || el.id || el.name);
            return { docW, winW, navLinks, clippedControls };
        }"""
    )
    assert metrics["docW"] <= metrics["winW"] + 1, (
        f"Horizontal overflow at {width}px on {page.url}: {metrics}"
    )
    assert metrics["clippedControls"] == [], (
        f"Clipped controls at {width}px on {page.url}: {metrics}"
    )
    assert all(link["visible"] and link["inViewportX"] for link in metrics["navLinks"]), (
        f"Nav links off-screen or hidden at {width}px on {page.url}: {metrics}"
    )


def test_b01_eligible_order_to_refund_replay_and_reload_persistence(
    page: Page, isolated_server: ServerHandle
) -> None:
    """B01: Customer return on ORD-1001 -> approval -> refund -> replay -> reload persistence."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{isolated_server.base_url}/")
    expect(page.get_by_role("heading", name="Returns & Refunds Workbench")).to_be_visible()

    # Follow customer navigation to ORD-1001.
    page.get_by_role("link", name="View orders").click()
    expect(page.get_by_role("heading", name="Customer Orders")).to_be_visible()
    page.get_by_role("link", name="ORD-1001").click()
    expect(page.get_by_role("heading", name="Order ORD-1001")).to_be_visible()

    order_facts = page.locator(
        "section.surface-card", has=page.get_by_role("heading", name="Order Facts")
    )
    expect(order_facts.locator(".status-pill")).to_have_text("ELIGIBLE")

    # Submit a real return reason.
    page.get_by_label("Return reason").select_option("DAMAGED_IN_TRANSIT")
    page.get_by_role("button", name="Submit return request").click()

    expect(page.get_by_role("status")).to_contain_text("Return request submitted")
    return_aside = page.get_by_role("main").locator("aside")
    expect(return_aside.locator(".status-pill")).to_have_text("REQUESTED")

    inspect_link = return_aside.get_by_role("link", name="Inspect in Review Queue")
    href = inspect_link.get_attribute("href")
    assert href is not None
    match = re.search(r"/review/(RET-[A-Z0-9]+)", href)
    assert match is not None
    return_id = match.group(1)

    # Switch to reviewer detail and approve.
    inspect_link.click()
    expect(page.get_by_role("heading", name=f"Return {return_id}")).to_be_visible()
    details_card = page.locator(
        "section.surface-card",
        has=page.get_by_role("heading", name="Return Request Details"),
    )
    expect(details_card.locator(".status-pill")).to_have_text("REQUESTED")

    page.get_by_role("button", name="Approve return").click()
    expect(details_card.locator(".status-pill")).to_have_text("APPROVED")

    # Record simulated refund and verify receipt.
    page.get_by_role("button", name="Record simulated refund").click()
    receipt_region = page.get_by_role("region", name="Refund receipt")
    expect(receipt_region.get_by_role("heading", name="Simulated Refund Receipt")).to_be_visible()
    expect(receipt_region).to_contain_text("INR 4,499.00")
    expect(details_card.locator(".status-pill")).to_have_text("REFUND_RECORDED")

    receipt_text = receipt_region.inner_text()
    receipt_match = re.search(r"(RFD-[A-Z0-9]+)", receipt_text)
    assert receipt_match is not None
    receipt_id = receipt_match.group(1)

    # Replay via the Replay with original key button.
    page.get_by_role("button", name="Replay with original key").click()
    expect(page.get_by_role("status")).to_contain_text("Idempotent replay")
    expect(receipt_region).to_contain_text(receipt_id)
    expect(receipt_region).to_contain_text("INR 4,499.00")

    # Reload and assert persistence and single REFUND_RECORDED timeline event.
    page.reload()
    expect(receipt_region).to_contain_text(receipt_id)
    expect(receipt_region).to_contain_text("INR 4,499.00")
    expect(details_card.locator(".status-pill")).to_have_text("REFUND_RECORDED")

    timeline = page.locator("ol.timeline")
    expect(timeline.locator(".timeline-event", has_text="REFUND_RECORDED")).to_have_count(1)
    expect(timeline.locator(".timeline-item")).to_have_count(3)

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(EVIDENCE_DIR / "playwright-desktop-receipt-1440.png"), full_page=True)


def test_b02_reviewer_rejects_return_and_blocks_refund_and_second_return(
    page: Page, isolated_server: ServerHandle
) -> None:
    """B02: Reject ORD-1002 return, confirm terminal state in reviewer & customer views."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{isolated_server.base_url}/orders")
    page.get_by_role("link", name="ORD-1002").click()
    expect(page.get_by_role("heading", name="Order ORD-1002")).to_be_visible()

    page.get_by_label("Return reason").select_option("SIZE_OR_FIT_MISMATCH")
    page.get_by_role("button", name="Submit return request").click()
    page.get_by_role("link", name="Inspect in Review Queue").click()

    page.get_by_label("Decision note (optional)").fill("Packaging seal broken")
    page.get_by_role("button", name="Reject return").click()

    details_card = page.locator(
        "section.surface-card",
        has=page.get_by_role("heading", name="Return Request Details"),
    )
    expect(details_card.locator(".status-pill")).to_have_text("REJECTED")
    expect(page.get_by_role("button", name="Record simulated refund")).to_have_count(0)
    expect(page.get_by_role("button", name="Refund unavailable (rejected)")).to_be_disabled()

    # Reload reviewer view and confirm REJECTED persists.
    page.reload()
    expect(details_card.locator(".status-pill")).to_have_text("REJECTED")
    expect(page.get_by_role("button", name="Record simulated refund")).to_have_count(0)

    # Reopen customer-facing order view and verify REJECTED and no second return form.
    page.get_by_role("link", name="Customer Order View").click()
    expect(page.get_by_role("heading", name="Order ORD-1002")).to_be_visible()
    order_facts = page.locator(
        "section.surface-card", has=page.get_by_role("heading", name="Order Facts")
    )
    expect(order_facts.locator(".status-pill")).to_have_text("REJECTED")
    expect(page.get_by_role("main").locator("aside .status-pill")).to_have_text("REJECTED")
    expect(page.get_by_label("Return reason")).to_have_count(0)
    expect(page.get_by_role("button", name="Submit return request")).to_have_count(0)

    page.reload()
    expect(order_facts.locator(".status-pill")).to_have_text("REJECTED")
    expect(page.get_by_label("Return reason")).to_have_count(0)


def test_b03_expired_order_shows_utc_deadline_and_disables_submission(
    page: Page, readonly_server: ServerHandle
) -> None:
    """B03: ORD-1003 past 14-day UTC cutoff shows expiry message and disabled return control."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{readonly_server.base_url}/orders")
    page.get_by_role("link", name="ORD-1003").click()
    expect(page.get_by_role("heading", name="Order ORD-1003")).to_be_visible()

    order_facts = page.locator(
        "section.surface-card", has=page.get_by_role("heading", name="Order Facts")
    )
    expect(order_facts.locator(".status-pill")).to_have_text("EXPIRED")

    return_aside = page.get_by_role("main").locator("aside")
    expect(return_aside).to_contain_text("Return window expired after")
    expect(return_aside).to_contain_text("UTC")
    expect(page.get_by_label("Return reason")).to_have_count(0)
    expect(
        return_aside.get_by_role("button", name="Return request unavailable (expired)")
    ).to_be_disabled()


def test_b04_responsive_navigation_and_mobile_refund_flow(
    page: Page, isolated_server: ServerHandle
) -> None:
    """B04: Responsive layout at 1440, 768, and 390 px plus full action at 390 px."""
    workbench_nav = page.get_by_role("navigation", name="Workbench sections")

    # Check 1440x900 and 768x1024 read-only navigation across list & detail pages.
    for width, height in ((1440, 900), (768, 1024)):
        page.set_viewport_size({"width": width, "height": height})
        page.goto(f"{isolated_server.base_url}/")
        _assert_no_horizontal_overflow_and_clipped_controls(page, width)

        workbench_nav.get_by_role("link", name="Customer Orders", exact=True).click()
        expect(page.get_by_role("heading", name="Customer Orders")).to_be_visible()
        _assert_no_horizontal_overflow_and_clipped_controls(page, width)

        workbench_nav.get_by_role("link", name="Review Queue", exact=True).click()
        expect(page.get_by_role("heading", name="Review Queue")).to_be_visible()
        _assert_no_horizontal_overflow_and_clipped_controls(page, width)

        page.get_by_role("link", name="RET-1005").click()
        expect(page.get_by_role("heading", name="Return RET-1005")).to_be_visible()
        _assert_no_horizontal_overflow_and_clipped_controls(page, width)

    # Check 390x844 mobile width AND exercise a complete mutating workflow on ORD-1004.
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{isolated_server.base_url}/")
    _assert_no_horizontal_overflow_and_clipped_controls(page, 390)

    workbench_nav.get_by_role("link", name="Customer Orders", exact=True).click()
    _assert_no_horizontal_overflow_and_clipped_controls(page, 390)

    page.get_by_role("link", name="ORD-1004").click()
    expect(page.get_by_role("heading", name="Order ORD-1004")).to_be_visible()
    _assert_no_horizontal_overflow_and_clipped_controls(page, 390)

    page.get_by_label("Return reason").select_option("MISSING_PARTS")
    page.get_by_role("button", name="Submit return request").click()
    page.get_by_role("link", name="Inspect in Review Queue").click()
    _assert_no_horizontal_overflow_and_clipped_controls(page, 390)

    page.get_by_role("button", name="Approve return").click()
    page.get_by_role("button", name="Record simulated refund").click()

    receipt_region = page.get_by_role("region", name="Refund receipt")
    expect(receipt_region).to_be_visible()
    expect(receipt_region).to_contain_text("INR 3,299.00")
    _assert_no_horizontal_overflow_and_clipped_controls(page, 390)

    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    page.screenshot(path=str(EVIDENCE_DIR / "playwright-mobile-receipt-390.png"), full_page=True)
