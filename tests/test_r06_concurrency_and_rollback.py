"""Requirement R06 integration tests: simultaneous refund attempts and atomic rollback."""

from __future__ import annotations

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import FixedClock, Settings
from app.main import create_app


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


def _run_concurrent_refund_http(
    seeded_db: Path,
    fixed_clock: FixedClock,
    return_id: str,
    keys: tuple[str, str],
) -> list[tuple[int, dict]]:
    """Run two simultaneous POST /refund HTTP requests using independent TestClients."""
    barrier = threading.Barrier(2, timeout=5.0)

    def worker(idem_key: str) -> tuple[int, dict]:
        app = create_app(settings=Settings(db_path=seeded_db), clock=fixed_clock)
        with TestClient(app) as worker_client:
            barrier.wait()
            response = worker_client.post(
                f"/api/returns/{return_id}/refund",
                headers={"Idempotency-Key": idem_key},
            )
            return response.status_code, response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        future_a = pool.submit(worker, keys[0])
        future_b = pool.submit(worker, keys[1])
        return [future_a.result(timeout=10.0), future_b.result(timeout=10.0)]


def test_r06_concurrent_same_return_same_key_yields_one_201_and_one_200(
    client: TestClient, seeded_db: Path, fixed_clock: FixedClock
) -> None:
    return_id = _create_and_approve(client, "ORD-1001")
    shared_key = "concurrent-same-key-01"

    results = _run_concurrent_refund_http(
        seeded_db, fixed_clock, return_id, (shared_key, shared_key)
    )
    statuses = {status for status, _ in results}
    assert statuses == {201, 200}

    receipts = [body["refund"] for _, body in results]
    assert receipts[0] == receipts[1]
    assert receipts[0]["amount_paise"] == 449900
    assert receipts[0]["currency"] == "INR"

    # Independent SQLite connection confirms exactly one refund row and one REFUND_RECORDED event.
    conn = sqlite3.connect(str(seeded_db))
    conn.row_factory = sqlite3.Row
    try:
        ret_status = conn.execute(
            "SELECT status FROM returns WHERE id = ?", (return_id,)
        ).fetchone()["status"]
        refund_rows = conn.execute(
            "SELECT id, idempotency_key, amount_paise, currency FROM refunds WHERE return_id = ?",
            (return_id,),
        ).fetchall()
        audit_count = conn.execute(
            "SELECT COUNT(*) FROM audit_events "
            "WHERE return_id = ? AND event_type = 'REFUND_RECORDED'",
            (return_id,),
        ).fetchone()[0]
    finally:
        conn.close()

    assert ret_status == "REFUND_RECORDED"
    assert len(refund_rows) == 1
    assert refund_rows[0]["id"] == receipts[0]["id"]
    assert refund_rows[0]["idempotency_key"] == shared_key
    assert audit_count == 1


def test_r06_concurrent_same_return_different_keys_yields_one_201_and_one_409(
    client: TestClient, seeded_db: Path, fixed_clock: FixedClock
) -> None:
    return_id = _create_and_approve(client, "ORD-1004")

    results = _run_concurrent_refund_http(
        seeded_db, fixed_clock, return_id, ("concurrent-key-alpha", "concurrent-key-beta")
    )
    by_status = {status: body for status, body in results}
    assert set(by_status.keys()) == {201, 409}
    assert by_status[409]["error"]["code"] == "REFUND_ALREADY_RECORDED"

    winning_receipt = by_status[201]["refund"]
    conn = sqlite3.connect(str(seeded_db))
    conn.row_factory = sqlite3.Row
    try:
        refund_rows = conn.execute(
            "SELECT id, idempotency_key FROM refunds WHERE return_id = ?",
            (return_id,),
        ).fetchall()
        audit_count = conn.execute(
            "SELECT COUNT(*) FROM audit_events "
            "WHERE return_id = ? AND event_type = 'REFUND_RECORDED'",
            (return_id,),
        ).fetchone()[0]
    finally:
        conn.close()

    assert len(refund_rows) == 1
    assert refund_rows[0]["id"] == winning_receipt["id"]
    assert refund_rows[0]["idempotency_key"] == winning_receipt["idempotency_key"]
    assert audit_count == 1


def test_r06_controlled_audit_write_failure_rolls_back_and_allows_clean_retry(
    client: TestClient, seeded_db: Path, fixed_clock: FixedClock
) -> None:
    """Deliberate fault injection via a temporary SQLite trigger on REFUND_RECORDED audit insert."""
    return_id = _create_and_approve(client, "ORD-1001")
    attempt_key = "fault-recovery-key-01"

    # Inject controlled failure at the final audit-write step inside the disposable test DB.
    conn = sqlite3.connect(str(seeded_db))
    try:
        conn.execute(
            """
            CREATE TRIGGER test_abort_refund_audit
            BEFORE INSERT ON audit_events
            WHEN NEW.event_type = 'REFUND_RECORDED'
            BEGIN
                SELECT RAISE(ABORT, 'injected audit write failure');
            END;
            """
        )
        conn.commit()
    finally:
        conn.close()

    # Exercise through the normal HTTP route with raise_server_exceptions=False to inspect rollback.
    app = create_app(settings=Settings(db_path=seeded_db), clock=fixed_clock)
    with TestClient(app, raise_server_exceptions=False) as fault_client:
        failed_resp = fault_client.post(
            f"/api/returns/{return_id}/refund",
            headers={"Idempotency-Key": attempt_key},
        )
    assert failed_resp.status_code == 500

    # Independent SQLite check: return stays APPROVED, 0 refund rows, 0 key reservations, 0 events.
    conn = sqlite3.connect(str(seeded_db))
    try:
        status_after_fail = conn.execute(
            "SELECT status FROM returns WHERE id = ?", (return_id,)
        ).fetchone()[0]
        refund_for_ret = conn.execute(
            "SELECT COUNT(*) FROM refunds WHERE return_id = ?", (return_id,)
        ).fetchone()[0]
        refund_for_key = conn.execute(
            "SELECT COUNT(*) FROM refunds WHERE idempotency_key = ?", (attempt_key,)
        ).fetchone()[0]
        refund_events = conn.execute(
            "SELECT COUNT(*) FROM audit_events "
            "WHERE return_id = ? AND event_type = 'REFUND_RECORDED'",
            (return_id,),
        ).fetchone()[0]
        # Remove the injected fault trigger in the disposable DB.
        conn.execute("DROP TRIGGER test_abort_refund_audit;")
        conn.commit()
    finally:
        conn.close()

    assert status_after_fail == "APPROVED"
    assert refund_for_ret == 0
    assert refund_for_key == 0
    assert refund_events == 0

    # Retry with the exact same key now succeeds cleanly as a fresh 201 commit.
    recovered = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": attempt_key},
    )
    assert recovered.status_code == 201
    recovered_body = recovered.json()
    assert recovered_body["idempotent_replay"] is False
    assert recovered_body["return_status"] == "REFUND_RECORDED"
    assert recovered_body["refund"]["amount_paise"] == 449900

    conn = sqlite3.connect(str(seeded_db))
    try:
        final_status = conn.execute(
            "SELECT status FROM returns WHERE id = ?", (return_id,)
        ).fetchone()[0]
        final_refunds = conn.execute(
            "SELECT COUNT(*) FROM refunds WHERE return_id = ?", (return_id,)
        ).fetchone()[0]
        final_events = conn.execute(
            "SELECT COUNT(*) FROM audit_events "
            "WHERE return_id = ? AND event_type = 'REFUND_RECORDED'",
            (return_id,),
        ).fetchone()[0]
    finally:
        conn.close()

    assert final_status == "REFUND_RECORDED"
    assert final_refunds == 1
    assert final_events == 1
