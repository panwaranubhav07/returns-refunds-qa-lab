"""Domain constants, exceptions, money formatting, and Pydantic schemas."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

RETURN_WINDOW_DAYS = 14
RETURN_WINDOW_HOURS = RETURN_WINDOW_DAYS * 24


class OrderStatus(StrEnum):
    DELIVERED = "DELIVERED"


class ReturnStatus(StrEnum):
    REQUESTED = "REQUESTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    REFUND_RECORDED = "REFUND_RECORDED"


class EventType(StrEnum):
    RETURN_REQUESTED = "RETURN_REQUESTED"
    RETURN_APPROVED = "RETURN_APPROVED"
    RETURN_REJECTED = "RETURN_REJECTED"
    REFUND_RECORDED = "REFUND_RECORDED"


RETURN_REASONS: dict[str, str] = {
    "DAMAGED_IN_TRANSIT": "Item arrived damaged or broken",
    "WRONG_ITEM_DELIVERED": "Wrong item or variant delivered",
    "DEFECTIVE_ON_ARRIVAL": "Product defective on arrival",
    "MISSING_PARTS": "Missing parts or accessories",
    "SIZE_OR_FIT_MISMATCH": "Size or fit does not match order",
}


class ErrorCode(StrEnum):
    ORDER_NOT_FOUND = "ORDER_NOT_FOUND"
    RETURN_NOT_FOUND = "RETURN_NOT_FOUND"
    INVALID_RETURN_REASON = "INVALID_RETURN_REASON"
    INVALID_IDEMPOTENCY_KEY = "INVALID_IDEMPOTENCY_KEY"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    RETURN_WINDOW_EXPIRED = "RETURN_WINDOW_EXPIRED"
    DUPLICATE_RETURN = "DUPLICATE_RETURN"
    INVALID_STATE_TRANSITION = "INVALID_STATE_TRANSITION"
    IDEMPOTENCY_KEY_CONFLICT = "IDEMPOTENCY_KEY_CONFLICT"
    REFUND_ALREADY_RECORDED = "REFUND_ALREADY_RECORDED"
    ORDER_NOT_DELIVERED = "ORDER_NOT_DELIVERED"
    INVALID_MONETARY_AMOUNT = "INVALID_MONETARY_AMOUNT"


class AppError(Exception):
    """Structured domain error translated consistently for both JSON API and HTML UI."""

    def __init__(
        self,
        status_code: int,
        code: ErrorCode,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


def format_inr_symbol(amount_paise: int) -> str:
    """Format integer paise as Indian Rupees with two decimal places (e.g. ₹4,499.00)."""
    if amount_paise < 0:
        raise ValueError("amount_paise must be non-negative")
    rupees, paise = divmod(amount_paise, 100)
    return f"₹{rupees:,}.{paise:02d}"


def format_inr_code(amount_paise: int) -> str:
    """Format integer paise with explicit INR currency code (e.g. INR 4,499.00)."""
    if amount_paise < 0:
        raise ValueError("amount_paise must be non-negative")
    rupees, paise = divmod(amount_paise, 100)
    return f"INR {rupees:,}.{paise:02d}"


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: str
    database: str
    orders_count: int


class LinkedReturnSummary(BaseModel):
    id: str
    status: ReturnStatus
    reason_code: str
    reason_label: str
    requested_at: str
    updated_at: str


class OrderSummary(BaseModel):
    id: str
    customer_name: str
    customer_email: str
    item_name: str
    item_sku: str
    quantity: int
    amount_paise: int
    amount_display: str
    currency: str
    order_status: OrderStatus
    delivered_at: str
    return_deadline_at: str
    is_eligible_for_return: bool
    eligibility_reason: str
    linked_return: LinkedReturnSummary | None = None


class RefundReceipt(BaseModel):
    id: str
    return_id: str
    order_id: str
    idempotency_key: str
    amount_paise: int
    amount_display: str
    currency: str
    recorded_by: str
    created_at: str


class AuditEventResponse(BaseModel):
    id: int
    entity_type: str
    entity_id: str
    return_id: str
    order_id: str
    event_type: EventType
    actor: str
    from_status: str | None
    to_status: str
    details: dict[str, Any]
    created_at: str


class OrderDetailResponse(BaseModel):
    order: OrderSummary
    refund: RefundReceipt | None = None
    audit_events: list[AuditEventResponse] = Field(default_factory=list)


class CreateReturnRequest(BaseModel):
    reason: str = Field(..., min_length=1)


class ReviewDecisionRequest(BaseModel):
    note: str | None = Field(default=None, max_length=300)


class ReturnSummary(BaseModel):
    id: str
    order_id: str
    customer_name: str
    item_name: str
    item_sku: str
    amount_paise: int
    amount_display: str
    currency: str
    reason_code: str
    reason_label: str
    status: ReturnStatus
    reviewer_note: str | None
    requested_by: str
    decided_by: str | None
    requested_at: str
    decided_at: str | None
    updated_at: str
    ui_refund_token: str


class ReturnDetailResponse(BaseModel):
    return_request: ReturnSummary
    order: OrderSummary
    refund: RefundReceipt | None = None
    audit_events: list[AuditEventResponse] = Field(default_factory=list)


class RefundResponse(BaseModel):
    idempotent_replay: bool
    return_status: ReturnStatus
    refund: RefundReceipt
