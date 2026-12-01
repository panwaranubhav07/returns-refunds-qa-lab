"""Application settings and UTC clock abstraction."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol


class Clock(Protocol):
    """Provides the current timezone-aware UTC timestamp."""

    def now_utc(self) -> datetime:
        """Return the current UTC datetime."""


class SystemClock:
    """Production clock using UTC truncated to whole seconds for consistent persistence."""

    def now_utc(self) -> datetime:
        return datetime.now(UTC).replace(microsecond=0)


class FixedClock:
    """Deterministic clock for tests and reproducible seeding."""

    def __init__(self, current: datetime) -> None:
        self._current = ensure_utc(current)

    def now_utc(self) -> datetime:
        return self._current

    def set(self, current: datetime) -> None:
        self._current = ensure_utc(current)


def ensure_utc(value: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def format_utc_iso(value: datetime) -> str:
    """Format a datetime as a normalized UTC ISO-8601 string with Z suffix."""
    utc_dt = ensure_utc(value).replace(microsecond=0)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_utc_iso(raw: str) -> datetime:
    """Parse a persisted ISO-8601 UTC timestamp string into an aware UTC datetime."""
    normalized = raw.strip()
    if normalized.endswith("Z"):
        normalized = f"{normalized[:-1]}+00:00"
    parsed = datetime.fromisoformat(normalized)
    return ensure_utc(parsed)


def display_utc(raw: str) -> str:
    """Format a persisted UTC ISO timestamp for UI presentation with explicit UTC label."""
    dt = parse_utc_iso(raw)
    return dt.strftime("%Y-%m-%d %H:%M:%S UTC")


@dataclass(frozen=True)
class Settings:
    """Runtime configuration for the local Returns & Refunds QA Lab."""

    db_path: Path
    host: str = "127.0.0.1"
    port: int = 8000
    customer_actor: str = "Demo Customer (Shopper View)"
    reviewer_actor: str = "Demo Reviewer (Ops Lead)"
    seed_actor: str = "Seed Utility"

    @classmethod
    def from_env(cls) -> Settings:
        raw_db = os.environ.get("RETURNS_LAB_DB", "data/returns_lab.db")
        raw_host = os.environ.get("RETURNS_LAB_HOST", "127.0.0.1")
        raw_port = int(os.environ.get("RETURNS_LAB_PORT", "8000"))
        return cls(
            db_path=Path(raw_db),
            host=raw_host,
            port=raw_port,
        )
