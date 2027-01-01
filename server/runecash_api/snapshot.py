"""Canonical Snapshot v1 deterministic export and atomic strict import."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from psycopg import Connection
from psycopg import Error as PgError

from runecash_api.db import acquire_write_lock, translate_pg_error
from runecash_api.domain import (
    check_category_kind_compatible,
    format_utc_ms,
    now_utc_ms,
    serialize_account_row,
    serialize_category_row,
    serialize_transaction_row,
    validate_account_payload,
    validate_category_payload,
    validate_timestamp,
    validate_transaction_payload,
)
from runecash_api.errors import ApiError
from runecash_api.sync_engine import apply_single_entity


def export_snapshot(
    conn: Connection[Any],
    *,
    include_deleted: bool = True,
    source: str = "runecash_api_cli",
) -> dict[str, Any]:
    """Export a snapshot-consistent deterministic canonical runecash_snapshot.json v1 payload."""
    where_clause = "" if include_deleted else "WHERE deleted_at IS NULL"

    # Read all three tables from a single REPEATABLE READ snapshot so concurrent
    # pushes/writes can never produce dangling foreign keys.
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")

        acc_rows = conn.execute(
            f"SELECT * FROM accounts {where_clause} ORDER BY id ASC"
        ).fetchall()
        cat_rows = conn.execute(
            f"""
            SELECT * FROM categories {where_clause}
            ORDER BY (parent_id IS NOT NULL) ASC, parent_id ASC NULLS FIRST, id ASC
            """
        ).fetchall()
        tx_rows = conn.execute(
            f"SELECT * FROM transactions {where_clause} ORDER BY occurred_at ASC, id ASC"
        ).fetchall()

    accounts = [serialize_account_row(r) for r in acc_rows]
    categories = [serialize_category_row(r) for r in cat_rows]
    transactions = [serialize_transaction_row(r) for r in tx_rows]

    # When --exclude-deleted is used, refuse to emit an un-importable snapshot if active
    # rows still reference soft-deleted accounts or categories.
    if not include_deleted:
        acc_ids = {a["id"] for a in accounts}
        cat_ids = {c["id"] for c in categories}
        dangling_cats = [
            c["id"] for c in categories if c["parent_id"] is not None and c["parent_id"] not in cat_ids
        ]
        dangling_tx_acc = [t["id"] for t in transactions if t["account_id"] not in acc_ids]
        dangling_tx_cat = [
            t["id"]
            for t in transactions
            if t["category_id"] is not None and t["category_id"] not in cat_ids
        ]
        if dangling_cats or dangling_tx_acc or dangling_tx_cat:
            raise ApiError(
                "deleted_dependency_referenced",
                "Cannot export with --exclude-deleted because active entities reference "
                "soft-deleted accounts or categories; run a full export without --exclude-deleted "
                "to produce a restorable backup.",
                status_code=400,
                details={
                    "dangling_child_categories": len(dangling_cats),
                    "dangling_transaction_accounts": len(dangling_tx_acc),
                    "dangling_transaction_categories": len(dangling_tx_cat),
                },
            )

    return {
        "schema_version": 1,
        "exported_at": format_utc_ms(now_utc_ms()),
        "source": source,
        "accounts": accounts,
        "categories": categories,
        "transactions": transactions,
    }


def _validate_snapshot_strict(
    conn: Connection[Any],
    payload: Any,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    if not isinstance(payload, dict):
        raise ApiError("invalid_field", "Snapshot root must be a JSON object")

    schema_version = payload.get("schema_version")
    if type(schema_version) is not int or schema_version != 1:
        raise ApiError(
            "unsupported_schema_version",
            f"Unsupported snapshot schema_version: {schema_version!r} (expected 1)",
            details={"schema_version": schema_version},
        )

    validate_timestamp(payload.get("exported_at"), "exported_at")

    for arr_name in ("accounts", "categories", "transactions"):
        if not isinstance(payload.get(arr_name), list):
            raise ApiError(
                "invalid_field",
                f"Snapshot field '{arr_name}' must be an array",
                details={"field": arr_name},
            )

    accounts: list[dict[str, Any]] = []
    seen_acc_ids: set[str] = set()
    for idx, raw in enumerate(payload["accounts"]):
        try:
            acc = validate_account_payload(raw)
        except ApiError as err:
            raise ApiError(
                err.code,
                f"accounts[{idx}]: {err.message}",
                details={"array": "accounts", "index": idx, **err.details},
            ) from err
        if acc["id"] in seen_acc_ids:
            raise ApiError(
                "duplicate_entity_id",
                f"Duplicate account id '{acc['id']}' at accounts[{idx}]",
                details={"array": "accounts", "index": idx, "entity_id": acc["id"]},
            )
        seen_acc_ids.add(acc["id"])
        accounts.append(acc)

    categories: list[dict[str, Any]] = []
    seen_cat_ids: set[str] = set()
    cat_by_id: dict[str, dict[str, Any]] = {}
    for idx, raw in enumerate(payload["categories"]):
        try:
            cat = validate_category_payload(raw)
        except ApiError as err:
            raise ApiError(
                err.code,
                f"categories[{idx}]: {err.message}",
                details={"array": "categories", "index": idx, **err.details},
            ) from err
        if cat["id"] in seen_cat_ids:
            raise ApiError(
                "duplicate_entity_id",
                f"Duplicate category id '{cat['id']}' at categories[{idx}]",
                details={"array": "categories", "index": idx, "entity_id": cat["id"]},
            )
        seen_cat_ids.add(cat["id"])
        cat_by_id[cat["id"]] = cat
        categories.append(cat)

    transactions: list[dict[str, Any]] = []
    seen_tx_ids: set[str] = set()
    for idx, raw in enumerate(payload["transactions"]):
        try:
            tx = validate_transaction_payload(raw)
        except ApiError as err:
            raise ApiError(
                err.code,
                f"transactions[{idx}]: {err.message}",
                details={"array": "transactions", "index": idx, **err.details},
            ) from err
        if tx["id"] in seen_tx_ids:
            raise ApiError(
                "duplicate_entity_id",
                f"Duplicate transaction id '{tx['id']}' at transactions[{idx}]",
                details={"array": "transactions", "index": idx, "entity_id": tx["id"]},
            )
        seen_tx_ids.add(tx["id"])
        transactions.append(tx)

    # Load existing store IDs and category metadata for referential + 2-level validation
    existing_acc_ids = {
        str(r["id"]) for r in conn.execute("SELECT id FROM accounts").fetchall()
    }
    existing_cats: dict[str, dict[str, Any]] = {
        str(r["id"]): {
            "id": str(r["id"]),
            "parent_id": str(r["parent_id"]) if r["parent_id"] is not None else None,
            "kind": str(r["kind"]),
            "updated_at": format_utc_ms(r["updated_at"]),
            "deleted_at": format_utc_ms(r["deleted_at"]),
        }
        for r in conn.execute(
            "SELECT id, parent_id, kind, updated_at, deleted_at FROM categories"
        ).fetchall()
    }

    combined_acc_ids = existing_acc_ids | seen_acc_ids
    # Compute effective post-LWW category map so validation checks the true final tree
    combined_cats: dict[str, dict[str, Any]] = dict(existing_cats)
    for cid, incoming_cat in cat_by_id.items():
        prev = existing_cats.get(cid)
        if prev is None or incoming_cat["updated_at"] > prev["updated_at"]:
            combined_cats[cid] = incoming_cat

    # Check 2-level category invariants across effective final category tree
    for idx, cat in enumerate(categories):
        effective = combined_cats[cat["id"]]
        pid = effective["parent_id"]
        if pid is not None:
            parent = combined_cats.get(pid)
            if parent is None:
                raise ApiError(
                    "foreign_key_missing",
                    f"categories[{idx}] ({cat['id']}) references missing parent_id '{pid}'",
                    details={"array": "categories", "index": idx, "entity_id": cat["id"]},
                )
            # Reject cycles of any length (including among soft-deleted tombstones)
            cur_pid = parent["parent_id"]
            visited = {cat["id"], pid}
            while cur_pid is not None:
                if cur_pid in visited:
                    raise ApiError(
                        "category_self_parent",
                        f"categories[{idx}] ({cat['id']}) forms a cycle in category hierarchy",
                        details={"array": "categories", "index": idx, "entity_id": cat["id"]},
                    )
                visited.add(cur_pid)
                anc = combined_cats.get(cur_pid)
                cur_pid = anc["parent_id"] if anc is not None else None
            if effective["deleted_at"] is None and parent["parent_id"] is not None:
                raise ApiError(
                    "category_depth_exceeded",
                    f"categories[{idx}] ({cat['id']}) exceeds max category depth 2",
                    details={"array": "categories", "index": idx, "entity_id": cat["id"]},
                )
            prev = existing_cats.get(cat["id"])
            if prev is not None and prev["parent_id"] is None:
                has_active_child = any(
                    c["parent_id"] == cat["id"] and c["deleted_at"] is None
                    for c in combined_cats.values()
                )
                if has_active_child:
                    raise ApiError(
                        "category_has_active_children",
                        f"categories[{idx}] ({cat['id']}) has active children and cannot become Level 2",
                        details={"array": "categories", "index": idx, "entity_id": cat["id"]},
                    )
            if effective["deleted_at"] is None:
                check_category_kind_compatible(parent["kind"], effective["kind"])

    # Check transaction foreign keys and transfer pair integrity
    is_migration_snapshot = payload.get("source") == "mk_to_runecash"
    transfer_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, tx in enumerate(transactions):
        if tx["account_id"] not in combined_acc_ids:
            raise ApiError(
                "foreign_key_missing",
                f"transactions[{idx}] ({tx['id']}) references missing account_id '{tx['account_id']}'",
                details={"array": "transactions", "index": idx, "entity_id": tx["id"]},
            )
        if tx["category_id"] is not None and tx["category_id"] not in combined_cats:
            raise ApiError(
                "foreign_key_missing",
                f"transactions[{idx}] ({tx['id']}) references missing category_id '{tx['category_id']}'",
                details={"array": "transactions", "index": idx, "entity_id": tx["id"]},
            )
        if tx["transfer_group_id"] is not None:
            transfer_groups[tx["transfer_group_id"]].append(tx)

    for group_id, legs in transfer_groups.items():
        outs = [t for t in legs if t["type"] == "transfer_out"]
        ins = [t for t in legs if t["type"] == "transfer_in"]
        if len(outs) > 1 or len(ins) > 1:
            raise ApiError(
                "invalid_transfer",
                f"Transfer group '{group_id}' has more than one transfer_out or transfer_in leg",
                details={"transfer_group_id": group_id},
            )
        if len(outs) == 1 and len(ins) == 1 and outs[0]["account_id"] == ins[0]["account_id"]:
            raise ApiError(
                "invalid_transfer",
                f"Transfer group '{group_id}' must link distinct source and destination accounts",
                details={"transfer_group_id": group_id},
            )
        has_migration_leg = any(t["origin"] == "migration" for t in legs)
        if (is_migration_snapshot or has_migration_leg) and (len(outs) != 1 or len(ins) != 1):
            raise ApiError(
                "invalid_transfer",
                f"Migration transfer group '{group_id}' must contain both transfer_out and transfer_in legs",
                details={"transfer_group_id": group_id},
            )

    return accounts, categories, transactions


def import_snapshot(conn: Connection[Any], payload: Any) -> dict[str, int]:
    """Validate and apply a snapshot atomically inside a single serialized transaction."""
    with conn.transaction():
        # Serialize with concurrent API/Sync writers so server_seq commits monotonically
        # and LWW reads never race against concurrent updates.
        acquire_write_lock(conn)

        accounts, categories, transactions = _validate_snapshot_strict(conn, payload)

        # Topologically order categories so parents always precede children, including
        # soft-deleted tombstones referencing a former root that later moved to Level 2.
        cat_by_id = {c["id"]: c for c in categories}
        ordered_cats: list[dict[str, Any]] = []
        placed_cats: set[str] = set()
        remaining_cats = list(categories)
        while remaining_cats:
            next_rem: list[dict[str, Any]] = []
            progressed = False
            for cat in remaining_cats:
                pid = cat["parent_id"]
                if pid is None or pid not in cat_by_id or pid in placed_cats:
                    ordered_cats.append(cat)
                    placed_cats.add(cat["id"])
                    progressed = True
                else:
                    next_rem.append(cat)
            if not progressed:
                ordered_cats.extend(next_rem)
                break
            remaining_cats = next_rem

        counts = {"applied": 0, "noop": 0, "superseded": 0}
        meta = {"source": payload.get("source") or "snapshot_cli"}

        for acc in accounts:
            res = apply_single_entity(
                conn,
                entity_type="account",
                raw_entity=acc,
                actor="cli_import",
                metadata_extra=meta,
            )
            counts[res["status"]] = counts.get(res["status"], 0) + 1

        # Defer the category invariant constraint trigger across the category batch so valid
        # multi-category transitions (e.g., narrowing a parent's kind while moving its child
        # to another parent in the same snapshot) validate against the final tree state.
        conn.execute("SET CONSTRAINTS trg_categories_invariants DEFERRED")
        for cat in ordered_cats:
            res = apply_single_entity(
                conn,
                entity_type="category",
                raw_entity=cat,
                actor="cli_import",
                metadata_extra=meta,
                defer_category_db_check=True,
            )
            counts[res["status"]] = counts.get(res["status"], 0) + 1
        try:
            conn.execute("SET CONSTRAINTS trg_categories_invariants IMMEDIATE")
        except PgError as exc:
            translated = translate_pg_error(exc)
            if translated is not None:
                raise translated from exc
            raise

        conn.execute("SET CONSTRAINTS trg_transactions_transfer_invariants DEFERRED")
        for tx in transactions:
            res = apply_single_entity(
                conn,
                entity_type="transaction",
                raw_entity=tx,
                actor="cli_import",
                metadata_extra=meta,
                defer_transfer_db_check=True,
            )
            counts[res["status"]] = counts.get(res["status"], 0) + 1
        try:
            conn.execute("SET CONSTRAINTS trg_transactions_transfer_invariants IMMEDIATE")
        except PgError as exc:
            translated = translate_pg_error(exc)
            if translated is not None:
                raise translated from exc
            raise

        return counts
