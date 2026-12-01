"""Requirement R05 tests: server-rendered UI routes, redirects, inline feedback, and replay."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient


def test_r05_overview_orders_and_review_pages_render(client: TestClient) -> None:
    paths = (
        "/",
        "/orders",
        "/orders/ORD-1001",
        "/orders/ORD-1003",
        "/review",
        "/review/RET-1005",
    )
    for path in paths:
        resp = client.get(path)
        assert resp.status_code == 200
        assert "Returns &amp; Refunds" in resp.text

    overview = client.get("/").text
    assert "ORD-1001" in overview
    assert "Local demo" in overview


def test_r05_ui_end_to_end_customer_to_reviewer_refund_and_hidden_token_replay(
    client: TestClient,
) -> None:
    # 1. Customer submits return form for ORD-1001.
    submit_return = client.post(
        "/orders/ORD-1001/returns",
        data={"reason": "DAMAGED_IN_TRANSIT"},
        follow_redirects=False,
    )
    assert submit_return.status_code == 303
    assert submit_return.headers["location"] == "/orders/ORD-1001?notice=return_created"

    order_page = client.get(submit_return.headers["location"])
    assert order_page.status_code == 200
    assert "Return request submitted" in order_page.text
    match = re.search(r"/review/(RET-[A-Z0-9]+)", order_page.text)
    assert match is not None
    return_id = match.group(1)

    # 2. Reviewer opens return detail and approves it.
    approve_resp = client.post(
        f"/review/{return_id}/approve",
        data={"note": "Verified damage photo"},
        follow_redirects=False,
    )
    assert approve_resp.status_code == 303
    assert approve_resp.headers["location"] == f"/review/{return_id}?notice=approved"

    approved_page = client.get(approve_resp.headers["location"])
    assert approved_page.status_code == 200
    token_match = re.search(
        r'<input type="hidden" name="idempotency_key" value="([^"]+)"',
        approved_page.text,
    )
    assert token_match is not None
    hidden_token = token_match.group(1)

    # 3. Reviewer records simulated refund using the hidden form token.
    refund_resp = client.post(
        f"/review/{return_id}/refund",
        data={"idempotency_key": hidden_token},
        follow_redirects=False,
    )
    assert refund_resp.status_code == 303
    assert refund_resp.headers["location"] == f"/review/{return_id}?notice=refund_recorded"

    receipt_page = client.get(refund_resp.headers["location"])
    assert receipt_page.status_code == 200
    assert "Simulated Refund Receipt" in receipt_page.text
    assert "INR 4,499.00" in receipt_page.text
    receipt_match = re.search(r"(RFD-[A-Z0-9]+)", receipt_page.text)
    assert receipt_match is not None
    receipt_id = receipt_match.group(1)

    # 4. Exact retry with the same hidden token replays the saved receipt without duplication.
    replay_resp = client.post(
        f"/review/{return_id}/refund",
        data={"idempotency_key": hidden_token},
        follow_redirects=False,
    )
    assert replay_resp.status_code == 303
    assert replay_resp.headers["location"] == f"/review/{return_id}?notice=refund_replayed"

    replay_page = client.get(replay_resp.headers["location"])
    assert replay_page.status_code == 200
    assert "Idempotent replay" in replay_page.text
    assert receipt_id in replay_page.text


def test_r05_ui_expired_order_post_shows_inline_409_feedback(
    client: TestClient,
) -> None:
    resp = client.post(
        "/orders/ORD-1003/returns",
        data={"reason": "MISSING_PARTS"},
        follow_redirects=False,
    )
    assert resp.status_code == 409
    assert "RETURN_WINDOW_EXPIRED" in resp.text
    assert "ORD-1003" in resp.text
