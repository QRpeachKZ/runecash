"""Canonical Snapshot v1 deterministic export and atomic strict import."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from psycopg import Connection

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
    """Export a deterministic canonical runecash_snapshot.json v1 payload."""
    where_clause = "" if include_deleted else "WHERE deleted_at IS NULL"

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

    return {
        "schema_version": 1,
        "exported_at": format_utc_ms(now_utc_ms()),
        "source": source,
        "accounts": [serialize_account_row(r) for r in acc_rows],
        "categories": [serialize_category_row(r) for r in cat_rows],
        "transactions": [serialize_transaction_row(r) for r in tx_rows],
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
            "deleted_at": format_utc_ms(r["deleted_at"]),
        }
        for r in conn.execute("SELECT id, parent_id, kind, deleted_at FROM categories").fetchall()
    }

    combined_acc_ids = existing_acc_ids | seen_acc_ids
    combined_cats = {**existing_cats, **cat_by_id}

    # Check 2-level category invariants across combined snapshot + existing store
    for idx, cat in enumerate(categories):
        pid = cat["parent_id"]
        if pid is not None:
            parent = combined_cats.get(pid)
            if parent is None:
                raise ApiError(
                    "foreign_key_missing",
                    f"categories[{idx}] ({cat['id']}) references missing parent_id '{pid}'",
                    details={"array": "categories", "index": idx, "entity_id": cat["id"]},
                )
            if parent["parent_id"] is not None:
                raise ApiError(
                    "category_depth_exceeded",
                    f"categories[{idx}] ({cat['id']}) exceeds max category depth 2",
                    details={"array": "categories", "index": idx, "entity_id": cat["id"]},
                )
            # Check if an existing root with active children is being reparented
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
            check_category_kind_compatible(parent["kind"], cat["kind"])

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
    """Validate and apply a snapshot atomically inside a single transaction."""
    with conn.transaction():
        accounts, categories, transactions = _validate_snapshot_strict(conn, payload)

        root_cats = [c for c in categories if c["parent_id"] is None]
        child_cats = [c for c in categories if c["parent_id"] is not None]

        ordered: list[tuple[str, dict[str, Any]]] = (
            [("account", a) for a in accounts]
            + [("category", c) for c in root_cats]
            + [("category", c) for c in child_cats]
            + [("transaction", t) for t in transactions]
        )

        counts = {"applied": 0, "noop": 0, "superseded": 0}
        for etype, entity in ordered:
            res = apply_single_entity(
                conn,
                entity_type=etype,
                raw_entity=entity,
                actor="cli_import",
                metadata_extra={"source": payload.get("source") or "snapshot_cli"},
            )
            status = res["status"]
            counts[status] = counts.get(status, 0) + 1

        return counts
