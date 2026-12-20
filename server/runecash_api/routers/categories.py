"""Agent 2-level Category CRUD endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from starlette.concurrency import run_in_threadpool

from runecash_api.audit import write_audit_log
from runecash_api.auth import require_agent_read, require_agent_write
from runecash_api.config import TokenRecord
from runecash_api.db import acquire_write_lock, get_conn, next_server_seq
from runecash_api.domain import (
    ensure_monotonic_updated_at,
    format_utc_ms,
    generate_uuidv7,
    now_utc_ms,
    serialize_category_row,
    validate_category_payload,
    validate_uuidv7,
)
from runecash_api.errors import ApiError
from runecash_api.sync_engine import _validate_category_db_invariants

router = APIRouter(prefix="/api/v1", tags=["categories"])


@router.get("/categories")
def list_categories(auth: TokenRecord = Depends(require_agent_read)) -> dict[str, Any]:
    _ = auth
    with get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM categories
            WHERE deleted_at IS NULL
            ORDER BY (parent_id IS NOT NULL) ASC, parent_id ASC NULLS FIRST, id ASC
            """
        ).fetchall()

    flat = [serialize_category_row(r) for r in rows]
    roots_by_id: dict[str, dict[str, Any]] = {}
    tree: list[dict[str, Any]] = []
    for cat in flat:
        if cat["parent_id"] is None:
            node = {**cat, "children": []}
            roots_by_id[cat["id"]] = node
            tree.append(node)
    for cat in flat:
        pid = cat["parent_id"]
        if pid is not None and pid in roots_by_id:
            roots_by_id[pid]["children"].append(cat)

    return {"categories": flat, "tree": tree}


@router.post("/categories", status_code=201)
async def create_category(
    request: Request,
    response: Response,
    auth: TokenRecord = Depends(require_agent_write),
) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception as exc:
        raise ApiError("invalid_json", f"Invalid JSON request body: {exc}") from exc

    if not isinstance(body, dict):
        raise ApiError("invalid_field", "Request body must be a JSON object")

    now_str = format_utc_ms(now_utc_ms())
    candidate = {
        "id": body.get("id") or generate_uuidv7(),
        "parent_id": body.get("parent_id"),
        "name": body.get("name"),
        "kind": body.get("kind"),
        "color": body.get("color"),
        "icon": body.get("icon"),
        "updated_at": now_str,
        "deleted_at": None,
    }
    canonical = validate_category_payload(candidate)

    def _create() -> tuple[int, dict[str, Any]]:
        with get_conn() as conn, conn.transaction():
            acquire_write_lock(conn)
            existing = conn.execute(
                "SELECT * FROM categories WHERE id = %s", (canonical["id"],)
            ).fetchone()
            if existing is not None:
                existing_dict = serialize_category_row(existing)
                compare_fields = ("parent_id", "name", "kind", "color", "icon", "deleted_at")
                if all(existing_dict[k] == canonical[k] for k in compare_fields):
                    return 200, {"category": existing_dict}
                raise ApiError(
                    "idempotency_conflict",
                    f"Category '{canonical['id']}' already exists with different fields",
                    status_code=409,
                )

            _validate_category_db_invariants(conn, canonical, None)
            seq = next_server_seq(conn)
            conn.execute(
                """
                INSERT INTO categories (
                    id, parent_id, name, kind, color, icon, updated_at, deleted_at, server_seq
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    canonical["id"],
                    canonical["parent_id"],
                    canonical["name"],
                    canonical["kind"],
                    canonical["color"],
                    canonical["icon"],
                    canonical["updated_at"],
                    None,
                    seq,
                ),
            )
            write_audit_log(
                conn,
                entity_type="category",
                entity_id=canonical["id"],
                action="create",
                actor=auth.origin,
                before=None,
                after=canonical,
            )
            return 201, {"category": canonical}

    status_code, payload = await run_in_threadpool(_create)
    response.status_code = status_code
    return payload


@router.patch("/categories/{category_id}")
async def update_category(
    category_id: str,
    request: Request,
    auth: TokenRecord = Depends(require_agent_write),
) -> dict[str, Any]:
    validate_uuidv7(category_id, "category_id")
    try:
        body = await request.json()
    except Exception as exc:
        raise ApiError("invalid_json", f"Invalid JSON request body: {exc}") from exc

    if not isinstance(body, dict):
        raise ApiError("invalid_field", "Request body must be a JSON object")

    def _update() -> dict[str, Any]:
        with get_conn() as conn, conn.transaction():
            acquire_write_lock(conn)
            row = conn.execute(
                "SELECT * FROM categories WHERE id = %s AND deleted_at IS NULL",
                (category_id,),
            ).fetchone()
            if row is None:
                raise ApiError("not_found", f"Category '{category_id}' not found", status_code=404)

            before = serialize_category_row(row)
            merged = dict(before)
            for field in ("parent_id", "name", "kind", "color", "icon"):
                if field in body:
                    merged[field] = body[field]
            merged["updated_at"] = format_utc_ms(ensure_monotonic_updated_at(row["updated_at"]))
            canonical = validate_category_payload(merged)
            _validate_category_db_invariants(conn, canonical, before)

            seq = next_server_seq(conn)
            conn.execute(
                """
                UPDATE categories
                SET parent_id = %s,
                    name = %s,
                    kind = %s,
                    color = %s,
                    icon = %s,
                    updated_at = %s,
                    server_seq = %s
                WHERE id = %s
                """,
                (
                    canonical["parent_id"],
                    canonical["name"],
                    canonical["kind"],
                    canonical["color"],
                    canonical["icon"],
                    canonical["updated_at"],
                    seq,
                    category_id,
                ),
            )
            write_audit_log(
                conn,
                entity_type="category",
                entity_id=category_id,
                action="update",
                actor=auth.origin,
                before=before,
                after=canonical,
            )
            return {"category": canonical}

    return await run_in_threadpool(_update)


@router.delete("/categories/{category_id}")
def delete_category(
    category_id: str,
    auth: TokenRecord = Depends(require_agent_write),
) -> dict[str, Any]:
    validate_uuidv7(category_id, "category_id")
    with get_conn() as conn, conn.transaction():
        acquire_write_lock(conn)
        row = conn.execute(
            "SELECT * FROM categories WHERE id = %s AND deleted_at IS NULL",
            (category_id,),
        ).fetchone()
        if row is None:
            raise ApiError("not_found", f"Category '{category_id}' not found", status_code=404)

        before = serialize_category_row(row)
        ts_str = format_utc_ms(ensure_monotonic_updated_at(row["updated_at"]))
        after = {**before, "deleted_at": ts_str, "updated_at": ts_str}

        seq = next_server_seq(conn)
        conn.execute(
            """
            UPDATE categories
            SET deleted_at = %s, updated_at = %s, server_seq = %s
            WHERE id = %s
            """,
            (ts_str, ts_str, seq, category_id),
        )
        write_audit_log(
            conn,
            entity_type="category",
            entity_id=category_id,
            action="delete",
            actor=auth.origin,
            before=before,
            after=after,
        )

    return {"category": after}
