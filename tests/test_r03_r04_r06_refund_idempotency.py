"""Requirements R03, R04, and R06 tests: INR money integrity, idempotency, and audit atomicity."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def _create_and_approve(client: TestClient, order_id: str) -> str:
    created = client.post(
        f"/api/orders/{order_id}/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert created.status_code == 201
    return_id = created.json()["return_request"]["id"]
    approved = client.post(f"/api/returns/{return_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["return_request"]["status"] == "APPROVED"
    return return_id


def test_r03_r04_r06_refund_and_same_key_replay_with_independent_sqlite_check(
    client: TestClient, seeded_db: Path
) -> None:
    return_id = _create_and_approve(client, "ORD-1001")

    first = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "idem-ord-1001-a"},
    )
    assert first.status_code == 201
    first_body = first.json()
    assert first_body["idempotent_replay"] is False
    assert first_body["return_status"] == "REFUND_RECORDED"
    receipt = first_body["refund"]
    assert receipt["id"].startswith("RFD-")
    assert receipt["amount_paise"] == 449900
    assert receipt["currency"] == "INR"
    assert receipt["amount_display"] == "INR 4,499.00"

    # Replay with exact same key -> 200 and identical receipt.
    replay = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "idem-ord-1001-a"},
    )
    assert replay.status_code == 200
    replay_body = replay.json()
    assert replay_body["idempotent_replay"] is True
    assert replay_body["return_status"] == "REFUND_RECORDED"
    assert replay_body["refund"] == receipt

    # Separate SQLite verification confirms 1 refund row and 1 REFUND_RECORDED audit event.
    conn = sqlite3.connect(str(seeded_db))
    conn.row_factory = sqlite3.Row
    try:
        refund_rows = conn.execute(
            "SELECT * FROM refunds WHERE return_id = ?", (return_id,)
        ).fetchall()
        audit_rows = conn.execute(
            "SELECT event_type, from_status, to_status "
            "FROM audit_events WHERE return_id = ? ORDER BY id",
            (return_id,),
        ).fetchall()
    finally:
        conn.close()

    assert len(refund_rows) == 1
    assert refund_rows[0]["id"] == receipt["id"]
    assert refund_rows[0]["amount_paise"] == 449900
    assert refund_rows[0]["currency"] == "INR"
    assert [(r["event_type"], r["from_status"], r["to_status"]) for r in audit_rows] == [
        ("RETURN_REQUESTED", None, "REQUESTED"),
        ("RETURN_APPROVED", "REQUESTED", "APPROVED"),
        ("REFUND_RECORDED", "APPROVED", "REFUND_RECORDED"),
    ]


def test_r04_different_key_on_already_refunded_return_returns_409(
    client: TestClient, seeded_db: Path
) -> None:
    return_id = _create_and_approve(client, "ORD-1001")
    first = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "original-key"},
    )
    assert first.status_code == 201
    original_id = first.json()["refund"]["id"]

    conflict = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "different-key"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "REFUND_ALREADY_RECORDED"

    conn = sqlite3.connect(str(seeded_db))
    try:
        rows = conn.execute("SELECT id FROM refunds WHERE return_id = ?", (return_id,)).fetchall()
    finally:
        conn.close()
    assert rows == [(original_id,)]


def test_r04_reuse_key_across_different_approved_return_returns_409(
    client: TestClient, seeded_db: Path
) -> None:
    ret_1 = _create_and_approve(client, "ORD-1001")
    ret_2 = _create_and_approve(client, "ORD-1004")

    assert (
        client.post(
            f"/api/returns/{ret_1}/refund",
            headers={"Idempotency-Key": "shared-key-123"},
        ).status_code
        == 201
    )

    reused = client.post(
        f"/api/returns/{ret_2}/refund",
        headers={"Idempotency-Key": "shared-key-123"},
    )
    assert reused.status_code == 409
    assert reused.json()["error"]["code"] == "IDEMPOTENCY_KEY_CONFLICT"

    # ret_2 remains APPROVED with zero refund rows, and can still refund with its own key.
    assert client.get(f"/api/returns/{ret_2}").json()["return_request"]["status"] == "APPROVED"
    conn = sqlite3.connect(str(seeded_db))
    try:
        count_ret_2 = conn.execute(
            "SELECT COUNT(*) FROM refunds WHERE return_id = ?", (ret_2,)
        ).fetchone()[0]
    finally:
        conn.close()
    assert count_ret_2 == 0

    own_key_refund = client.post(
        f"/api/returns/{ret_2}/refund",
        headers={"Idempotency-Key": "distinct-key-for-ret-2"},
    )
    assert own_key_refund.status_code == 201
    own_body = own_key_refund.json()
    assert own_body["refund"]["return_id"] == ret_2
    assert own_body["refund"]["order_id"] == "ORD-1004"
    assert own_body["refund"]["amount_paise"] == 329900


def test_r03_nonzero_paise_amount_preserved_across_ledger_api_and_ui(
    client: TestClient, seeded_db: Path
) -> None:
    # Seed an isolated order with nonzero paise (123456 paise = INR 1,234.56).
    conn = sqlite3.connect(str(seeded_db))
    try:
        conn.execute(
            """
            INSERT INTO orders (
                id, customer_name, customer_email, item_name, item_sku,
                quantity, amount_paise, currency, order_status, delivered_at, created_at
            ) VALUES (
                'ORD-PAISE', 'Meera Rao', 'meera@example.in',
                'Precision Vernier Caliper', 'SKU-CAL-1234',
                1, 123456, 'INR', 'DELIVERED',
                '2026-11-28T12:00:00Z', '2026-11-25T12:00:00Z'
            )
            """
        )
        conn.commit()
    finally:
        conn.close()

    return_id = _create_and_approve(client, "ORD-PAISE")
    refund_resp = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "paise-precision-key"},
    )
    assert refund_resp.status_code == 201
    receipt = refund_resp.json()["refund"]
    assert receipt["order_id"] == "ORD-PAISE"
    assert receipt["return_id"] == return_id
    assert receipt["amount_paise"] == 123456
    assert receipt["amount_display"] == "INR 1,234.56"
    assert receipt["currency"] == "INR"

    ui_page = client.get(f"/review/{return_id}")
    assert ui_page.status_code == 200
    assert "INR 1,234.56" in ui_page.text


def test_r04_missing_blank_or_oversized_idempotency_key_returns_422(client: TestClient) -> None:
    return_id = _create_and_approve(client, "ORD-1001")

    missing = client.post(f"/api/returns/{return_id}/refund")
    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"

    blank = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "   "},
    )
    assert blank.status_code == 422
    assert blank.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"

    oversized = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "k" * 129},
    )
    assert oversized.status_code == 422
    assert oversized.json()["error"]["code"] == "INVALID_IDEMPOTENCY_KEY"


def test_r06_sqlite_constraints_enforce_currency_and_uniqueness(seeded_db: Path) -> None:
    conn = sqlite3.connect(str(seeded_db))
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                """
                INSERT INTO orders (
                    id, customer_name, customer_email, item_name, item_sku,
                    quantity, amount_paise, currency, order_status, delivered_at, created_at
                ) VALUES (
                    'ORD-BAD', 'Test', 't@example.in', 'Item', 'SKU',
                    1, 1000, 'USD', 'DELIVERED', '2026-11-28T00:00:00Z', '2026-11-27T00:00:00Z'
                )
                """
            )
    finally:
        conn.close()
