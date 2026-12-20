"""Agent Transactions CRUD and atomic Transfer creation endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.concurrency import run_in_threadpool

from runecash_api.audit import write_audit_log
from runecash_api.auth import require_agent_read, require_agent_write
from runecash_api.config import TokenRecord
from runecash_api.db import acquire_write_lock, get_conn, next_server_seq
from runecash_api.domain import (
    TX_STATUSES,
    ensure_monotonic_updated_at,
    format_utc_ms,
    generate_uuidv7,
    now_utc_ms,
    parse_filter_timestamp,
    serialize_transaction_row,
    validate_amount_minor,
    validate_optional_str,
    validate_origin,
    validate_tags,
    validate_timestamp,
    validate_transaction_payload,
    validate_uuidv7,
)
from runecash_api.errors import ApiError
from runecash_api.sync_engine import _validate_transaction_db_invariants

router = APIRouter(prefix="/api/v1", tags=["transactions"])


def _check_origin_not_spoofed(body: dict[str, Any], token_origin: str) -> None:
    if "origin" in body and body["origin"] is not None and body["origin"] != token_origin:
        raise ApiError(
            "origin_mismatch",
            f"Request origin '{body['origin']}' conflicts with token origin '{token_origin}'",
            status_code=403,
            details={"expected_origin": token_origin, "supplied_origin": body["origin"]},
        )


def _resolve_idempotency_id(body: dict[str, Any]) -> str:
    raw_idem = body.get("idempotency_key")
    raw_id = body.get("id")
    if raw_idem is not None and raw_id is not None and raw_idem != raw_id:
        raise ApiError(
            "invalid_field",
            "When both 'id' and 'idempotency_key' are provided they must match",
            status_code=400,
        )
    chosen = raw_idem if raw_idem is not None else raw_id
    if chosen is None:
        return generate_uuidv7()
    return validate_uuidv7(chosen, "idempotency_key" if raw_idem is not None else "id")


@router.get("/transactions")
def list_transactions(
    from_ts: str | None = Query(default=None, alias="from"),
    to_ts: str | None = Query(default=None, alias="to"),
    account_id: str | None = None,
    category_id: str | None = None,
    parent_category_id: str | None = None,
    status: str | None = None,
    tag: str | None = None,
    q: str | None = None,
    origin: str | None = None,
    limit: int = 50,
    offset: int = 0,
    auth: TokenRecord = Depends(require_agent_read),
) -> dict[str, Any]:
    _ = auth
    if not (1 <= limit <= 100):
        raise ApiError(
            "invalid_limit",
            "Query parameter 'limit' must be between 1 and 100",
            status_code=400,
            details={"limit": limit},
        )
    if offset < 0:
        raise ApiError(
            "invalid_field",
            "Query parameter 'offset' must be >= 0",
            status_code=400,
        )

    conditions = ["t.deleted_at IS NULL"]
    params: list[Any] = []

    if from_ts is not None:
        dt_from = parse_filter_timestamp(from_ts, "from", end_of_day=False)
        conditions.append("t.occurred_at >= %s")
        params.append(dt_from)

    if to_ts is not None:
        dt_to = parse_filter_timestamp(to_ts, "to", end_of_day=True)
        conditions.append("t.occurred_at <= %s")
        params.append(dt_to)

    if account_id is not None:
        validate_uuidv7(account_id, "account_id")
        conditions.append("t.account_id = %s")
        params.append(account_id)

    if category_id is not None:
        validate_uuidv7(category_id, "category_id")
        conditions.append("t.category_id = %s")
        params.append(category_id)

    if parent_category_id is not None:
        validate_uuidv7(parent_category_id, "parent_category_id")
        conditions.append(
            "(t.category_id = %s OR t.category_id IN (SELECT id FROM categories WHERE parent_id = %s))"
        )
        params.extend([parent_category_id, parent_category_id])

    if status is not None:
        if status not in TX_STATUSES:
            raise ApiError("invalid_field", "Field 'status' must be 'confirmed' or 'draft'")
        conditions.append("t.status = %s")
        params.append(status)

    if tag is not None:
        cleaned_tag = tag.strip()
        if not cleaned_tag:
            raise ApiError("invalid_field", "Query parameter 'tag' cannot be blank")
        conditions.append("%s = ANY(t.tags)")
        params.append(cleaned_tag)

    if q is not None and q != "":
        conditions.append("t.note ILIKE %s")
        params.append(f"%{q}%")

    if origin is not None:
        if origin == "agent:":
            conditions.append("t.origin LIKE %s")
            params.append("agent:%")
        else:
            validate_origin(origin)
            conditions.append("t.origin = %s")
            params.append(origin)

    where_sql = " AND ".join(conditions)

    with get_conn() as conn:
        count_row = conn.execute(
            f"SELECT COUNT(*)::BIGINT AS total FROM transactions t WHERE {where_sql}",
            params,
        ).fetchone()
        total = int(count_row["total"]) if count_row else 0

        rows = conn.execute(
            f"""
            SELECT t.*
            FROM transactions t
            WHERE {where_sql}
            ORDER BY t.occurred_at DESC, t.id DESC
            LIMIT %s OFFSET %s
            """,
            [*params, limit, offset],
        ).fetchall()

    return {
        "transactions": [serialize_transaction_row(r) for r in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.post("/transactions", status_code=201)
async def create_transaction(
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

    _check_origin_not_spoofed(body, auth.origin)
    tx_id = _resolve_idempotency_id(body)
    now_str = format_utc_ms(now_utc_ms())

    candidate = {
        "id": tx_id,
        "account_id": body.get("account_id"),
        "category_id": body.get("category_id"),
        "type": body.get("type"),
        "amount_minor": body.get("amount_minor"),
        "occurred_at": body.get("occurred_at"),
        "note": body.get("note"),
        "tags": body.get("tags", []),
        "transfer_group_id": body.get("transfer_group_id"),
        "status": body.get("status", "confirmed"),
        "origin": auth.origin,
        "updated_at": now_str,
        "deleted_at": None,
    }
    canonical = validate_transaction_payload(candidate)

    def _create() -> tuple[int, dict[str, Any]]:
        with get_conn() as conn, conn.transaction():
            acquire_write_lock(conn)
            existing_row = conn.execute(
                "SELECT * FROM transactions WHERE id = %s", (tx_id,)
            ).fetchone()
            if existing_row is not None:
                existing = serialize_transaction_row(existing_row)
                compare_fields = (
                    "account_id",
                    "category_id",
                    "type",
                    "amount_minor",
                    "occurred_at",
                    "note",
                    "tags",
                    "transfer_group_id",
                    "status",
                    "origin",
                    "deleted_at",
                )
                if all(existing[k] == canonical[k] for k in compare_fields):
                    return 200, {"transaction": existing, "idempotent_replay": True}
                raise ApiError(
                    "idempotency_conflict",
                    f"Transaction idempotency key '{tx_id}' already exists with a different payload",
                    status_code=409,
                    details={"idempotency_key": tx_id},
                )

            _validate_transaction_db_invariants(conn, canonical)
            seq = next_server_seq(conn)
            conn.execute(
                """
                INSERT INTO transactions (
                    id, account_id, category_id, type, amount_minor, occurred_at,
                    note, tags, transfer_group_id, status, origin, updated_at, deleted_at, server_seq
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    canonical["id"],
                    canonical["account_id"],
                    canonical["category_id"],
                    canonical["type"],
                    canonical["amount_minor"],
                    canonical["occurred_at"],
                    canonical["note"],
                    canonical["tags"],
                    canonical["transfer_group_id"],
                    canonical["status"],
                    canonical["origin"],
                    canonical["updated_at"],
                    None,
                    seq,
                ),
            )
            write_audit_log(
                conn,
                entity_type="transaction",
                entity_id=canonical["id"],
                action="create",
                actor=auth.origin,
                before=None,
                after=canonical,
            )
            return 201, {"transaction": canonical, "idempotent_replay": False}

    status_code, payload = await run_in_threadpool(_create)
    response.status_code = status_code
    return payload


@router.patch("/transactions/{tx_id}")
async def update_transaction(
    tx_id: str,
    request: Request,
    auth: TokenRecord = Depends(require_agent_write),
) -> dict[str, Any]:
    validate_uuidv7(tx_id, "tx_id")
    try:
        body = await request.json()
    except Exception as exc:
        raise ApiError("invalid_json", f"Invalid JSON request body: {exc}") from exc

    if not isinstance(body, dict):
        raise ApiError("invalid_field", "Request body must be a JSON object")

    _check_origin_not_spoofed(body, auth.origin)

    def _update() -> dict[str, Any]:
        with get_conn() as conn, conn.transaction():
            acquire_write_lock(conn)
            row = conn.execute(
                "SELECT * FROM transactions WHERE id = %s AND deleted_at IS NULL",
                (tx_id,),
            ).fetchone()
            if row is None:
                raise ApiError("not_found", f"Transaction '{tx_id}' not found", status_code=404)

            before = serialize_transaction_row(row)
            if "origin" in body and body["origin"] != before["origin"]:
                raise ApiError(
                    "origin_immutable",
                    "Transaction.origin is immutable and cannot be modified",
                    status_code=403,
                    details={"transaction_id": tx_id},
                )

            merged = dict(before)
            for field in (
                "account_id",
                "category_id",
                "type",
                "amount_minor",
                "occurred_at",
                "note",
                "tags",
                "transfer_group_id",
                "status",
            ):
                if field in body:
                    merged[field] = body[field]
            merged["updated_at"] = format_utc_ms(ensure_monotonic_updated_at(row["updated_at"]))
            canonical = validate_transaction_payload(merged)
            _validate_transaction_db_invariants(conn, canonical)

            seq = next_server_seq(conn)
            conn.execute(
                """
                UPDATE transactions
                SET account_id = %s,
                    category_id = %s,
                    type = %s,
                    amount_minor = %s,
                    occurred_at = %s,
                    note = %s,
                    tags = %s,
                    transfer_group_id = %s,
                    status = %s,
                    updated_at = %s,
                    server_seq = %s
                WHERE id = %s
                """,
                (
                    canonical["account_id"],
                    canonical["category_id"],
                    canonical["type"],
                    canonical["amount_minor"],
                    canonical["occurred_at"],
                    canonical["note"],
                    canonical["tags"],
                    canonical["transfer_group_id"],
                    canonical["status"],
                    canonical["updated_at"],
                    seq,
                    tx_id,
                ),
            )
            write_audit_log(
                conn,
                entity_type="transaction",
                entity_id=tx_id,
                action="update",
                actor=auth.origin,
                before=before,
                after=canonical,
            )
            return {"transaction": canonical}

    return await run_in_threadpool(_update)


@router.delete("/transactions/{tx_id}")
def delete_transaction(
    tx_id: str,
    auth: TokenRecord = Depends(require_agent_write),
) -> dict[str, Any]:
    validate_uuidv7(tx_id, "tx_id")
    with get_conn() as conn, conn.transaction():
        acquire_write_lock(conn)
        row = conn.execute(
            "SELECT * FROM transactions WHERE id = %s AND deleted_at IS NULL",
            (tx_id,),
        ).fetchone()
        if row is None:
            raise ApiError("not_found", f"Transaction '{tx_id}' not found", status_code=404)

        before = serialize_transaction_row(row)
        ts_str = format_utc_ms(ensure_monotonic_updated_at(row["updated_at"]))
        after = {**before, "deleted_at": ts_str, "updated_at": ts_str}

        seq = next_server_seq(conn)
        conn.execute(
            """
            UPDATE transactions
            SET deleted_at = %s, updated_at = %s, server_seq = %s
            WHERE id = %s
            """,
            (ts_str, ts_str, seq, tx_id),
        )
        write_audit_log(
            conn,
            entity_type="transaction",
            entity_id=tx_id,
            action="delete",
            actor=auth.origin,
            before=before,
            after=after,
        )

    return {"transaction": after}


@router.post("/transfers", status_code=201)
async def create_transfer(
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

    _check_origin_not_spoofed(body, auth.origin)

    raw_idem = body.get("idempotency_key") or body.get("transfer_group_id")
    transfer_group_id = (
        validate_uuidv7(raw_idem, "idempotency_key")
        if raw_idem is not None
        else generate_uuidv7()
    )

    from_account_id = validate_uuidv7(body.get("from_account_id"), "from_account_id")
    to_account_id = validate_uuidv7(body.get("to_account_id"), "to_account_id")
    if from_account_id == to_account_id:
        raise ApiError(
            "invalid_transfer",
            "Source and destination accounts must be distinct",
            status_code=400,
        )

    raw_from_amt = (
        body["from_amount_minor"]
        if "from_amount_minor" in body
        else body.get("amount_minor")
    )
    from_amount_minor = validate_amount_minor(raw_from_amt, "from_amount_minor")
    raw_to_amt = body.get("to_amount_minor")
    to_amount_minor = (
        from_amount_minor
        if raw_to_amt is None
        else validate_amount_minor(raw_to_amt, "to_amount_minor")
    )

    occurred_at = format_utc_ms(validate_timestamp(body.get("occurred_at"), "occurred_at"))
    note = validate_optional_str(body.get("note"), "note", 2000)
    tags = validate_tags(body.get("tags", []))
    status = body.get("status", "confirmed")
    if not isinstance(status, str) or status not in TX_STATUSES:
        raise ApiError("invalid_field", "Field 'status' must be 'confirmed' or 'draft'")

    def _create_transfer() -> tuple[int, dict[str, Any]]:
        with get_conn() as conn, conn.transaction():
            acquire_write_lock(conn)
            existing_legs = conn.execute(
                "SELECT * FROM transactions WHERE transfer_group_id = %s ORDER BY type ASC",
                (transfer_group_id,),
            ).fetchall()
            if existing_legs:
                outs = [
                    serialize_transaction_row(r)
                    for r in existing_legs
                    if r["type"] == "transfer_out"
                ]
                ins = [
                    serialize_transaction_row(r)
                    for r in existing_legs
                    if r["type"] == "transfer_in"
                ]
                if len(outs) == 1 and len(ins) == 1:
                    ex_out, ex_in = outs[0], ins[0]
                    matches = (
                        ex_out["account_id"] == from_account_id
                        and ex_in["account_id"] == to_account_id
                        and ex_out["amount_minor"] == from_amount_minor
                        and ex_in["amount_minor"] == to_amount_minor
                        and ex_out["occurred_at"] == occurred_at
                        and ex_in["occurred_at"] == occurred_at
                        and ex_out["note"] == note
                        and ex_in["note"] == note
                        and ex_out["tags"] == tags
                        and ex_in["tags"] == tags
                        and ex_out["status"] == status
                        and ex_in["status"] == status
                        and ex_out["origin"] == auth.origin
                        and ex_in["origin"] == auth.origin
                        and ex_out["deleted_at"] is None
                        and ex_in["deleted_at"] is None
                    )
                    if matches:
                        return 200, {
                            "transfer_group_id": transfer_group_id,
                            "transfer_out": ex_out,
                            "transfer_in": ex_in,
                            "idempotent_replay": True,
                        }
                raise ApiError(
                    "idempotency_conflict",
                    f"Transfer idempotency key '{transfer_group_id}' already exists with a different payload",
                    status_code=409,
                    details={"idempotency_key": transfer_group_id},
                )

            acc_rows = conn.execute(
                "SELECT id, currency FROM accounts WHERE id IN (%s, %s) AND deleted_at IS NULL",
                (from_account_id, to_account_id),
            ).fetchall()
            found_ids = {str(r["id"]) for r in acc_rows}
            if from_account_id not in found_ids or to_account_id not in found_ids:
                raise ApiError(
                    "foreign_key_missing",
                    "Source or destination account does not exist",
                    status_code=400,
                )

            now_str = format_utc_ms(now_utc_ms())
            out_tx = validate_transaction_payload(
                {
                    "id": generate_uuidv7(),
                    "account_id": from_account_id,
                    "category_id": None,
                    "type": "transfer_out",
                    "amount_minor": from_amount_minor,
                    "occurred_at": occurred_at,
                    "note": note,
                    "tags": tags,
                    "transfer_group_id": transfer_group_id,
                    "status": status,
                    "origin": auth.origin,
                    "updated_at": now_str,
                    "deleted_at": None,
                }
            )
            in_tx = validate_transaction_payload(
                {
                    "id": generate_uuidv7(),
                    "account_id": to_account_id,
                    "category_id": None,
                    "type": "transfer_in",
                    "amount_minor": to_amount_minor,
                    "occurred_at": occurred_at,
                    "note": note,
                    "tags": tags,
                    "transfer_group_id": transfer_group_id,
                    "status": status,
                    "origin": auth.origin,
                    "updated_at": now_str,
                    "deleted_at": None,
                }
            )

            for leg in (out_tx, in_tx):
                seq = next_server_seq(conn)
                conn.execute(
                    """
                    INSERT INTO transactions (
                        id, account_id, category_id, type, amount_minor, occurred_at,
                        note, tags, transfer_group_id, status, origin, updated_at, deleted_at, server_seq
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        leg["id"],
                        leg["account_id"],
                        None,
                        leg["type"],
                        leg["amount_minor"],
                        leg["occurred_at"],
                        leg["note"],
                        leg["tags"],
                        transfer_group_id,
                        leg["status"],
                        leg["origin"],
                        leg["updated_at"],
                        None,
                        seq,
                    ),
                )
                write_audit_log(
                    conn,
                    entity_type="transaction",
                    entity_id=leg["id"],
                    action="create",
                    actor=auth.origin,
                    before=None,
                    after=leg,
                    metadata={"transfer_group_id": transfer_group_id},
                )

            return 201, {
                "transfer_group_id": transfer_group_id,
                "transfer_out": out_tx,
                "transfer_in": in_tx,
                "idempotent_replay": False,
            }

    status_code, payload = await run_in_threadpool(_create_transfer)
    response.status_code = status_code
    return payload
