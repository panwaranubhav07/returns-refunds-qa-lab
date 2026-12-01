"""Requirement R01 tests: 14-day UTC eligibility boundary and one-return-per-order limit."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import FixedClock


def test_r01_one_second_before_and_exact_14_day_cutoff_succeed(
    client: TestClient, fixed_clock: FixedClock
) -> None:
    # ORD-1001 in fixed_clock fixture was delivered at 2026-11-27T12:00:00Z.
    # Exact cutoff is delivered_at + 14 * 24 hours = 2026-12-11T12:00:00Z.
    one_second_before = datetime(2026, 12, 11, 11, 59, 59, tzinfo=UTC)
    fixed_clock.set(one_second_before)
    ord_1004_resp = client.post(
        "/api/orders/ORD-1004/returns",
        json={"reason": "DEFECTIVE_ON_ARRIVAL"},
    )
    # ORD-1004 was delivered 3 days before fixed_clock (2026-11-26T12:00:00Z),
    # so let's verify ORD-1001 at 1s before cutoff and ORD-1002 at exact cutoff!
    assert ord_1004_resp.status_code == 409  # ORD-1004's cutoff was 2026-12-10T12:00:00Z

    fixed_clock.set(one_second_before)
    before_resp = client.post(
        "/api/orders/ORD-1001/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert before_resp.status_code == 201
    assert before_resp.json()["return_request"]["status"] == "REQUESTED"

    # Exact cutoff for ORD-1002 (delivered 2026-11-24T12:00:00Z -> 2026-12-08T12:00:00Z).
    exact_cutoff = datetime(2026, 12, 8, 12, 0, 0, tzinfo=UTC)
    fixed_clock.set(exact_cutoff)
    cutoff_resp = client.post(
        "/api/orders/ORD-1002/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert cutoff_resp.status_code == 201
    data = cutoff_resp.json()
    assert data["return_request"]["status"] == "REQUESTED"
    assert data["return_request"]["order_id"] == "ORD-1002"


def test_r01_one_second_late_returns_409_and_persists_nothing(
    client: TestClient, fixed_clock: FixedClock, seeded_db: Path
) -> None:
    one_second_late = datetime(2026, 12, 11, 12, 0, 1, tzinfo=UTC)
    fixed_clock.set(one_second_late)

    resp = client.post(
        "/api/orders/ORD-1001/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "RETURN_WINDOW_EXPIRED"

    conn = sqlite3.connect(str(seeded_db))
    try:
        ret_count = conn.execute(
            "SELECT COUNT(*) FROM returns WHERE order_id = 'ORD-1001'"
        ).fetchone()[0]
        ev_count = conn.execute(
            "SELECT COUNT(*) FROM audit_events WHERE order_id = 'ORD-1001'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert ret_count == 0
    assert ev_count == 0


def test_r01_seeded_expired_order_is_ineligible(client: TestClient) -> None:
    order_resp = client.get("/api/orders/ORD-1003")
    assert order_resp.status_code == 200
    assert order_resp.json()["order"]["is_eligible_for_return"] is False

    create_resp = client.post(
        "/api/orders/ORD-1003/returns",
        json={"reason": "MISSING_PARTS"},
    )
    assert create_resp.status_code == 409
    assert create_resp.json()["error"]["code"] == "RETURN_WINDOW_EXPIRED"


def test_r01_duplicate_return_rejected_and_preserves_original(
    client: TestClient,
) -> None:
    first = client.post(
        "/api/orders/ORD-1001/returns",
        json={"reason": "WRONG_ITEM_DELIVERED"},
    )
    assert first.status_code == 201
    first_id = first.json()["return_request"]["id"]

    second = client.post(
        "/api/orders/ORD-1001/returns",
        json={"reason": "MISSING_PARTS"},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "DUPLICATE_RETURN"

    # Original return remains intact.
    fetched = client.get(f"/api/returns/{first_id}")
    assert fetched.status_code == 200
    assert fetched.json()["return_request"]["reason_code"] == "WRONG_ITEM_DELIVERED"
    assert fetched.json()["return_request"]["status"] == "REQUESTED"


def test_r01_rejected_return_still_counts_toward_one_request_limit(
    client: TestClient, fixed_clock: FixedClock, seeded_db: Path
) -> None:
    first = client.post(
        "/api/orders/ORD-1002/returns",
        json={"reason": "SIZE_OR_FIT_MISMATCH"},
    )
    assert first.status_code == 201
    return_id = first.json()["return_request"]["id"]

    reject = client.post(f"/api/returns/{return_id}/reject", json={"note": "Used item"})
    assert reject.status_code == 200
    assert reject.json()["return_request"]["status"] == "REJECTED"

    # Even well within the 14-day window, a second return for ORD-1002 is blocked.
    fixed_clock.set(fixed_clock.now_utc() + timedelta(hours=1))
    second = client.post(
        "/api/orders/ORD-1002/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert second.status_code == 409
    assert second.json()["error"]["code"] == "DUPLICATE_RETURN"

    conn = sqlite3.connect(str(seeded_db))
    try:
        rows = conn.execute(
            "SELECT id, status, reason_code FROM returns WHERE order_id = 'ORD-1002'"
        ).fetchall()
        audit_count = conn.execute(
            "SELECT COUNT(*) FROM audit_events WHERE order_id = 'ORD-1002'"
        ).fetchone()[0]
    finally:
        conn.close()
    assert rows == [(return_id, "REJECTED", "SIZE_OR_FIT_MISMATCH")]
    assert audit_count == 2


def test_r01_invalid_reason_and_missing_order(client: TestClient) -> None:
    bad_reason = client.post(
        "/api/orders/ORD-1001/returns",
        json={"reason": "CHANGED_MY_MIND"},
    )
    assert bad_reason.status_code == 422
    assert bad_reason.json()["error"]["code"] == "INVALID_RETURN_REASON"

    missing_order = client.post(
        "/api/orders/ORD-9999/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert missing_order.status_code == 404
    assert missing_order.json()["error"]["code"] == "ORDER_NOT_FOUND"
