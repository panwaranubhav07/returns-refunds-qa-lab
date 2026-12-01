"""Shared business workflow logic for both JSON API and server-rendered UI routes."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import timedelta
from typing import Any

from app.config import Clock, format_utc_iso, parse_utc_iso
from app.db import REQUIRED_TABLES, write_transaction
from app.models import (
    RETURN_REASONS,
    RETURN_WINDOW_HOURS,
    AppError,
    AuditEventResponse,
    ErrorCode,
    EventType,
    LinkedReturnSummary,
    OrderDetailResponse,
    OrderStatus,
    OrderSummary,
    RefundReceipt,
    RefundResponse,
    ReturnDetailResponse,
    ReturnStatus,
    ReturnSummary,
    format_inr_code,
)


def _compute_eligibility(
    order_row: sqlite3.Row,
    return_row: sqlite3.Row | None,
    now_iso_dt: Any,
) -> tuple[bool, str, str]:
    delivered_dt = parse_utc_iso(order_row["delivered_at"])
    deadline_dt = delivered_dt + timedelta(hours=RETURN_WINDOW_HOURS)
    deadline_iso = format_utc_iso(deadline_dt)

    if return_row is not None:
        return (
            False,
            f"Return {return_row['id']} already exists ({return_row['status']}).",
            deadline_iso,
        )
    if order_row["order_status"] != OrderStatus.DELIVERED:
        return False, "Only delivered orders are eligible for return.", deadline_iso
    if now_iso_dt > deadline_dt:
        return (
            False,
            f"Return window expired after {deadline_iso} (14 days from delivery).",
            deadline_iso,
        )
    return True, "Eligible within the 14-day (336-hour) UTC return window.", deadline_iso


def _row_to_linked_return(return_row: sqlite3.Row | None) -> LinkedReturnSummary | None:
    if return_row is None:
        return None
    return LinkedReturnSummary(
        id=return_row["id"],
        status=ReturnStatus(return_row["status"]),
        reason_code=return_row["reason_code"],
        reason_label=return_row["reason_label"],
        requested_at=return_row["requested_at"],
        updated_at=return_row["updated_at"],
    )


def _row_to_order_summary(
    order_row: sqlite3.Row,
    return_row: sqlite3.Row | None,
    clock: Clock,
) -> OrderSummary:
    eligible, reason, deadline_iso = _compute_eligibility(order_row, return_row, clock.now_utc())
    amount_paise = int(order_row["amount_paise"])
    return OrderSummary(
        id=order_row["id"],
        customer_name=order_row["customer_name"],
        customer_email=order_row["customer_email"],
        item_name=order_row["item_name"],
        item_sku=order_row["item_sku"],
        quantity=int(order_row["quantity"]),
        amount_paise=amount_paise,
        amount_display=format_inr_code(amount_paise),
        currency=order_row["currency"],
        order_status=OrderStatus(order_row["order_status"]),
        delivered_at=order_row["delivered_at"],
        return_deadline_at=deadline_iso,
        is_eligible_for_return=eligible,
        eligibility_reason=reason,
        linked_return=_row_to_linked_return(return_row),
    )


def _row_to_refund_receipt(refund_row: sqlite3.Row | None) -> RefundReceipt | None:
    if refund_row is None:
        return None
    amount_paise = int(refund_row["amount_paise"])
    return RefundReceipt(
        id=refund_row["id"],
        return_id=refund_row["return_id"],
        order_id=refund_row["order_id"],
        idempotency_key=refund_row["idempotency_key"],
        amount_paise=amount_paise,
        amount_display=format_inr_code(amount_paise),
        currency=refund_row["currency"],
        recorded_by=refund_row["recorded_by"],
        created_at=refund_row["created_at"],
    )


def _row_to_audit_event(event_row: sqlite3.Row) -> AuditEventResponse:
    return AuditEventResponse(
        id=int(event_row["id"]),
        entity_type=event_row["entity_type"],
        entity_id=event_row["entity_id"],
        return_id=event_row["return_id"],
        order_id=event_row["order_id"],
        event_type=EventType(event_row["event_type"]),
        actor=event_row["actor"],
        from_status=event_row["from_status"],
        to_status=event_row["to_status"],
        details=json.loads(event_row["details_json"]),
        created_at=event_row["created_at"],
    )


def _row_to_return_summary(row: sqlite3.Row) -> ReturnSummary:
    amount_paise = int(row["amount_paise"])
    return ReturnSummary(
        id=row["id"],
        order_id=row["order_id"],
        customer_name=row["customer_name"],
        item_name=row["item_name"],
        item_sku=row["item_sku"],
        amount_paise=amount_paise,
        amount_display=format_inr_code(amount_paise),
        currency=row["currency"],
        reason_code=row["reason_code"],
        reason_label=row["reason_label"],
        status=ReturnStatus(row["status"]),
        reviewer_note=row["reviewer_note"],
        requested_by=row["requested_by"],
        decided_by=row["decided_by"],
        requested_at=row["requested_at"],
        decided_at=row["decided_at"],
        updated_at=row["updated_at"],
        ui_refund_token=row["ui_refund_token"],
    )


def _insert_audit_event(
    conn: sqlite3.Connection,
    *,
    entity_type: str,
    entity_id: str,
    return_id: str,
    order_id: str,
    event_type: EventType,
    actor: str,
    from_status: str | None,
    to_status: str,
    details: dict[str, Any],
    created_at: str,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (
            entity_type,
            entity_id,
            return_id,
            order_id,
            event_type,
            actor,
            from_status,
            to_status,
            details_json,
            created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            entity_type,
            entity_id,
            return_id,
            order_id,
            event_type.value,
            actor,
            from_status,
            to_status,
            json.dumps(details, separators=(",", ":"), sort_keys=True),
            created_at,
        ),
    )


def validate_return_reason(raw_reason: str | None) -> tuple[str, str]:
    """Validate reason code against the server-controlled return reason catalog."""
    code = (raw_reason or "").strip().upper()
    if code not in RETURN_REASONS:
        allowed = ", ".join(RETURN_REASONS.keys())
        raise AppError(
            status_code=422,
            code=ErrorCode.INVALID_RETURN_REASON,
            message=f"Select a valid return reason ({allowed}).",
            details={"allowed_reasons": list(RETURN_REASONS.keys())},
        )
    return code, RETURN_REASONS[code]


def validate_idempotency_key(raw_key: str | None) -> str:
    """Validate that an idempotency key is present, non-blank, printable, and bounded."""
    if raw_key is None:
        raise AppError(
            status_code=422,
            code=ErrorCode.INVALID_IDEMPOTENCY_KEY,
            message="Idempotency-Key is required to record a refund.",
        )
    key = raw_key.strip()
    if not key or len(key) > 128 or any(ord(ch) < 32 or ord(ch) == 127 for ch in key):
        raise AppError(
            status_code=422,
            code=ErrorCode.INVALID_IDEMPOTENCY_KEY,
            message="Idempotency-Key must be a non-blank printable string up to 128 characters.",
        )
    return key


def check_health(conn: sqlite3.Connection) -> dict[str, Any]:
    """Verify database connectivity and required tables for readiness checks."""
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    existing_tables = {row["name"] for row in rows}
    missing = [table for table in REQUIRED_TABLES if table not in existing_tables]
    if missing:
        raise RuntimeError(f"Missing required schema tables: {', '.join(missing)}")
    orders_count = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
    return {
        "status": "ok",
        "database": "sqlite",
        "orders_count": orders_count,
    }


def get_overview_metrics(conn: sqlite3.Connection) -> dict[str, int]:
    """Compute live summary counts from persisted orders, returns, and refunds."""
    orders_count = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
    pending_reviews_count = int(
        conn.execute(
            "SELECT COUNT(*) FROM returns WHERE status = ?",
            (ReturnStatus.REQUESTED.value,),
        ).fetchone()[0]
    )
    approved_awaiting_refund_count = int(
        conn.execute(
            "SELECT COUNT(*) FROM returns WHERE status = ?",
            (ReturnStatus.APPROVED.value,),
        ).fetchone()[0]
    )
    recorded_refunds_count = int(conn.execute("SELECT COUNT(*) FROM refunds").fetchone()[0])
    return {
        "orders_count": orders_count,
        "pending_reviews_count": pending_reviews_count,
        "approved_awaiting_refund_count": approved_awaiting_refund_count,
        "recorded_refunds_count": recorded_refunds_count,
    }


def list_orders(conn: sqlite3.Connection, clock: Clock) -> list[OrderSummary]:
    """Return all demo orders ordered most-recently-delivered first with eligibility info."""
    order_rows = conn.execute("SELECT * FROM orders ORDER BY delivered_at DESC, id ASC").fetchall()
    return_rows = conn.execute("SELECT * FROM returns").fetchall()
    returns_by_order = {row["order_id"]: row for row in return_rows}
    return [
        _row_to_order_summary(order_row, returns_by_order.get(order_row["id"]), clock)
        for order_row in order_rows
    ]


def get_order_detail(conn: sqlite3.Connection, clock: Clock, order_id: str) -> OrderDetailResponse:
    """Fetch a single order with its linked return, refund receipt, and audit timeline."""
    order_row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order_row is None:
        raise AppError(
            status_code=404,
            code=ErrorCode.ORDER_NOT_FOUND,
            message=f"Order '{order_id}' was not found.",
        )

    return_row = conn.execute("SELECT * FROM returns WHERE order_id = ?", (order_id,)).fetchone()
    refund_row = None
    audit_rows: list[sqlite3.Row] = []
    if return_row is not None:
        refund_row = conn.execute(
            "SELECT * FROM refunds WHERE return_id = ?", (return_row["id"],)
        ).fetchone()
        audit_rows = conn.execute(
            "SELECT * FROM audit_events WHERE return_id = ? ORDER BY id ASC",
            (return_row["id"],),
        ).fetchall()

    return OrderDetailResponse(
        order=_row_to_order_summary(order_row, return_row, clock),
        refund=_row_to_refund_receipt(refund_row),
        audit_events=[_row_to_audit_event(row) for row in audit_rows],
    )


def list_returns(conn: sqlite3.Connection) -> list[ReturnSummary]:
    """Return all return requests for the reviewer queue."""
    rows = conn.execute(
        """
        SELECT
            r.*,
            o.customer_name,
            o.item_name,
            o.item_sku,
            o.amount_paise,
            o.currency
        FROM returns r
        JOIN orders o ON o.id = r.order_id
        ORDER BY
            CASE r.status
                WHEN 'REQUESTED' THEN 0
                WHEN 'APPROVED' THEN 1
                WHEN 'REFUND_RECORDED' THEN 2
                WHEN 'REJECTED' THEN 3
                ELSE 4
            END,
            r.updated_at DESC,
            r.id ASC
        """
    ).fetchall()
    return [_row_to_return_summary(row) for row in rows]


def get_return_detail(conn: sqlite3.Connection, return_id: str) -> ReturnDetailResponse:
    """Fetch a single return request, its parent order, refund receipt, and audit history."""
    row = conn.execute(
        """
        SELECT
            r.*,
            o.customer_name,
            o.item_name,
            o.item_sku,
            o.amount_paise,
            o.currency
        FROM returns r
        JOIN orders o ON o.id = r.order_id
        WHERE r.id = ?
        """,
        (return_id,),
    ).fetchone()
    if row is None:
        raise AppError(
            status_code=404,
            code=ErrorCode.RETURN_NOT_FOUND,
            message=f"Return '{return_id}' was not found.",
        )

    order_row = conn.execute("SELECT * FROM orders WHERE id = ?", (row["order_id"],)).fetchone()
    refund_row = conn.execute("SELECT * FROM refunds WHERE return_id = ?", (return_id,)).fetchone()
    audit_rows = conn.execute(
        "SELECT * FROM audit_events WHERE return_id = ? ORDER BY id ASC",
        (return_id,),
    ).fetchall()

    # Pass a dummy/epoch-safe comparison via existing return_row (already linked)
    delivered_dt = parse_utc_iso(order_row["delivered_at"])
    deadline_iso = format_utc_iso(delivered_dt + timedelta(hours=RETURN_WINDOW_HOURS))
    order_summary = OrderSummary(
        id=order_row["id"],
        customer_name=order_row["customer_name"],
        customer_email=order_row["customer_email"],
        item_name=order_row["item_name"],
        item_sku=order_row["item_sku"],
        quantity=int(order_row["quantity"]),
        amount_paise=int(order_row["amount_paise"]),
        amount_display=format_inr_code(int(order_row["amount_paise"])),
        currency=order_row["currency"],
        order_status=OrderStatus(order_row["order_status"]),
        delivered_at=order_row["delivered_at"],
        return_deadline_at=deadline_iso,
        is_eligible_for_return=False,
        eligibility_reason=f"Return {row['id']} already exists ({row['status']}).",
        linked_return=_row_to_linked_return(row),
    )

    return ReturnDetailResponse(
        return_request=_row_to_return_summary(row),
        order=order_summary,
        refund=_row_to_refund_receipt(refund_row),
        audit_events=[_row_to_audit_event(event) for event in audit_rows],
    )


def create_return(
    conn: sqlite3.Connection,
    clock: Clock,
    *,
    order_id: str,
    reason: str | None,
    actor: str,
) -> ReturnDetailResponse:
    """Create a return request in REQUESTED state under R01, R02, and R06."""
    reason_code, reason_label = validate_return_reason(reason)

    with write_transaction(conn):
        order_row = conn.execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
        if order_row is None:
            raise AppError(
                status_code=404,
                code=ErrorCode.ORDER_NOT_FOUND,
                message=f"Order '{order_id}' was not found.",
            )

        if order_row["order_status"] != OrderStatus.DELIVERED:
            raise AppError(
                status_code=409,
                code=ErrorCode.ORDER_NOT_DELIVERED,
                message="Only delivered orders can be returned.",
            )

        existing_return = conn.execute(
            "SELECT id, status FROM returns WHERE order_id = ?", (order_id,)
        ).fetchone()
        if existing_return is not None:
            raise AppError(
                status_code=409,
                code=ErrorCode.DUPLICATE_RETURN,
                message=(
                    f"Order '{order_id}' already has return '{existing_return['id']}' "
                    f"({existing_return['status']}). Only one return request is allowed per order."
                ),
                details={
                    "order_id": order_id,
                    "existing_return_id": existing_return["id"],
                    "existing_status": existing_return["status"],
                },
            )

        now_dt = clock.now_utc()
        delivered_dt = parse_utc_iso(order_row["delivered_at"])
        deadline_dt = delivered_dt + timedelta(hours=RETURN_WINDOW_HOURS)
        if now_dt > deadline_dt:
            raise AppError(
                status_code=409,
                code=ErrorCode.RETURN_WINDOW_EXPIRED,
                message=(
                    f"Return window expired at {format_utc_iso(deadline_dt)}. "
                    "Requests are accepted up to 14 days (336 hours) after delivery."
                ),
                details={
                    "order_id": order_id,
                    "delivered_at": order_row["delivered_at"],
                    "deadline_at": format_utc_iso(deadline_dt),
                    "checked_at": format_utc_iso(now_dt),
                },
            )

        now_iso = format_utc_iso(now_dt)
        return_id = f"RET-{uuid.uuid4().hex[:8].upper()}"
        ui_refund_token = f"ui-rfnd-{uuid.uuid4().hex[:12]}"

        conn.execute(
            """
            INSERT INTO returns (
                id,
                order_id,
                reason_code,
                reason_label,
                status,
                reviewer_note,
                ui_refund_token,
                requested_by,
                decided_by,
                requested_at,
                decided_at,
                updated_at
            ) VALUES (?, ?, ?, ?, ?, NULL, ?, ?, NULL, ?, NULL, ?)
            """,
            (
                return_id,
                order_id,
                reason_code,
                reason_label,
                ReturnStatus.REQUESTED.value,
                ui_refund_token,
                actor,
                now_iso,
                now_iso,
            ),
        )
        _insert_audit_event(
            conn,
            entity_type="RETURN",
            entity_id=return_id,
            return_id=return_id,
            order_id=order_id,
            event_type=EventType.RETURN_REQUESTED,
            actor=actor,
            from_status=None,
            to_status=ReturnStatus.REQUESTED.value,
            details={"reason_code": reason_code, "reason_label": reason_label},
            created_at=now_iso,
        )

    return get_return_detail(conn, return_id)


def _decide_return(
    conn: sqlite3.Connection,
    clock: Clock,
    *,
    return_id: str,
    target_status: ReturnStatus,
    event_type: EventType,
    actor: str,
    note: str | None,
) -> ReturnDetailResponse:
    cleaned_note = note.strip() if note else None
    if cleaned_note == "":
        cleaned_note = None

    with write_transaction(conn):
        return_row = conn.execute("SELECT * FROM returns WHERE id = ?", (return_id,)).fetchone()
        if return_row is None:
            raise AppError(
                status_code=404,
                code=ErrorCode.RETURN_NOT_FOUND,
                message=f"Return '{return_id}' was not found.",
            )

        current_status = return_row["status"]
        if current_status != ReturnStatus.REQUESTED.value:
            raise AppError(
                status_code=409,
                code=ErrorCode.INVALID_STATE_TRANSITION,
                message=(
                    f"Cannot transition return '{return_id}' from {current_status} "
                    f"to {target_status.value}."
                ),
                details={
                    "return_id": return_id,
                    "current_status": current_status,
                    "requested_status": target_status.value,
                },
            )

        now_iso = format_utc_iso(clock.now_utc())
        conn.execute(
            """
            UPDATE returns
            SET status = ?,
                reviewer_note = ?,
                decided_by = ?,
                decided_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                target_status.value,
                cleaned_note,
                actor,
                now_iso,
                now_iso,
                return_id,
            ),
        )
        _insert_audit_event(
            conn,
            entity_type="RETURN",
            entity_id=return_id,
            return_id=return_id,
            order_id=return_row["order_id"],
            event_type=event_type,
            actor=actor,
            from_status=current_status,
            to_status=target_status.value,
            details={"note": cleaned_note} if cleaned_note else {},
            created_at=now_iso,
        )

    return get_return_detail(conn, return_id)


def approve_return(
    conn: sqlite3.Connection,
    clock: Clock,
    *,
    return_id: str,
    actor: str,
    note: str | None = None,
) -> ReturnDetailResponse:
    """Transition a REQUESTED return to APPROVED."""
    return _decide_return(
        conn,
        clock,
        return_id=return_id,
        target_status=ReturnStatus.APPROVED,
        event_type=EventType.RETURN_APPROVED,
        actor=actor,
        note=note,
    )


def reject_return(
    conn: sqlite3.Connection,
    clock: Clock,
    *,
    return_id: str,
    actor: str,
    note: str | None = None,
) -> ReturnDetailResponse:
    """Transition a REQUESTED return to REJECTED (terminal)."""
    return _decide_return(
        conn,
        clock,
        return_id=return_id,
        target_status=ReturnStatus.REJECTED,
        event_type=EventType.RETURN_REJECTED,
        actor=actor,
        note=note,
    )


def record_refund(
    conn: sqlite3.Connection,
    clock: Clock,
    *,
    return_id: str,
    idempotency_key: str | None,
    actor: str,
) -> RefundResponse:
    """Record one simulated refund atomically or replay an existing receipt under R03/R04/R06."""
    key = validate_idempotency_key(idempotency_key)

    with write_transaction(conn):
        return_row = conn.execute("SELECT * FROM returns WHERE id = ?", (return_id,)).fetchone()
        if return_row is None:
            raise AppError(
                status_code=404,
                code=ErrorCode.RETURN_NOT_FOUND,
                message=f"Return '{return_id}' was not found.",
            )

        # 1. Look up the supplied key first.
        key_refund = conn.execute(
            "SELECT * FROM refunds WHERE idempotency_key = ?", (key,)
        ).fetchone()
        if key_refund is not None:
            # 2. Same key + same return -> replay original receipt (200), no new writes.
            if key_refund["return_id"] == return_id:
                receipt = _row_to_refund_receipt(key_refund)
                assert receipt is not None
                return RefundResponse(
                    idempotent_replay=True,
                    return_status=ReturnStatus(return_row["status"]),
                    refund=receipt,
                )
            # 3. Same key + different return -> 409 conflict.
            raise AppError(
                status_code=409,
                code=ErrorCode.IDEMPOTENCY_KEY_CONFLICT,
                message=(
                    f"Idempotency-Key '{key}' is already bound to return "
                    f"'{key_refund['return_id']}' and cannot be reused for '{return_id}'."
                ),
                details={
                    "idempotency_key": key,
                    "bound_return_id": key_refund["return_id"],
                    "requested_return_id": return_id,
                },
            )

        # 4. Check for an existing refund on this return under a different key.
        existing_refund = conn.execute(
            "SELECT * FROM refunds WHERE return_id = ?", (return_id,)
        ).fetchone()
        if existing_refund is not None:
            raise AppError(
                status_code=409,
                code=ErrorCode.REFUND_ALREADY_RECORDED,
                message=(
                    f"Return '{return_id}' already has refund '{existing_refund['id']}' "
                    "recorded with a different Idempotency-Key."
                ),
                details={
                    "return_id": return_id,
                    "existing_refund_id": existing_refund["id"],
                },
            )

        # 5. Validate that the return is currently APPROVED.
        current_status = return_row["status"]
        if current_status != ReturnStatus.APPROVED.value:
            raise AppError(
                status_code=409,
                code=ErrorCode.INVALID_STATE_TRANSITION,
                message=(
                    f"Cannot record refund for return '{return_id}' in status "
                    f"{current_status}; return must be APPROVED."
                ),
                details={
                    "return_id": return_id,
                    "current_status": current_status,
                    "required_status": ReturnStatus.APPROVED.value,
                },
            )

        # Derive amount and INR currency strictly from the persisted order.
        order_row = conn.execute(
            "SELECT * FROM orders WHERE id = ?", (return_row["order_id"],)
        ).fetchone()
        if order_row is None:
            raise AppError(
                status_code=404,
                code=ErrorCode.ORDER_NOT_FOUND,
                message=f"Order '{return_row['order_id']}' was not found.",
            )

        amount_paise = int(order_row["amount_paise"])
        currency = order_row["currency"]
        if amount_paise <= 0 or currency != "INR":
            raise AppError(
                status_code=409,
                code=ErrorCode.INVALID_MONETARY_AMOUNT,
                message="Order monetary amount or currency is invalid for refund.",
            )

        now_iso = format_utc_iso(clock.now_utc())
        refund_id = f"RFD-{uuid.uuid4().hex[:10].upper()}"

        conn.execute(
            """
            INSERT INTO refunds (
                id,
                return_id,
                order_id,
                idempotency_key,
                amount_paise,
                currency,
                recorded_by,
                created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                refund_id,
                return_id,
                order_row["id"],
                key,
                amount_paise,
                currency,
                actor,
                now_iso,
            ),
        )
        conn.execute(
            """
            UPDATE returns
            SET status = ?, updated_at = ?
            WHERE id = ?
            """,
            (ReturnStatus.REFUND_RECORDED.value, now_iso, return_id),
        )
        _insert_audit_event(
            conn,
            entity_type="REFUND",
            entity_id=refund_id,
            return_id=return_id,
            order_id=order_row["id"],
            event_type=EventType.REFUND_RECORDED,
            actor=actor,
            from_status=ReturnStatus.APPROVED.value,
            to_status=ReturnStatus.REFUND_RECORDED.value,
            details={
                "refund_id": refund_id,
                "amount_paise": amount_paise,
                "currency": currency,
                "idempotency_key": key,
            },
            created_at=now_iso,
        )

        created_row = conn.execute("SELECT * FROM refunds WHERE id = ?", (refund_id,)).fetchone()

    receipt = _row_to_refund_receipt(created_row)
    assert receipt is not None
    return RefundResponse(
        idempotent_replay=False,
        return_status=ReturnStatus.REFUND_RECORDED,
        refund=receipt,
    )
