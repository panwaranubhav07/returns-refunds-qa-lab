"""Repeatable, idempotent seed utility and CLI for the Returns & Refunds QA Lab."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from app.config import Clock, Settings, SystemClock, format_utc_iso
from app.db import get_connection, init_schema, write_transaction
from app.models import EventType, OrderStatus, ReturnStatus


@dataclass(frozen=True)
class SeedSummary:
    db_path: str
    captured_run_time_utc: str
    orders_inserted: int
    returns_inserted: int
    total_orders: int
    total_returns: int


def seed_demo_data(db_path: Path, clock: Clock | None = None) -> SeedSummary:
    """Seed stable demo orders and one active return relative to a single captured run time.

    Running this twice against the same database preserves any completed actions
    because existing records are never overwritten.
    """
    active_clock = clock or SystemClock()
    reference_now = active_clock.now_utc()
    now_iso = format_utc_iso(reference_now)

    orders_spec = [
        {
            "id": "ORD-1001",
            "customer_name": "Aarav Mehta",
            "customer_email": "aarav.mehta@example.in",
            "item_name": "Astra Mechanical Keyboard (Tactile)",
            "item_sku": "SKU-KB-4499",
            "amount_paise": 449900,
            "delivered_at": format_utc_iso(reference_now - timedelta(days=2)),
            "created_at": format_utc_iso(reference_now - timedelta(days=5)),
        },
        {
            "id": "ORD-1002",
            "customer_name": "Priya Nair",
            "customer_email": "priya.nair@example.in",
            "item_name": "Nilgiri Ceramic Pour-Over Set",
            "item_sku": "SKU-CF-1850",
            "amount_paise": 185000,
            "delivered_at": format_utc_iso(reference_now - timedelta(days=5)),
            "created_at": format_utc_iso(reference_now - timedelta(days=8)),
        },
        {
            "id": "ORD-1003",
            "customer_name": "Rohan Kulkarni",
            "customer_email": "rohan.kulkarni@example.in",
            "item_name": "Monsoon Weatherproof Laptop Sleeve",
            "item_sku": "SKU-SL-1299",
            "amount_paise": 129900,
            "delivered_at": format_utc_iso(reference_now - timedelta(days=18)),
            "created_at": format_utc_iso(reference_now - timedelta(days=21)),
        },
        {
            "id": "ORD-1004",
            "customer_name": "Ananya Iyer",
            "customer_email": "ananya.iyer@example.in",
            "item_name": "Kaveri Noise-Isolating Earbuds",
            "item_sku": "SKU-EB-3299",
            "amount_paise": 329900,
            "delivered_at": format_utc_iso(reference_now - timedelta(days=3)),
            "created_at": format_utc_iso(reference_now - timedelta(days=6)),
        },
        {
            "id": "ORD-1005",
            "customer_name": "Vikram Deshmukh",
            "customer_email": "vikram.deshmukh@example.in",
            "item_name": "Solstice USB-C GaN Charger 65W",
            "item_sku": "SKU-CH-2199",
            "amount_paise": 219900,
            "delivered_at": format_utc_iso(reference_now - timedelta(days=1)),
            "created_at": format_utc_iso(reference_now - timedelta(days=4)),
        },
    ]

    conn = get_connection(db_path)
    try:
        init_schema(conn)
        orders_inserted = 0
        returns_inserted = 0

        with write_transaction(conn):
            for item in orders_spec:
                cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO orders (
                        id,
                        customer_name,
                        customer_email,
                        item_name,
                        item_sku,
                        quantity,
                        amount_paise,
                        currency,
                        order_status,
                        delivered_at,
                        created_at
                    ) VALUES (?, ?, ?, ?, ?, 1, ?, 'INR', ?, ?, ?)
                    """,
                    (
                        item["id"],
                        item["customer_name"],
                        item["customer_email"],
                        item["item_name"],
                        item["item_sku"],
                        item["amount_paise"],
                        OrderStatus.DELIVERED.value,
                        item["delivered_at"],
                        item["created_at"],
                    ),
                )
                orders_inserted += cursor.rowcount

            # Pre-seed one active REQUESTED return on ORD-1005 only if ORD-1005 has no return yet.
            existing_ret = conn.execute(
                "SELECT id FROM returns WHERE order_id = ?", ("ORD-1005",)
            ).fetchone()
            if existing_ret is None:
                ret_cursor = conn.execute(
                    """
                    INSERT OR IGNORE INTO returns (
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
                        "RET-1005",
                        "ORD-1005",
                        "DEFECTIVE_ON_ARRIVAL",
                        "Product defective on arrival",
                        ReturnStatus.REQUESTED.value,
                        "ui-rfnd-seed-ret1005",
                        "Demo Customer (Shopper View)",
                        now_iso,
                        now_iso,
                    ),
                )
                if ret_cursor.rowcount > 0:
                    returns_inserted += 1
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
                        ) VALUES (?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
                        """,
                        (
                            "RETURN",
                            "RET-1005",
                            "RET-1005",
                            "ORD-1005",
                            EventType.RETURN_REQUESTED.value,
                            "Demo Customer (Shopper View)",
                            ReturnStatus.REQUESTED.value,
                            json.dumps(
                                {
                                    "reason_code": "DEFECTIVE_ON_ARRIVAL",
                                    "reason_label": "Product defective on arrival",
                                },
                                separators=(",", ":"),
                                sort_keys=True,
                            ),
                            now_iso,
                        ),
                    )

        total_orders = int(conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0])
        total_returns = int(conn.execute("SELECT COUNT(*) FROM returns").fetchone()[0])
        return SeedSummary(
            db_path=str(db_path),
            captured_run_time_utc=now_iso,
            orders_inserted=orders_inserted,
            returns_inserted=returns_inserted,
            total_orders=total_orders,
            total_returns=total_returns,
        )
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Seed the Returns & Refunds Software QA Lab SQLite database."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=None,
        help="Path to SQLite database (defaults to RETURNS_LAB_DB or data/returns_lab.db).",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="Remove an existing SQLite database at the target path before seeding.",
    )
    args = parser.parse_args()

    settings = Settings.from_env()
    target_db = args.db or settings.db_path
    if args.fresh and target_db.exists():
        target_db.unlink()

    summary = seed_demo_data(target_db)
    print(
        f"Seeded {summary.db_path} at {summary.captured_run_time_utc} | "
        f"orders +{summary.orders_inserted} (total {summary.total_orders}) | "
        f"returns +{summary.returns_inserted} (total {summary.total_returns})"
    )


if __name__ == "__main__":
    main()
