"""State-based Push/Pull sync engine with topological apply, LWW, and audit preservation."""

from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg import Error as PgError

from runecash_api.audit import write_audit_log
from runecash_api.db import next_server_seq, translate_pg_error
from runecash_api.domain import (
    check_category_kind_compatible,
    serialize_account_row,
    serialize_category_row,
    serialize_transaction_row,
    validate_account_payload,
    validate_category_payload,
    validate_transaction_payload,
)
from runecash_api.errors import ApiError

MAX_SYNC_BATCH_ITEMS = 500


def _topo_tier(item: Any) -> int:
    if not isinstance(item, dict):
        return 4
    etype = item.get("entity_type")
    entity = item.get("entity")
    if etype == "account":
        return 0
    if etype == "category":
        if isinstance(entity, dict) and entity.get("parent_id") is not None:
            return 2
        return 1
    if etype == "transaction":
        return 3
    return 4


def _fetch_existing(
    conn: Connection[Any], entity_type: str, entity_id: str
) -> tuple[dict[str, Any], int] | None:
    if entity_type == "account":
        row = conn.execute("SELECT * FROM accounts WHERE id = %s", (entity_id,)).fetchone()
        if row is None:
            return None
        return serialize_account_row(row), int(row["server_seq"])
    if entity_type == "category":
        row = conn.execute("SELECT * FROM categories WHERE id = %s", (entity_id,)).fetchone()
        if row is None:
            return None
        return serialize_category_row(row), int(row["server_seq"])
    if entity_type == "transaction":
        row = conn.execute("SELECT * FROM transactions WHERE id = %s", (entity_id,)).fetchone()
        if row is None:
            return None
        return serialize_transaction_row(row), int(row["server_seq"])
    return None


def _validate_category_db_invariants(
    conn: Connection[Any],
    entity: dict[str, Any],
    existing: dict[str, Any] | None,
) -> None:
    parent_id = entity["parent_id"]
    if parent_id is not None:
        parent = conn.execute(
            "SELECT id, parent_id, kind FROM categories WHERE id = %s", (parent_id,)
        ).fetchone()
        if parent is None:
            raise ApiError(
                "foreign_key_missing",
                f"Parent category '{parent_id}' does not exist",
            )
        if parent["parent_id"] is not None:
            raise ApiError(
                "category_depth_exceeded",
                "Category cannot reference a Level-2 category (max depth is 2)",
            )
        if existing is not None and existing["parent_id"] is None:
            active_child = conn.execute(
                "SELECT 1 FROM categories WHERE parent_id = %s AND deleted_at IS NULL LIMIT 1",
                (entity["id"],),
            ).fetchone()
            if active_child is not None:
                raise ApiError(
                    "category_has_active_children",
                    "Root category with active children cannot be moved to Level 2",
                )
        check_category_kind_compatible(str(parent["kind"]), entity["kind"])
    elif existing is not None and entity["kind"] != "both" and entity["kind"] != existing["kind"]:
        bad_child = conn.execute(
            "SELECT kind FROM categories WHERE parent_id = %s AND deleted_at IS NULL AND kind <> %s LIMIT 1",
            (entity["id"], entity["kind"]),
        ).fetchone()
        if bad_child is not None:
            raise ApiError(
                "category_kind_mismatch",
                "Parent category kind conflicts with existing active child category",
            )


def _validate_transaction_db_invariants(conn: Connection[Any], entity: dict[str, Any]) -> None:
    acc = conn.execute(
        "SELECT 1 FROM accounts WHERE id = %s", (entity["account_id"],)
    ).fetchone()
    if acc is None:
        raise ApiError(
            "foreign_key_missing",
            f"Referenced account '{entity['account_id']}' does not exist",
        )
    if entity["category_id"] is not None:
        cat = conn.execute(
            "SELECT 1 FROM categories WHERE id = %s", (entity["category_id"],)
        ).fetchone()
        if cat is None:
            raise ApiError(
                "foreign_key_missing",
                f"Referenced category '{entity['category_id']}' does not exist",
            )


def _insert_entity(conn: Connection[Any], entity_type: str, entity: dict[str, Any]) -> int:
    seq = next_server_seq(conn)
    if entity_type == "account":
        conn.execute(
            """
            INSERT INTO accounts (
                id, name, currency, opening_balance_minor, opening_balance_at,
                archived_at, updated_at, deleted_at, server_seq
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                entity["id"],
                entity["name"],
                entity["currency"],
                entity["opening_balance_minor"],
                entity["opening_balance_at"],
                entity["archived_at"],
                entity["updated_at"],
                entity["deleted_at"],
                seq,
            ),
        )
    elif entity_type == "category":
        conn.execute(
            """
            INSERT INTO categories (
                id, parent_id, name, kind, color, icon, updated_at, deleted_at, server_seq
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                entity["id"],
                entity["parent_id"],
                entity["name"],
                entity["kind"],
                entity["color"],
                entity["icon"],
                entity["updated_at"],
                entity["deleted_at"],
                seq,
            ),
        )
    elif entity_type == "transaction":
        conn.execute(
            """
            INSERT INTO transactions (
                id, account_id, category_id, type, amount_minor, occurred_at,
                note, tags, transfer_group_id, status, origin, updated_at, deleted_at, server_seq
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                entity["id"],
                entity["account_id"],
                entity["category_id"],
                entity["type"],
                entity["amount_minor"],
                entity["occurred_at"],
                entity["note"],
                entity["tags"],
                entity["transfer_group_id"],
                entity["status"],
                entity["origin"],
                entity["updated_at"],
                entity["deleted_at"],
                seq,
            ),
        )
    return seq


def _update_entity(conn: Connection[Any], entity_type: str, entity: dict[str, Any]) -> int:
    seq = next_server_seq(conn)
    if entity_type == "account":
        conn.execute(
            """
            UPDATE accounts
            SET name = %s,
                currency = %s,
                opening_balance_minor = %s,
                opening_balance_at = %s,
                archived_at = %s,
                updated_at = %s,
                deleted_at = %s,
                server_seq = %s
            WHERE id = %s
            """,
            (
                entity["name"],
                entity["currency"],
                entity["opening_balance_minor"],
                entity["opening_balance_at"],
                entity["archived_at"],
                entity["updated_at"],
                entity["deleted_at"],
                seq,
                entity["id"],
            ),
        )
    elif entity_type == "category":
        conn.execute(
            """
            UPDATE categories
            SET parent_id = %s,
                name = %s,
                kind = %s,
                color = %s,
                icon = %s,
                updated_at = %s,
                deleted_at = %s,
                server_seq = %s
            WHERE id = %s
            """,
            (
                entity["parent_id"],
                entity["name"],
                entity["kind"],
                entity["color"],
                entity["icon"],
                entity["updated_at"],
                entity["deleted_at"],
                seq,
                entity["id"],
            ),
        )
    elif entity_type == "transaction":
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
                deleted_at = %s,
                server_seq = %s
            WHERE id = %s
            """,
            (
                entity["account_id"],
                entity["category_id"],
                entity["type"],
                entity["amount_minor"],
                entity["occurred_at"],
                entity["note"],
                entity["tags"],
                entity["transfer_group_id"],
                entity["status"],
                entity["updated_at"],
                entity["deleted_at"],
                seq,
                entity["id"],
            ),
        )
    return seq


def apply_single_entity(
    conn: Connection[Any],
    *,
    entity_type: str,
    raw_entity: Any,
    actor: str,
    metadata_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate and apply one entity using LWW semantics inside caller's transaction/savepoint."""
    raw_id = raw_entity.get("id") if isinstance(raw_entity, dict) else None
    entity_id_for_report = str(raw_id) if raw_id is not None else ""

    if entity_type == "account":
        canonical = validate_account_payload(raw_entity)
    elif entity_type == "category":
        canonical = validate_category_payload(raw_entity)
    elif entity_type == "transaction":
        canonical = validate_transaction_payload(raw_entity)
    else:
        raise ApiError(
            "invalid_field",
            f"Unsupported entity_type '{entity_type}'",
            details={"entity_type": entity_type},
        )

    entity_id = canonical["id"]
    found = _fetch_existing(conn, entity_type, entity_id)
    meta_base = dict(metadata_extra) if metadata_extra else {}

    if found is None:
        if entity_type == "category":
            _validate_category_db_invariants(conn, canonical, None)
        elif entity_type == "transaction":
            _validate_transaction_db_invariants(conn, canonical)

        seq = _insert_entity(conn, entity_type, canonical)
        action = "delete" if canonical["deleted_at"] is not None else "create"
        write_audit_log(
            conn,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            actor=actor,
            before=None,
            after=canonical,
            metadata=meta_base or None,
        )
        return {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "status": "applied",
            "server_seq": seq,
            "reason_code": None,
            "message": None,
        }

    existing, existing_seq = found
    if canonical == existing:
        return {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "status": "noop",
            "server_seq": existing_seq,
            "reason_code": None,
            "message": None,
        }

    if entity_type == "transaction" and canonical["origin"] != existing["origin"]:
        raise ApiError(
            "origin_immutable",
            "Transaction.origin is immutable and cannot be modified",
            status_code=400,
            details={"entity_id": entity_id},
        )

    incoming_ts = canonical["updated_at"]
    stored_ts = existing["updated_at"]

    if incoming_ts > stored_ts:
        if entity_type == "category":
            _validate_category_db_invariants(conn, canonical, existing)
        elif entity_type == "transaction":
            _validate_transaction_db_invariants(conn, canonical)

        seq = _update_entity(conn, entity_type, canonical)
        meta = {**meta_base, "winner": "client"}
        write_audit_log(
            conn,
            entity_type=entity_type,
            entity_id=entity_id,
            action="conflict_superseded",
            actor=actor,
            before=existing,
            after=canonical,
            metadata=meta,
        )
        return {
            "entity_type": entity_type,
            "entity_id": entity_id,
            "status": "applied",
            "server_seq": seq,
            "reason_code": None,
            "message": None,
        }

    if incoming_ts < stored_ts:
        meta = {**meta_base, "winner": "server", "reason": "server_newer"}
        write_audit_log(
            conn,
            entity_type=entity_type,
            entity_id=entity_id,
            action="conflict_superseded",
            actor=actor,
            before=canonical,
            after=existing,
            metadata=meta,
        )
        return {
            "entity_type": entity_type,
            "entity_id": entity_id or entity_id_for_report,
            "status": "superseded",
            "server_seq": existing_seq,
            "reason_code": "server_newer",
            "message": "Server holds a newer version",
        }

    # Equal timestamps with differing fields -> deterministic server-wins tie-breaker
    meta = {
        **meta_base,
        "winner": "server",
        "tie_breaker": "server_wins_on_equal_updated_at",
    }
    write_audit_log(
        conn,
        entity_type=entity_type,
        entity_id=entity_id,
        action="conflict_superseded",
        actor=actor,
        before=canonical,
        after=existing,
        metadata=meta,
    )
    return {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "status": "superseded",
        "server_seq": existing_seq,
        "reason_code": "equal_timestamp_server_wins",
        "message": "Equal updated_at tie-breaker: server version retained",
    }


def apply_push_batch(
    conn: Connection[Any],
    *,
    items: list[Any],
    device_id: str,
) -> list[dict[str, Any]]:
    """Apply a push batch in strict topological order using per-item SAVEPOINTs."""
    actor = f"mobile:{device_id}"
    indexed = list(enumerate(items))
    indexed.sort(key=lambda pair: _topo_tier(pair[1]))

    results: list[dict[str, Any] | None] = [None] * len(items)

    for orig_idx, item in indexed:
        if not isinstance(item, dict):
            results[orig_idx] = {
                "entity_type": "unknown",
                "entity_id": "",
                "status": "rejected",
                "server_seq": None,
                "reason_code": "invalid_field",
                "message": "Push item must be a JSON object",
            }
            continue

        entity_type = str(item.get("entity_type", ""))
        raw_entity = item.get("entity")
        fallback_id = (
            str(raw_entity.get("id", "")) if isinstance(raw_entity, dict) else ""
        )

        try:
            with conn.transaction():
                res = apply_single_entity(
                    conn,
                    entity_type=entity_type,
                    raw_entity=raw_entity,
                    actor=actor,
                    metadata_extra={"device_id": device_id},
                )
            results[orig_idx] = res
        except ApiError as err:
            results[orig_idx] = {
                "entity_type": entity_type,
                "entity_id": fallback_id,
                "status": "rejected",
                "server_seq": None,
                "reason_code": err.code,
                "message": err.message,
            }
        except PgError as exc:
            translated = translate_pg_error(exc)
            results[orig_idx] = {
                "entity_type": entity_type,
                "entity_id": fallback_id,
                "status": "rejected",
                "server_seq": None,
                "reason_code": translated.code if translated else "invalid_field",
                "message": translated.message if translated else str(exc),
            }

    return [r for r in results if r is not None]


def pull_changes(
    conn: Connection[Any],
    *,
    since_seq: int,
    limit: int,
) -> dict[str, Any]:
    """Fetch changes with server_seq > since_seq ordered by server_seq ASC."""
    rows = conn.execute(
        """
        SELECT server_seq, entity_type, entity_id
        FROM (
            SELECT server_seq, 'account'::TEXT AS entity_type, id AS entity_id
            FROM accounts
            WHERE server_seq > %s
            UNION ALL
            SELECT server_seq, 'category'::TEXT AS entity_type, id AS entity_id
            FROM categories
            WHERE server_seq > %s
            UNION ALL
            SELECT server_seq, 'transaction'::TEXT AS entity_type, id AS entity_id
            FROM transactions
            WHERE server_seq > %s
        ) combined
        ORDER BY server_seq ASC
        LIMIT %s
        """,
        (since_seq, since_seq, since_seq, limit + 1),
    ).fetchall()

    has_more = len(rows) > limit
    page = rows[:limit]

    changes: list[dict[str, Any]] = []
    for item in page:
        etype = str(item["entity_type"])
        eid = str(item["entity_id"])
        fetched = _fetch_existing(conn, etype, eid)
        if fetched is None:
            continue
        entity_dict, seq = fetched
        changes.append(
            {
                "server_seq": seq,
                "entity_type": etype,
                "entity": entity_dict,
            }
        )

    next_seq = changes[-1]["server_seq"] if changes else since_seq
    return {
        "since_seq": since_seq,
        "next_seq": next_seq,
        "has_more": has_more,
        "changes": changes,
    }
