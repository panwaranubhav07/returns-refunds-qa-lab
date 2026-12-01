# Workflow & HTTP Contract — Returns & Refunds Software QA Lab

This contract defines the business rules (`R01`–`R06`), error payload structure, state machine, HTTP endpoints, and test traceability for Milestone 1.

## 1. Requirements & Traceability Matrix

| ID | Business Rule | Verification Coverage |
|---|---|---|
| **R01** | Delivered orders are eligible for return through `delivered_at + 14 * 24 hours` inclusive in timezone-aware UTC. One item per order and at most one return request over the order's lifetime (even if rejected). | `tests/test_r01_eligibility_and_uniqueness.py` (`test_r01_exact_14_day_cutoff_succeeds`, `test_r01_one_second_late_returns_409_expired`, `test_r01_duplicate_return_rejected_and_preserves_original`, `test_r01_rejected_return_still_counts_toward_one_request_limit`) |
| **R02** | Creating an eligible return sets status to `REQUESTED`. Reviewer transitions `REQUESTED` to `APPROVED` or `REJECTED`. Only `APPROVED` can transition to `REFUND_RECORDED`. `REJECTED` and `REFUND_RECORDED` are terminal. | `tests/test_r02_transitions.py` (`test_r02_disallowed_transitions_return_409_and_preserve_state`, `test_r02_rejection_branch_blocks_refund_and_creates_no_ledger_row`) |
| **R03** | Mock refund amount (integer paise) and `INR` currency come strictly from the persisted order. At most one ledger row per return. | `tests/test_r03_r04_r06_refund_idempotency.py`, SQLite `CHECK (amount_paise > 0)` and `CHECK (currency = 'INR')` |
| **R04** | Refund recording requires an `Idempotency-Key`. First success returns `201` with a refund ID. Replay with the same key for the same return returns `200` with the identical receipt. Reusing a key on another return, or sending a new key for an already-refunded return, returns `409`. Missing/blank keys return `422`. | `tests/test_r03_r04_r06_refund_idempotency.py` (`test_r03_r04_r06_refund_and_same_key_replay_with_independent_sqlite_check`, `test_r04_different_key_on_already_refunded_return_returns_409`, `test_r04_reuse_key_across_different_approved_return_returns_409`, `test_r04_missing_or_blank_idempotency_key_returns_422`) |
| **R05** | Customer views orders, requests returns, and reads outcomes. Reviewer views queue, approves/rejects, records refunds, and inspects receipts and audit timelines. UI and API share workflow logic. | `tests/test_r05_ui_flows.py` (`test_r05_ui_overview_orders_and_review_pages_render`, `test_r05_ui_end_to_end_customer_to_reviewer_refund_and_hidden_token_replay`, `test_r05_ui_expired_order_inline_conflict_feedback`) |
| **R06** | Every successful transition persists a business audit event. Refund ledger row, idempotency key, return status update, and `REFUND_RECORDED` event commit atomically in one `BEGIN IMMEDIATE` SQLite transaction. | `tests/test_r03_r04_r06_refund_idempotency.py`, `tests/test_r02_transitions.py` |

## 2. State Machine

```text
  [DELIVERED Order] ──(within 14*24h UTC, no prior return)──▶ REQUESTED
                                                                │
                                      ┌─────────────────────────┴─────────────────────────┐
                                      ▼                                                   ▼
                                  APPROVED                                            REJECTED (terminal)
                                      │
                        (valid Idempotency-Key, 1st commit)
                                      ▼
                              REFUND_RECORDED (terminal)
```

## 3. Error Payload & Stable Codes

All API errors return JSON in this shape:

```json
{
  "error": {
    "code": "RETURN_WINDOW_EXPIRED",
    "message": "Return window expired at 2026-11-25T12:00:00Z. Requests are accepted up to 14 days (336 hours) after delivery.",
    "details": {
      "order_id": "ORD-1003"
    }
  }
}
```

| HTTP | Code | Cause |
|---|---|---|
| `404` | `ORDER_NOT_FOUND`, `RETURN_NOT_FOUND` | Referenced order or return ID does not exist |
| `422` | `INVALID_RETURN_REASON`, `INVALID_IDEMPOTENCY_KEY`, `VALIDATION_ERROR` | Missing/blank/oversized key, unknown reason code, or malformed payload |
| `409` | `RETURN_WINDOW_EXPIRED` | `now_utc > delivered_at + 14 * 24 hours` |
| `409` | `DUPLICATE_RETURN` | Order already has a return (including `REJECTED`) |
| `409` | `INVALID_STATE_TRANSITION` | Disallowed workflow state transition |
| `409` | `IDEMPOTENCY_KEY_CONFLICT` | `Idempotency-Key` already belongs to a different return |
| `409` | `REFUND_ALREADY_RECORDED` | Return already has a refund under a different `Idempotency-Key` |
| `503` | `DATABASE_UNAVAILABLE` | SQLite file missing or schema not initialized |

## 4. Allowed Return Reasons

- `DAMAGED_IN_TRANSIT` — Item arrived damaged or broken
- `WRONG_ITEM_DELIVERED` — Wrong item or variant delivered
- `DEFECTIVE_ON_ARRIVAL` — Product defective on arrival
- `MISSING_PARTS` — Missing parts or accessories
- `SIZE_OR_FIT_MISMATCH` — Size or fit does not match order

## 5. HTTP Examples (Including Same-Key Replay)

### Check readiness (`GET /health`)
```http
GET /health HTTP/1.1
Host: 127.0.0.1:8000
```
Response (`200 OK`):
```json
{
  "status": "ok",
  "database": "sqlite",
  "orders_count": 5
}
```

### Create a return (`POST /api/orders/ORD-1001/returns`)
```http
POST /api/orders/ORD-1001/returns HTTP/1.1
Content-Type: application/json

{"reason": "DAMAGED_IN_TRANSIT"}
```
Response (`201 Created`):
```json
{
  "return_request": {
    "id": "RET-1A2B3C4D",
    "order_id": "ORD-1001",
    "status": "REQUESTED",
    "amount_paise": 449900,
    "amount_display": "INR 4,499.00",
    "currency": "INR"
  }
}
```

### Approve return (`POST /api/returns/{return_id}/approve`)
```http
POST /api/returns/RET-1A2B3C4D/approve HTTP/1.1
Content-Type: application/json

{"note": "Verified damage evidence"}
```
Response (`200 OK`): returns updated `ReturnDetailResponse` with `"status": "APPROVED"`.

### Record refund (`POST /api/returns/{return_id}/refund`) — First call (`201`)
```http
POST /api/returns/RET-1A2B3C4D/refund HTTP/1.1
Idempotency-Key: demo-refund-key-01
```
Response (`201 Created`):
```json
{
  "idempotent_replay": false,
  "return_status": "REFUND_RECORDED",
  "refund": {
    "id": "RFD-9F8E7D6C5B",
    "return_id": "RET-1A2B3C4D",
    "order_id": "ORD-1001",
    "idempotency_key": "demo-refund-key-01",
    "amount_paise": 449900,
    "amount_display": "INR 4,499.00",
    "currency": "INR"
  }
}
```

### Same-key replay (`POST /api/returns/{return_id}/refund`) — Retry (`200`)
```http
POST /api/returns/RET-1A2B3C4D/refund HTTP/1.1
Idempotency-Key: demo-refund-key-01
```
Response (`200 OK`):
```json
{
  "idempotent_replay": true,
  "return_status": "REFUND_RECORDED",
  "refund": {
    "id": "RFD-9F8E7D6C5B",
    "return_id": "RET-1A2B3C4D",
    "order_id": "ORD-1001",
    "idempotency_key": "demo-refund-key-01",
    "amount_paise": 449900,
    "amount_display": "INR 4,499.00",
    "currency": "INR"
  }
}
```

