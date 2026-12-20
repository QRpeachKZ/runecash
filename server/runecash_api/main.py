"""FastAPI application entrypoint with startup migrations and error envelope handling."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg import Error as PgError

from runecash_api.config import get_settings
from runecash_api.db import close_pool, init_pool, run_migrations, translate_pg_error
from runecash_api.errors import ApiError
from runecash_api.routers import (
    accounts,
    analytics,
    categories,
    health,
    sync,
    transactions,
)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    if settings.auto_migrate:
        run_migrations(settings.database_url)
    init_pool(settings.database_url)
    try:
        yield
    finally:
        close_pool()


def create_app() -> FastAPI:
    app = FastAPI(
        title="RuneCash API",
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )

    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, exc: ApiError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_envelope())

    @app.exception_handler(PgError)
    async def handle_pg_error(_request: Request, exc: PgError) -> JSONResponse:
        translated = translate_pg_error(exc)
        if translated is not None:
            return JSONResponse(
                status_code=translated.status_code, content=translated.to_envelope()
            )
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "database_error",
                    "message": "Unexpected database error",
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=400,
            content={
                "error": {
                    "code": "invalid_field",
                    "message": "Request validation failed",
                    "details": {"errors": exc.errors()},
                }
            },
        )

    app.include_router(health.router)
    app.include_router(sync.router)
    app.include_router(accounts.router)
    app.include_router(categories.router)
    app.include_router(transactions.router)
    app.include_router(analytics.router)
    return app


app = create_app()
