"""JSON HTTP API routes for health, orders, returns, and idempotent refunds."""

from __future__ import annotations

import sqlite3

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse

from app import workflow
from app.config import Clock, Settings
from app.db import get_connection
from app.deps import get_clock, get_db, get_settings
from app.models import (
    CreateReturnRequest,
    HealthResponse,
    OrderDetailResponse,
    OrderSummary,
    RefundResponse,
    ReturnDetailResponse,
    ReviewDecisionRequest,
)

router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["Health"])
def health_check(request: Request) -> JSONResponse | HealthResponse:
    """Readiness check verifying the configured SQLite file and schema are usable."""
    settings: Settings = get_settings(request)
    if not settings.db_path.exists():
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "database": "sqlite",
                "detail": "Database file not found. Run `uv run python -m app.seed`.",
            },
        )
    conn: sqlite3.Connection | None = None
    try:
        conn = get_connection(settings.db_path)
        payload = workflow.check_health(conn)
        return HealthResponse(**payload)
    except Exception as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "unavailable",
                "database": "sqlite",
                "detail": str(exc),
            },
        )
    finally:
        if conn is not None:
            conn.close()


@router.get("/api/orders", response_model=list[OrderSummary], tags=["Orders"])
def api_list_orders(
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> list[OrderSummary]:
    """List demo orders with UTC return window eligibility and linked return summary."""
    return workflow.list_orders(conn, clock)


@router.get("/api/orders/{order_id}", response_model=OrderDetailResponse, tags=["Orders"])
def api_get_order(
    order_id: str,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> OrderDetailResponse:
    """Get a single order, eligibility evaluation, refund receipt, and audit timeline."""
    return workflow.get_order_detail(conn, clock, order_id)


@router.post(
    "/api/orders/{order_id}/returns",
    response_model=ReturnDetailResponse,
    status_code=201,
    tags=["Returns"],
)
def api_create_return(
    order_id: str,
    payload: CreateReturnRequest,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> ReturnDetailResponse:
    """Create a return request in REQUESTED state within the 14-day UTC return window."""
    return workflow.create_return(
        conn,
        clock,
        order_id=order_id,
        reason=payload.reason,
        actor=settings.customer_actor,
    )


@router.get("/api/returns/{return_id}", response_model=ReturnDetailResponse, tags=["Returns"])
def api_get_return(
    return_id: str,
    conn: sqlite3.Connection = Depends(get_db),
) -> ReturnDetailResponse:
    """Read a persisted return request, linked refund receipt, and audit entries."""
    return workflow.get_return_detail(conn, return_id)


@router.post(
    "/api/returns/{return_id}/approve",
    response_model=ReturnDetailResponse,
    tags=["Review"],
)
def api_approve_return(
    return_id: str,
    payload: ReviewDecisionRequest | None = None,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> ReturnDetailResponse:
    """Approve a REQUESTED return."""
    note = payload.note if payload is not None else None
    return workflow.approve_return(
        conn,
        clock,
        return_id=return_id,
        actor=settings.reviewer_actor,
        note=note,
    )


@router.post(
    "/api/returns/{return_id}/reject",
    response_model=ReturnDetailResponse,
    tags=["Review"],
)
def api_reject_return(
    return_id: str,
    payload: ReviewDecisionRequest | None = None,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> ReturnDetailResponse:
    """Reject a REQUESTED return (terminal)."""
    note = payload.note if payload is not None else None
    return workflow.reject_return(
        conn,
        clock,
        return_id=return_id,
        actor=settings.reviewer_actor,
        note=note,
    )


@router.post(
    "/api/returns/{return_id}/refund",
    response_model=RefundResponse,
    responses={
        200: {"description": "Idempotent replay of existing refund receipt"},
        201: {"description": "Refund recorded for the first time"},
    },
    tags=["Refunds"],
)
def api_record_refund(
    return_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    """Record a simulated INR refund or replay an existing receipt for the same Idempotency-Key."""
    result = workflow.record_refund(
        conn,
        clock,
        return_id=return_id,
        idempotency_key=idempotency_key,
        actor=settings.reviewer_actor,
    )
    return JSONResponse(
        status_code=200 if result.idempotent_replay else 201,
        content=result.model_dump(mode="json"),
    )
