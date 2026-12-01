"""Smoke tests for /health readiness and idempotent database seeding."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import FixedClock, Settings
from app.main import create_app
from app.seed import seed_demo_data


def test_health_returns_503_when_database_missing(tmp_path: Path, fixed_clock: FixedClock) -> None:
    missing_db = tmp_path / "nonexistent.db"
    app = create_app(settings=Settings(db_path=missing_db), clock=fixed_clock)
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_health_returns_503_when_schema_incomplete(tmp_path: Path, fixed_clock: FixedClock) -> None:
    empty_db = tmp_path / "empty.db"
    sqlite3.connect(str(empty_db)).close()
    app = create_app(settings=Settings(db_path=empty_db), clock=fixed_clock)
    with TestClient(app) as client:
        response = client.get("/health")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_health_returns_200_on_seeded_database(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload == {
        "status": "ok",
        "database": "sqlite",
        "orders_count": 5,
    }


def test_seed_is_idempotent_and_preserves_completed_actions(
    seeded_db: Path, fixed_clock: FixedClock, client: TestClient
) -> None:
    create_resp = client.post(
        "/api/orders/ORD-1001/returns",
        json={"reason": "DAMAGED_IN_TRANSIT"},
    )
    assert create_resp.status_code == 201
    return_id = create_resp.json()["return_request"]["id"]

    assert client.post(f"/api/returns/{return_id}/approve").status_code == 200
    refund_resp = client.post(
        f"/api/returns/{return_id}/refund",
        headers={"Idempotency-Key": "seed-preserve-key-1"},
    )
    assert refund_resp.status_code == 201
    original_refund_id = refund_resp.json()["refund"]["id"]

    # Running seed_demo_data a second time must preserve existing completed records.
    second_summary = seed_demo_data(seeded_db, clock=fixed_clock)
    assert second_summary.orders_inserted == 0
    assert second_summary.returns_inserted == 0
    assert second_summary.total_orders == 5

    detail_resp = client.get(f"/api/returns/{return_id}")
    assert detail_resp.status_code == 200
    detail = detail_resp.json()
    assert detail["return_request"]["status"] == "REFUND_RECORDED"
    assert detail["refund"]["id"] == original_refund_id
