"""State-based Push/Pull sync endpoints (mobile token only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from starlette.concurrency import run_in_threadpool

from runecash_api.auth import require_sync_auth
from runecash_api.config import TokenRecord
from runecash_api.db import get_conn
from runecash_api.domain import format_utc_ms, now_utc_ms
from runecash_api.errors import ApiError
from runecash_api.sync_engine import MAX_SYNC_BATCH_ITEMS, apply_push_batch, pull_changes

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])


def _parse_int_query(raw: str | None, *, default: int, field: str, error_code: str) -> int:
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ApiError(
            error_code,
            f"Query parameter '{field}' must be an integer",
            status_code=400,
            details={"field": field},
        ) from exc


@router.post("/push")
async def sync_push(
    request: Request,
    auth: tuple[TokenRecord, str] = Depends(require_sync_auth),
) -> dict[str, Any]:
    _, device_id = auth
    try:
        body = await request.json()
    except Exception as exc:
        raise ApiError("invalid_json", f"Invalid JSON request body: {exc}") from exc

    if not isinstance(body, dict):
        raise ApiError("invalid_field", "Request body must be a JSON object")

    protocol_version = body.get("protocol_version")
    if type(protocol_version) is not int or protocol_version != 1:
        raise ApiError(
            "unsupported_protocol_version",
            f"Unsupported protocol_version: {protocol_version!r} (expected 1)",
            status_code=400,
            details={"protocol_version": protocol_version},
        )

    items = body.get("items")
    if not isinstance(items, list):
        raise ApiError("invalid_field", "Field 'items' must be a JSON array")

    if len(items) > MAX_SYNC_BATCH_ITEMS:
        raise ApiError(
            "batch_limit_exceeded",
            f"Push batch cannot exceed {MAX_SYNC_BATCH_ITEMS} items",
            status_code=400,
            details={"max_items": MAX_SYNC_BATCH_ITEMS, "received": len(items)},
        )

    def _run_push() -> list[dict[str, Any]]:
        with get_conn() as conn, conn.transaction():
            return apply_push_batch(conn, items=items, device_id=device_id)

    results = await run_in_threadpool(_run_push)

    return {
        "protocol_version": 1,
        "server_time": format_utc_ms(now_utc_ms()),
        "results": results,
    }


@router.get("/pull")
def sync_pull(
    since_seq: str | None = None,
    limit: str | None = None,
    auth: tuple[TokenRecord, str] = Depends(require_sync_auth),
) -> dict[str, Any]:
    _ = auth
    parsed_since = _parse_int_query(
        since_seq, default=0, field="since_seq", error_code="invalid_field"
    )
    if parsed_since < 0:
        raise ApiError(
            "invalid_field",
            "Query parameter 'since_seq' must be >= 0",
            status_code=400,
            details={"since_seq": parsed_since},
        )

    parsed_limit = _parse_int_query(
        limit, default=500, field="limit", error_code="invalid_limit"
    )
    if not (1 <= parsed_limit <= 500):
        raise ApiError(
            "invalid_limit",
            "Query parameter 'limit' must be between 1 and 500",
            status_code=400,
            details={"limit": parsed_limit},
        )

    with get_conn() as conn:
        pulled = pull_changes(conn, since_seq=parsed_since, limit=parsed_limit)

    return {
        "protocol_version": 1,
        "server_time": format_utc_ms(now_utc_ms()),
        **pulled,
    }
