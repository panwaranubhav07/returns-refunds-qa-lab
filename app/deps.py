"""FastAPI dependency providers for settings, UTC clock, and SQLite connections."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator

from fastapi import Request

from app.config import Clock, Settings
from app.db import get_connection


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_clock(request: Request) -> Clock:
    return request.app.state.clock


def get_db(request: Request) -> Iterator[sqlite3.Connection]:
    settings = get_settings(request)
    conn = get_connection(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()
