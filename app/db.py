"""SQLite connection management, schema initialization, and transaction boundaries."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    customer_name TEXT NOT NULL,
    customer_email TEXT NOT NULL,
    item_name TEXT NOT NULL,
    item_sku TEXT NOT NULL,
    quantity INTEGER NOT NULL CHECK (quantity = 1),
    amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
    currency TEXT NOT NULL CHECK (currency = 'INR'),
    order_status TEXT NOT NULL CHECK (order_status = 'DELIVERED'),
    delivered_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS returns (
    id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL UNIQUE REFERENCES orders(id) ON DELETE RESTRICT,
    reason_code TEXT NOT NULL,
    reason_label TEXT NOT NULL,
    status TEXT NOT NULL CHECK (
        status IN ('REQUESTED', 'APPROVED', 'REJECTED', 'REFUND_RECORDED')
    ),
    reviewer_note TEXT,
    ui_refund_token TEXT NOT NULL,
    requested_by TEXT NOT NULL,
    decided_by TEXT,
    requested_at TEXT NOT NULL,
    decided_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS refunds (
    id TEXT PRIMARY KEY,
    return_id TEXT NOT NULL UNIQUE REFERENCES returns(id) ON DELETE RESTRICT,
    order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
    idempotency_key TEXT NOT NULL UNIQUE,
    amount_paise INTEGER NOT NULL CHECK (amount_paise > 0),
    currency TEXT NOT NULL CHECK (currency = 'INR'),
    recorded_by TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL CHECK (entity_type IN ('RETURN', 'REFUND')),
    entity_id TEXT NOT NULL,
    return_id TEXT NOT NULL REFERENCES returns(id) ON DELETE RESTRICT,
    order_id TEXT NOT NULL REFERENCES orders(id) ON DELETE RESTRICT,
    event_type TEXT NOT NULL CHECK (
        event_type IN (
            'RETURN_REQUESTED',
            'RETURN_APPROVED',
            'RETURN_REJECTED',
            'REFUND_RECORDED'
        )
    ),
    actor TEXT NOT NULL,
    from_status TEXT,
    to_status TEXT NOT NULL,
    details_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_returns_status ON returns(status);
CREATE INDEX IF NOT EXISTS idx_audit_events_return_id ON audit_events(return_id, id);
"""

REQUIRED_TABLES = ("orders", "returns", "refunds", "audit_events")


def get_connection(db_path: Path) -> sqlite3.Connection:
    """Open a configured SQLite connection with FK enforcement and manual transactions."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(
        str(db_path),
        timeout=5.0,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    """Create tables and indexes if they do not exist."""
    conn.executescript(SCHEMA_SQL)


@contextmanager
def write_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Acquire an immediate write lock before reading mutable state and commit/rollback cleanly."""
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise
    else:
        if conn.in_transaction:
            conn.execute("COMMIT;")
