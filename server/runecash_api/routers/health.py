"""Public health endpoint."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from runecash_api.db import get_conn, get_schema_version
from runecash_api.domain import format_utc_ms, now_utc_ms

router = APIRouter(prefix="/api/v1", tags=["health"])


@router.get("/health")
def health() -> dict[str, Any]:
    with get_conn() as conn:
        schema_version = get_schema_version(conn)
    return {
        "status": "ok",
        "protocol_version": 1,
        "schema_version": schema_version,
        "server_time": format_utc_ms(now_utc_ms()),
    }
