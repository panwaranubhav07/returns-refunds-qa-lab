"""Server-rendered Jinja2 UI routes sharing the exact workflow logic with the JSON API."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app import workflow
from app.config import Clock, Settings, display_utc, format_utc_iso
from app.deps import get_clock, get_db, get_settings
from app.models import RETURN_REASONS, AppError, format_inr_code, format_inr_symbol

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.filters["utc_display"] = display_utc
templates.env.filters["inr_symbol"] = format_inr_symbol
templates.env.filters["inr_code"] = format_inr_code

router = APIRouter(include_in_schema=False)

NOTICE_MESSAGES: dict[str, tuple[str, str]] = {
    "return_created": (
        "success",
        "Return request submitted and queued for reviewer decision.",
    ),
    "approved": (
        "success",
        "Return approved. You can now record one simulated refund.",
    ),
    "rejected": (
        "info",
        "Return rejected. This decision is terminal and blocks further returns for the order.",
    ),
    "refund_recorded": (
        "success",
        "Simulated refund recorded and receipt persisted to the ledger.",
    ),
    "refund_replayed": (
        "info",
        "Idempotent replay: same Idempotency-Key returned the existing refund receipt.",
    ),
}


def _base_context(
    request: Request,
    *,
    active_nav: str,
    clock: Clock,
    notice_key: str | None = None,
    error_message: str | None = None,
    error_code: str | None = None,
) -> dict[str, Any]:
    notice = NOTICE_MESSAGES.get(notice_key or "")
    return {
        "request": request,
        "active_nav": active_nav,
        "current_utc": display_utc(format_utc_iso(clock.now_utc())),
        "return_reasons": RETURN_REASONS,
        "notice_kind": notice[0] if notice else None,
        "notice_text": notice[1] if notice else None,
        "error_message": error_message,
        "error_code": error_code,
    }


@router.get("/", response_class=HTMLResponse)
def ui_overview(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> HTMLResponse:
    metrics = workflow.get_overview_metrics(conn)
    orders = workflow.list_orders(conn, clock)
    returns = workflow.list_returns(conn)
    context = {
        **_base_context(request, active_nav="overview", clock=clock),
        "page_title": "Overview — Returns & Refunds QA Lab",
        "metrics": metrics,
        "recent_orders": orders[:5],
        "recent_returns": returns[:4],
    }
    return templates.TemplateResponse(request, "overview.html", context)


@router.get("/orders", response_class=HTMLResponse)
def ui_orders(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> HTMLResponse:
    orders = workflow.list_orders(conn, clock)
    context = {
        **_base_context(request, active_nav="orders", clock=clock),
        "page_title": "Customer Orders — Returns & Refunds QA Lab",
        "orders": orders,
    }
    return templates.TemplateResponse(request, "orders.html", context)


@router.get("/orders/{order_id}", response_class=HTMLResponse)
def ui_order_detail(
    request: Request,
    order_id: str,
    notice: str | None = None,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> HTMLResponse:
    try:
        detail = workflow.get_order_detail(conn, clock, order_id)
    except AppError as exc:
        return templates.TemplateResponse(
            request,
            "error.html",
            {
                **_base_context(
                    request,
                    active_nav="orders",
                    clock=clock,
                    error_message=exc.message,
                    error_code=exc.code.value,
                ),
                "page_title": "Order Not Found — Returns & Refunds QA Lab",
                "status_code": exc.status_code,
                "back_url": "/orders",
                "back_label": "Back to Customer Orders",
            },
            status_code=exc.status_code,
        )

    context = {
        **_base_context(request, active_nav="orders", clock=clock, notice_key=notice),
        "page_title": f"Order {order_id} — Returns & Refunds QA Lab",
        "detail": detail,
        "selected_reason": "",
    }
    return templates.TemplateResponse(request, "order_detail.html", context)


@router.post("/orders/{order_id}/returns", response_class=HTMLResponse)
def ui_create_return(
    request: Request,
    order_id: str,
    reason: str = Form(""),
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        workflow.create_return(
            conn,
            clock,
            order_id=order_id,
            reason=reason,
            actor=settings.customer_actor,
        )
        return RedirectResponse(
            url=f"/orders/{order_id}?notice=return_created",
            status_code=303,
        )
    except AppError as exc:
        if exc.status_code == 404:
            return templates.TemplateResponse(
                request,
                "error.html",
                {
                    **_base_context(
                        request,
                        active_nav="orders",
                        clock=clock,
                        error_message=exc.message,
                        error_code=exc.code.value,
                    ),
                    "page_title": "Order Not Found — Returns & Refunds QA Lab",
                    "status_code": 404,
                    "back_url": "/orders",
                    "back_label": "Back to Customer Orders",
                },
                status_code=404,
            )

        detail = workflow.get_order_detail(conn, clock, order_id)
        context = {
            **_base_context(
                request,
                active_nav="orders",
                clock=clock,
                error_message=exc.message,
                error_code=exc.code.value,
            ),
            "page_title": f"Order {order_id} — Returns & Refunds QA Lab",
            "detail": detail,
            "selected_reason": reason,
        }
        return templates.TemplateResponse(
            request,
            "order_detail.html",
            context,
            status_code=exc.status_code,
        )


@router.get("/review", response_class=HTMLResponse)
def ui_review_queue(
    request: Request,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> HTMLResponse:
    returns = workflow.list_returns(conn)
    context = {
        **_base_context(request, active_nav="review", clock=clock),
        "page_title": "Review Queue — Returns & Refunds QA Lab",
        "returns": returns,
    }
    return templates.TemplateResponse(request, "review_list.html", context)


@router.get("/review/{return_id}", response_class=HTMLResponse)
def ui_review_detail(
    request: Request,
    return_id: str,
    notice: str | None = None,
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
) -> HTMLResponse:
    try:
        detail = workflow.get_return_detail(conn, return_id)
    except AppError as exc:
        return templates.TemplateResponse(
            request,
            "error.html",
            {
                **_base_context(
                    request,
                    active_nav="review",
                    clock=clock,
                    error_message=exc.message,
                    error_code=exc.code.value,
                ),
                "page_title": "Return Not Found — Returns & Refunds QA Lab",
                "status_code": exc.status_code,
                "back_url": "/review",
                "back_label": "Back to Review Queue",
            },
            status_code=exc.status_code,
        )

    context = {
        **_base_context(request, active_nav="review", clock=clock, notice_key=notice),
        "page_title": f"Return {return_id} — Review Workbench",
        "detail": detail,
        "draft_note": "",
    }
    return templates.TemplateResponse(request, "review_detail.html", context)


def _handle_review_decision_ui(
    request: Request,
    *,
    return_id: str,
    approve: bool,
    note: str,
    conn: sqlite3.Connection,
    clock: Clock,
    settings: Settings,
) -> Response:
    try:
        if approve:
            workflow.approve_return(
                conn,
                clock,
                return_id=return_id,
                actor=settings.reviewer_actor,
                note=note,
            )
            return RedirectResponse(
                url=f"/review/{return_id}?notice=approved",
                status_code=303,
            )
        workflow.reject_return(
            conn,
            clock,
            return_id=return_id,
            actor=settings.reviewer_actor,
            note=note,
        )
        return RedirectResponse(
            url=f"/review/{return_id}?notice=rejected",
            status_code=303,
        )
    except AppError as exc:
        if exc.status_code == 404:
            return templates.TemplateResponse(
                request,
                "error.html",
                {
                    **_base_context(
                        request,
                        active_nav="review",
                        clock=clock,
                        error_message=exc.message,
                        error_code=exc.code.value,
                    ),
                    "page_title": "Return Not Found — Returns & Refunds QA Lab",
                    "status_code": 404,
                    "back_url": "/review",
                    "back_label": "Back to Review Queue",
                },
                status_code=404,
            )
        detail = workflow.get_return_detail(conn, return_id)
        context = {
            **_base_context(
                request,
                active_nav="review",
                clock=clock,
                error_message=exc.message,
                error_code=exc.code.value,
            ),
            "page_title": f"Return {return_id} — Review Workbench",
            "detail": detail,
            "draft_note": note,
        }
        return templates.TemplateResponse(
            request,
            "review_detail.html",
            context,
            status_code=exc.status_code,
        )


@router.post("/review/{return_id}/approve", response_class=HTMLResponse)
def ui_approve_return(
    request: Request,
    return_id: str,
    note: str = Form(""),
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    return _handle_review_decision_ui(
        request,
        return_id=return_id,
        approve=True,
        note=note,
        conn=conn,
        clock=clock,
        settings=settings,
    )


@router.post("/review/{return_id}/reject", response_class=HTMLResponse)
def ui_reject_return(
    request: Request,
    return_id: str,
    note: str = Form(""),
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    return _handle_review_decision_ui(
        request,
        return_id=return_id,
        approve=False,
        note=note,
        conn=conn,
        clock=clock,
        settings=settings,
    )


@router.post("/review/{return_id}/refund", response_class=HTMLResponse)
def ui_record_refund(
    request: Request,
    return_id: str,
    idempotency_key: str = Form(""),
    conn: sqlite3.Connection = Depends(get_db),
    clock: Clock = Depends(get_clock),
    settings: Settings = Depends(get_settings),
) -> Response:
    try:
        result = workflow.record_refund(
            conn,
            clock,
            return_id=return_id,
            idempotency_key=idempotency_key,
            actor=settings.reviewer_actor,
        )
        notice_flag = "refund_replayed" if result.idempotent_replay else "refund_recorded"
        return RedirectResponse(
            url=f"/review/{return_id}?notice={notice_flag}",
            status_code=303,
        )
    except AppError as exc:
        if exc.status_code == 404:
            return templates.TemplateResponse(
                request,
                "error.html",
                {
                    **_base_context(
                        request,
                        active_nav="review",
                        clock=clock,
                        error_message=exc.message,
                        error_code=exc.code.value,
                    ),
                    "page_title": "Return Not Found — Returns & Refunds QA Lab",
                    "status_code": 404,
                    "back_url": "/review",
                    "back_label": "Back to Review Queue",
                },
                status_code=404,
            )

        detail = workflow.get_return_detail(conn, return_id)
        context = {
            **_base_context(
                request,
                active_nav="review",
                clock=clock,
                error_message=exc.message,
                error_code=exc.code.value,
            ),
            "page_title": f"Return {return_id} — Review Workbench",
            "detail": detail,
            "draft_note": "",
        }
        return templates.TemplateResponse(
            request,
            "review_detail.html",
            context,
            status_code=exc.status_code,
        )
