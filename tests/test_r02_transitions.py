"""Requirement R02 tests: return state transitions and terminal state enforcement."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient


def _snapshot_return_counts(db_path: Path, return_id: str) -> tuple[str, int, int]:
    conn = sqlite3.connect(str(db_path))
    try:
        status = conn.execute("SELECT status FROM returns WHERE id = ?", (return_id,)).fetchone()[0]
        audit_count = conn.execute(
            "SELECT COUNT(*) FROM audit_events WHERE return_id = ?", (return_id,)
        ).fetchone()[0]
        refund_count = conn.execute(
            "SELECT COUNT(*) FROM refunds WHERE return_id = ?", (return_id,)
        ).fetchone()[0]
    finally:
        conn.close()
    return status, audit_count, refund_count


def test_r02_disallowed_transitions_return_409_and_preserve_state(
    client: TestClient, seeded_db: Path
) -> None:
    created = client.post(
        "/api/orders/ORD-1001/returns",
        json={"reason": "DEFECTIVE_ON_ARRIVAL"},
    )
    assert created.status_code == 201
    return_id = created.json()["return_request"]["id"]

    # Cannot refund while still REQUESTED; durable state and counts must stay unchanged.
    before_req = _snapshot_return_counts(seeded_db, return_id)
    assert before_req == ("REQUESTED", 1, 0)
    premature_refund = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "premature-key"},
    )
    assert premature_refund.status_code == 409
    assert premature_refund.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert _snapshot_return_counts(seeded_db, return_id) == before_req

    # Approve -> APPROVED.
    approved = client.post(f"/api/returns/{return_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["return_request"]["status"] == "APPROVED"

    # Re-approving or rejecting an APPROVED return is disallowed.
    before_app = _snapshot_return_counts(seeded_db, return_id)
    assert before_app == ("APPROVED", 2, 0)
    for action in ("approve", "reject"):
        conflict = client.post(f"/api/returns/{return_id}/{action}")
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
        assert _snapshot_return_counts(seeded_db, return_id) == before_app

    # Record refund -> REFUND_RECORDED (terminal).
    refunded = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "terminal-key"},
    )
    assert refunded.status_code == 201

    before_ref = _snapshot_return_counts(seeded_db, return_id)
    assert before_ref == ("REFUND_RECORDED", 3, 1)
    for action in ("approve", "reject"):
        terminal_conflict = client.post(f"/api/returns/{return_id}/{action}")
        assert terminal_conflict.status_code == 409
        assert terminal_conflict.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
        assert _snapshot_return_counts(seeded_db, return_id) == before_ref


def test_r02_rejection_branch_blocks_refund_and_creates_no_ledger_row(
    client: TestClient, seeded_db: Path
) -> None:
    created = client.post(
        "/api/orders/ORD-1002/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert created.status_code == 201
    return_id = created.json()["return_request"]["id"]

    rejected = client.post(
        f"/api/returns/{return_id}/reject",
        json={"note": "Serial number mismatch"},
    )
    assert rejected.status_code == 200
    assert rejected.json()["return_request"]["status"] == "REJECTED"

    before_rej = _snapshot_return_counts(seeded_db, return_id)
    assert before_rej == ("REJECTED", 2, 0)

    # Attempting to approve, re-reject, or refund a REJECTED return must fail with 409.
    for action in ("approve", "reject"):
        decision_conflict = client.post(f"/api/returns/{return_id}/{action}")
        assert decision_conflict.status_code == 409
        assert decision_conflict.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
        assert _snapshot_return_counts(seeded_db, return_id) == before_rej

    refund_rejected = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "rejected-refund-attempt"},
    )
    assert refund_rejected.status_code == 409
    assert refund_rejected.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    assert _snapshot_return_counts(seeded_db, return_id) == before_rej
