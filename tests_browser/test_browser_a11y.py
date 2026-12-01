"""Accessibility checks: keyboard flow, prefers-reduced-motion, and local axe-core audit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import Page, expect

from tests_browser.conftest import ServerHandle

AXE_REPORT_PATH = Path(__file__).resolve().parent.parent / "test-results" / "axe-audit-summary.json"


def _assert_visible_focus_ring(page: Page) -> None:
    focus_style = page.evaluate(
        """() => {
            const el = document.activeElement;
            if (!el) return null;
            const cs = getComputedStyle(el);
            return {
                tag: el.tagName,
                id: el.id,
                outlineStyle: cs.outlineStyle,
                outlineWidth: cs.outlineWidth,
                outlineColor: cs.outlineColor,
            };
        }"""
    )
    assert focus_style is not None
    assert focus_style["outlineStyle"] != "none" and focus_style["outlineWidth"] != "0px", (
        f"Expected visible focus ring on active element: {focus_style}"
    )


def test_a11y_keyboard_navigation_on_return_request_form(
    page: Page, isolated_server: ServerHandle
) -> None:
    """Verify Tab focus, visible focus ring, keyboard select, and Enter submission on ORD-1001."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{isolated_server.base_url}/orders/ORD-1001")

    reason_select = page.get_by_label("Return reason")
    submit_btn = page.get_by_role("button", name="Submit return request")

    # Tab through interactive landmarks until focus lands on the labeled Return reason select.
    for _ in range(30):
        page.keyboard.press("Tab")
        if reason_select.evaluate("el => el === document.activeElement"):
            break
    expect(reason_select).to_be_focused()
    _assert_visible_focus_ring(page)

    # Choose the first return reason via keyboard arrow key.
    page.keyboard.press("ArrowDown")
    expect(reason_select).to_have_value("DAMAGED_IN_TRANSIT")

    # Tab to Submit return request button and activate via Enter.
    page.keyboard.press("Tab")
    expect(submit_btn).to_be_focused()
    _assert_visible_focus_ring(page)
    page.keyboard.press("Enter")

    expect(page.get_by_role("status")).to_contain_text("Return request submitted")
    expect(page.get_by_role("main").locator("aside .status-pill")).to_have_text("REQUESTED")


@pytest.mark.browser_context_args(reduced_motion="reduce")
def test_a11y_prefers_reduced_motion_disables_ui_transitions(
    page: Page, readonly_server: ServerHandle
) -> None:
    """Verify prefers-reduced-motion: reduce is active and zeroes transition durations."""
    page.set_viewport_size({"width": 1440, "height": 900})
    page.goto(f"{readonly_server.base_url}/")

    motion_state = page.evaluate(
        """() => {
            const mediaMatches = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
            const nav = document.querySelector('.nav-link');
            const btn = document.querySelector('.btn-primary');
            return {
                mediaMatches,
                navTransition: nav ? getComputedStyle(nav).transitionDuration : null,
                btnTransition: btn ? getComputedStyle(btn).transitionDuration : null,
                navAnimation: nav ? getComputedStyle(nav).animationDuration : null,
            };
        }"""
    )
    assert motion_state["mediaMatches"] is True
    assert motion_state["navTransition"] == "0s"
    assert motion_state["btnTransition"] == "0s"
    assert motion_state["navAnimation"] == "0s"


def test_a11y_axe_core_audit_on_overview_and_actionable_screens(
    page: Page, readonly_server: ServerHandle
) -> None:
    """Run version-pinned local axe-core across Overview, Order Detail, and Review Detail."""
    page.set_viewport_size({"width": 1440, "height": 900})
    axe = Axe()
    options = {"resultTypes": ["violations", "incomplete", "passes"]}
    audit_pages = [
        ("overview", "/"),
        ("order_detail_eligible", "/orders/ORD-1001"),
        ("review_detail_requested", "/review/RET-1005"),
    ]

    summary: dict[str, dict] = {}
    for label, path in audit_pages:
        page.goto(f"{readonly_server.base_url}{path}")
        results = axe.run(page, options=options)
        raw = results.response
        summary[label] = {
            "url": path,
            "engine": raw.get("testEngine"),
            "violations_count": len(raw.get("violations", [])),
            "violations": [
                {"id": v["id"], "impact": v.get("impact"), "nodes": len(v.get("nodes", []))}
                for v in raw.get("violations", [])
            ],
            "incomplete_count": len(raw.get("incomplete", [])),
            "incomplete": [
                {
                    "id": inc["id"],
                    "impact": inc.get("impact"),
                    "nodes": len(inc.get("nodes", [])),
                    "targets": [n.get("target") for n in inc.get("nodes", [])[:5]],
                }
                for inc in raw.get("incomplete", [])
            ],
            "passes_count": len(raw.get("passes", [])),
            "passed_rules": [p["id"] for p in raw.get("passes", [])],
        }
        assert results.violations_count == 0, (
            f"axe violations on {path}:\n{results.generate_report()}"
        )

    AXE_REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    AXE_REPORT_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
