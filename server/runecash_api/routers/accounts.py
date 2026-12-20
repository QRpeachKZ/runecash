"""Agent whoami and Account CRUD endpoints with SQL-computed balances."""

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
    serialize_account_row,
    validate_account_payload,
    validate_uuidv7,
)
from runecash_api.errors import ApiError

router = APIRouter(prefix="/api/v1", tags=["accounts"])


@router.get("/whoami")
def whoami(auth: TokenRecord = Depends(require_agent_read)) -> dict[str, Any]:
    return {
        "origin": auth.origin,
        "permissions": auth.permissions,
        "scope": auth.scope,
    }


@router.get("/accounts")
def list_accounts(
    include_archived: bool = True,
    auth: TokenRecord = Depends(require_agent_read),
) -> dict[str, Any]:
    _ = auth
    archived_filter = "" if include_archived else "AND a.archived_at IS NULL"
    with get_conn() as conn:
        rows = conn.execute(
            f"""
            SELECT
                a.id,
                a.name,
                a.currency,
                a.opening_balance_minor,
                a.opening_balance_at,
                a.archived_at,
                a.updated_at,
                a.deleted_at,
                (
                    a.opening_balance_minor + COALESCE(SUM(
                        CASE
                            WHEN t.id IS NOT NULL AND t.deleted_at IS NULL AND t.status = 'confirmed' THEN
                                CASE
                                    WHEN t.type IN ('income', 'transfer_in') THEN t.amount_minor
                                    WHEN t.type IN ('expense', 'transfer_out') THEN -t.amount_minor
                                    ELSE 0
                                END
                            ELSE 0
                        END
                    ), 0)
                )::BIGINT AS confirmed_balance_minor,
                COALESCE(SUM(
                    CASE
                        WHEN t.id IS NOT NULL AND t.deleted_at IS NULL AND t.status = 'draft' THEN
                            CASE
                                WHEN t.type IN ('income', 'transfer_in') THEN t.amount_minor
                                WHEN t.type IN ('expense', 'transfer_out') THEN -t.amount_minor
                                ELSE 0
                            END
                        ELSE 0
                    END
                ), 0)::BIGINT AS draft_delta_minor,
                COALESCE(SUM(
                    CASE
                        WHEN t.id IS NOT NULL AND t.deleted_at IS NULL AND t.status = 'draft' THEN 1
                        ELSE 0
                    END
                ), 0)::BIGINT AS draft_count
            FROM accounts a
            LEFT JOIN transactions t ON t.account_id = a.id
            WHERE a.deleted_at IS NULL {archived_filter}
            GROUP BY a.id
            ORDER BY a.id ASC
            """
        ).fetchall()

    accounts = []
    for row in rows:
        item = serialize_account_row(row)
        item["confirmed_balance_minor"] = int(row["confirmed_balance_minor"])
        item["draft_delta_minor"] = int(row["draft_delta_minor"])
        item["draft_count"] = int(row["draft_count"])
        accounts.append(item)

    return {"accounts": accounts}


@router.post("/accounts", status_code=201)
async def create_account(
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
        "name": body.get("name"),
        "currency": body.get("currency"),
        "opening_balance_minor": body.get("opening_balance_minor", 0),
        "opening_balance_at": body.get("opening_balance_at") or now_str,
        "archived_at": body.get("archived_at"),
        "updated_at": now_str,
        "deleted_at": None,
    }
    canonical = validate_account_payload(candidate)

    def _create() -> tuple[int, dict[str, Any]]:
        with get_conn() as conn, conn.transaction():
            acquire_write_lock(conn)
            existing = conn.execute(
                "SELECT * FROM accounts WHERE id = %s", (canonical["id"],)
            ).fetchone()
            if existing is not None:
                existing_dict = serialize_account_row(existing)
                compare_fields = (
                    "name",
                    "currency",
                    "opening_balance_minor",
                    "opening_balance_at",
                    "archived_at",
                    "deleted_at",
                )
                if all(existing_dict[k] == canonical[k] for k in compare_fields):
                    return 200, {"account": existing_dict}
                raise ApiError(
                    "idempotency_conflict",
                    f"Account '{canonical['id']}' already exists with different fields",
                    status_code=409,
                )

            seq = next_server_seq(conn)
            conn.execute(
                """
                INSERT INTO accounts (
                    id, name, currency, opening_balance_minor, opening_balance_at,
                    archived_at, updated_at, deleted_at, server_seq
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    canonical["id"],
                    canonical["name"],
                    canonical["currency"],
                    canonical["opening_balance_minor"],
                    canonical["opening_balance_at"],
                    canonical["archived_at"],
                    canonical["updated_at"],
                    None,
                    seq,
                ),
            )
            write_audit_log(
                conn,
                entity_type="account",
                entity_id=canonical["id"],
                action="create",
                actor=auth.origin,
                before=None,
                after=canonical,
            )
            return 201, {"account": canonical}

    status_code, payload = await run_in_threadpool(_create)
    response.status_code = status_code
    return payload


@router.patch("/accounts/{account_id}")
async def update_account(
    account_id: str,
    request: Request,
    auth: TokenRecord = Depends(require_agent_write),
) -> dict[str, Any]:
    validate_uuidv7(account_id, "account_id")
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
                "SELECT * FROM accounts WHERE id = %s AND deleted_at IS NULL",
                (account_id,),
            ).fetchone()
            if row is None:
                raise ApiError("not_found", f"Account '{account_id}' not found", status_code=404)

            before = serialize_account_row(row)
            merged = dict(before)
            for field in (
                "name",
                "currency",
                "opening_balance_minor",
                "opening_balance_at",
                "archived_at",
            ):
                if field in body:
                    merged[field] = body[field]
            merged["updated_at"] = format_utc_ms(ensure_monotonic_updated_at(row["updated_at"]))
            canonical = validate_account_payload(merged)

            seq = next_server_seq(conn)
            conn.execute(
                """
                UPDATE accounts
                SET name = %s,
                    currency = %s,
                    opening_balance_minor = %s,
                    opening_balance_at = %s,
                    archived_at = %s,
                    updated_at = %s,
                    server_seq = %s
                WHERE id = %s
                """,
                (
                    canonical["name"],
                    canonical["currency"],
                    canonical["opening_balance_minor"],
                    canonical["opening_balance_at"],
                    canonical["archived_at"],
                    canonical["updated_at"],
                    seq,
                    account_id,
                ),
            )
            write_audit_log(
                conn,
                entity_type="account",
                entity_id=account_id,
                action="update",
                actor=auth.origin,
                before=before,
                after=canonical,
            )
            return {"account": canonical}

    return await run_in_threadpool(_update)


@router.delete("/accounts/{account_id}")
def delete_account(
    account_id: str,
    auth: TokenRecord = Depends(require_agent_write),
) -> dict[str, Any]:
    validate_uuidv7(account_id, "account_id")
    with get_conn() as conn, conn.transaction():
        acquire_write_lock(conn)
        row = conn.execute(
            "SELECT * FROM accounts WHERE id = %s AND deleted_at IS NULL",
            (account_id,),
        ).fetchone()
        if row is None:
            raise ApiError("not_found", f"Account '{account_id}' not found", status_code=404)

        before = serialize_account_row(row)
        ts = ensure_monotonic_updated_at(row["updated_at"])
        ts_str = format_utc_ms(ts)
        after = {**before, "deleted_at": ts_str, "updated_at": ts_str}

        seq = next_server_seq(conn)
        conn.execute(
            """
            UPDATE accounts
            SET deleted_at = %s, updated_at = %s, server_seq = %s
            WHERE id = %s
            """,
            (ts_str, ts_str, seq, account_id),
        )
        write_audit_log(
            conn,
            entity_type="account",
            entity_id=account_id,
            action="delete",
            actor=auth.origin,
            before=before,
            after=after,
        )

    return {"account": after}
