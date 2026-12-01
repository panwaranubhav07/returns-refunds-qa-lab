"""FastAPI application factory, exception handling, and local server entry point."""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.config import Clock, Settings, SystemClock, display_utc, format_utc_iso
from app.models import AppError, ErrorCode
from app.routes_api import router as api_router
from app.routes_ui import router as ui_router
from app.routes_ui import templates

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app(
    settings: Settings | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Create the configured FastAPI application for the Returns & Refunds QA Lab."""
    app = FastAPI(
        title="Returns & Refunds Software QA Lab",
        version="0.1.0",
        description=(
            "Local portfolio workbench by Anubhav Panwar demonstrating 14-day UTC return "
            "eligibility, explicit state transitions, atomic audit logging, and idempotent "
            "simulated INR refunds."
        ),
    )
    app.state.settings = settings or Settings.from_env()
    app.state.clock = clock or SystemClock()

    @app.exception_handler(AppError)
    async def app_error_handler(_request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {
                    "code": exc.code.value,
                    "message": exc.message,
                    "details": exc.details,
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": ErrorCode.VALIDATION_ERROR.value,
                    "message": "Request validation failed.",
                    "details": {
                        "path": request.url.path,
                        "errors": exc.errors(),
                    },
                }
            },
        )

    @app.exception_handler(sqlite3.OperationalError)
    async def sqlite_operational_handler(
        request: Request, exc: sqlite3.OperationalError
    ) -> JSONResponse | HTMLResponse:
        message = (
            f"Database is not ready ({exc}). Run `uv run python -m app.seed` to initialize it."
        )
        if request.url.path.startswith("/api") or request.url.path == "/health":
            return JSONResponse(
                status_code=503,
                content={
                    "error": {
                        "code": "DATABASE_UNAVAILABLE",
                        "message": message,
                        "details": {},
                    }
                },
            )
        return templates.TemplateResponse(
            request,
            "error.html",
            {
                "request": request,
                "active_nav": "overview",
                "current_utc": display_utc(format_utc_iso(app.state.clock.now_utc())),
                "return_reasons": {},
                "notice_kind": None,
                "notice_text": None,
                "error_message": message,
                "error_code": "DATABASE_UNAVAILABLE",
                "page_title": "Database Not Initialized — Returns & Refunds QA Lab",
                "status_code": 503,
                "back_url": "/health",
                "back_label": "Check /health status",
            },
            status_code=503,
        )

    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    app.include_router(api_router)
    app.include_router(ui_router)
    return app


app = create_app()
