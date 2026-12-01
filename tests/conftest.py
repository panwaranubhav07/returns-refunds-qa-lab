"""Shared pytest fixtures using isolated SQLite files and a controllable UTC clock."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import FixedClock, Settings
from app.main import create_app
from app.seed import seed_demo_data


@pytest.fixture
def fixed_clock() -> FixedClock:
    return FixedClock(datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC))


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path / "returns_lab_test.db"


@pytest.fixture
def seeded_db(db_path: Path, fixed_clock: FixedClock) -> Path:
    seed_demo_data(db_path, clock=fixed_clock)
    return db_path


@pytest.fixture
def client(seeded_db: Path, fixed_clock: FixedClock) -> TestClient:
    app = create_app(
        settings=Settings(db_path=seeded_db),
        clock=fixed_clock,
    )
    with TestClient(app) as test_client:
        yield test_client
