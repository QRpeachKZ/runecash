"""State-based Push/Pull sync engine with topological apply, LWW, and audit preservation."""

from __future__ import annotations

from typing import Any

from psycopg import Connection
from psycopg import Error as PgError

from runecash_api.audit import write_audit_log
from runecash_api.db import acquire_write_lock, next_server_seq, translate_pg_error
from runecash_api.domain import (
    UUIDV7_RE,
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
    conn: Connection[Any],
    entity_type: str,
    entity_id: str,
    *,
    for_update: bool = False,
) -> tuple[dict[str, Any], int] | None:
    lock_clause = " FOR UPDATE" if for_update else ""
    if entity_type == "account":
        row = conn.execute(
            f"SELECT * FROM accounts WHERE id = %s{lock_clause}", (entity_id,)
        ).fetchone()
        if row is None:
            return None
        return serialize_account_row(row), int(row["server_seq"])
    if entity_type == "category":
        row = conn.execute(
            f"SELECT * FROM categories WHERE id = %s{lock_clause}", (entity_id,)
        ).fetchone()
        if row is None:
            return None
        return serialize_category_row(row), int(row["server_seq"])
    if entity_type == "transaction":
        row = conn.execute(
            f"SELECT * FROM transactions WHERE id = %s{lock_clause}", (entity_id,)
        ).fetchone()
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
        # Prevent cycles of any length (including among tombstones)
        cur_parent = str(parent["parent_id"]) if parent["parent_id"] is not None else None
        visited: set[str] = {entity["id"], parent_id}
        while cur_parent is not None:
            if cur_parent in visited:
                raise ApiError(
                    "category_self_parent",
                    "Category hierarchy cannot contain a cycle",
                    details={"category_id": entity["id"]},
                )
            visited.add(cur_parent)
            anc = conn.execute(
                "SELECT parent_id FROM categories WHERE id = %s", (cur_parent,)
            ).fetchone()
            cur_parent = str(anc["parent_id"]) if anc and anc["parent_id"] is not None else None
        if entity["deleted_at"] is None and parent["parent_id"] is not None:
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
        if entity["deleted_at"] is None:
            check_category_kind_compatible(str(parent["kind"]), entity["kind"])
    elif existing is not None and entity["kind"] != "both" and entity["kind"] != existing["kind"]:
        bad_child = conn.execute(
            "SELECT kind FROM categories "
            "WHERE parent_id = %s AND deleted_at IS NULL AND kind <> %s LIMIT 1",
            (entity["id"], entity["kind"]),
        ).fetchone()
        if bad_child is not None:
            raise ApiError(
                "category_kind_mismatch",
                "Parent category kind conflicts with existing active child category",
            )


def _validate_transaction_db_invariants(
    conn: Connection[Any],
    entity: dict[str, Any],
    *,
    defer_transfer_db_check: bool = False,
) -> None:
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
    if entity["transfer_group_id"] is not None and not defer_transfer_db_check:
        siblings = conn.execute(
            "SELECT id, account_id, type FROM transactions "
            "WHERE transfer_group_id = %s AND id <> %s",
            (entity["transfer_group_id"], entity["id"]),
        ).fetchall()
        for sibling in siblings:
            if str(sibling["type"]) == entity["type"]:
                raise ApiError(
                    "invalid_transfer",
                    f"Transfer group '{entity['transfer_group_id']}' already has a {entity['type']} leg",
                    details={"transfer_group_id": entity["transfer_group_id"]},
                )
            if str(sibling["account_id"]) == entity["account_id"]:
                raise ApiError(
                    "invalid_transfer",
                    "Transfer legs must use distinct accounts",
                    details={"transfer_group_id": entity["transfer_group_id"]},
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
    defer_category_db_check: bool = False,
    defer_transfer_db_check: bool = False,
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
    found = _fetch_existing(conn, entity_type, entity_id, for_update=True)
    meta_base = dict(metadata_extra) if metadata_extra else {}

    if found is None:
        if entity_type == "category" and not defer_category_db_check:
            _validate_category_db_invariants(conn, canonical, None)
        elif entity_type == "transaction":
            _validate_transaction_db_invariants(
                conn, canonical, defer_transfer_db_check=defer_transfer_db_check
            )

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
        if entity_type == "category" and not defer_category_db_check:
            _validate_category_db_invariants(conn, canonical, existing)
        elif entity_type == "transaction":
            _validate_transaction_db_invariants(
                conn, canonical, defer_transfer_db_check=defer_transfer_db_check
            )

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
    # Acquire outer-transaction write lock before any savepoints so seq commit order
    # and LWW comparisons are strictly serialized with concurrent writers.
    acquire_write_lock(conn)

    actor = f"mobile:{device_id}"
    indexed = list(enumerate(items))
    indexed.sort(key=lambda pair: _topo_tier(pair[1]))

    # Order category items for safe multi-category transitions within one batch:
    # 1. Brand-new root categories (establish FKs for any child/reparent in the batch)
    # 2. Existing categories being soft-deleted whose target parent already exists
    #    (children before roots, clearing active children before parent narrowing/reparenting)
    # 3. Existing children promoted to root (clears active children before former parent moves)
    # 4. Remaining categories topologically (parents before children; within a wave, existing
    #    children moving away before existing roots demoting to Level 2)
    cat_entries = [
        p for p in indexed if isinstance(p[1], dict) and p[1].get("entity_type") == "category"
    ]
    existing_cat_parents: dict[str, str | None] = {}
    if len(cat_entries) > 1:
        cat_ids: set[str] = set()
        probe_ids: set[str] = set()
        for _, it in cat_entries:
            ent = it.get("entity")
            if isinstance(ent, dict):
                cid = ent.get("id")
                pid = ent.get("parent_id")
                if isinstance(cid, str):
                    cat_ids.add(cid)
                    if UUIDV7_RE.fullmatch(cid):
                        probe_ids.add(cid)
                if isinstance(pid, str) and UUIDV7_RE.fullmatch(pid):
                    probe_ids.add(pid)
        if probe_ids:
            for row in conn.execute(
                "SELECT id, parent_id FROM categories WHERE id = ANY(%s::UUID[])",
                (list(probe_ids),),
            ).fetchall():
                existing_cat_parents[str(row["id"])] = (
                    str(row["parent_id"]) if row["parent_id"] is not None else None
                )

        new_roots: list[tuple[int, Any]] = []
        new_root_ids: set[str] = set()
        for pair in cat_entries:
            ent = pair[1].get("entity")
            cid = ent.get("id") if isinstance(ent, dict) else None
            pid = ent.get("parent_id") if isinstance(ent, dict) else None
            if isinstance(cid, str) and cid not in existing_cat_parents and pid is None:
                new_roots.append(pair)
                new_root_ids.add(cid)

        existing_tombstones: list[tuple[int, Any]] = []
        promoted_roots: list[tuple[int, Any]] = []
        other_cats: list[tuple[int, Any]] = []
        placed_early_idx: set[int] = {idx for idx, _ in new_roots}
        for pair in cat_entries:
            orig_idx, it = pair
            if orig_idx in placed_early_idx:
                continue
            ent = it.get("entity")
            cid = ent.get("id") if isinstance(ent, dict) else None
            pid = ent.get("parent_id") if isinstance(ent, dict) else None
            deleted_at = ent.get("deleted_at") if isinstance(ent, dict) else None
            if (
                isinstance(cid, str)
                and cid in existing_cat_parents
                and deleted_at is not None
                and (
                    pid is None
                    or (isinstance(pid, str) and (pid in existing_cat_parents or pid in new_root_ids))
                )
            ):
                existing_tombstones.append(pair)
            elif (
                isinstance(cid, str)
                and cid in existing_cat_parents
                and existing_cat_parents[cid] is not None
                and pid is None
            ):
                promoted_roots.append(pair)
            else:
                other_cats.append(pair)

        existing_tombstones.sort(
            key=lambda pair: (
                0
                if isinstance(pair[1].get("entity"), dict)
                and isinstance(pair[1]["entity"].get("id"), str)
                and existing_cat_parents.get(pair[1]["entity"]["id"]) is not None
                else 1
            )
        )

        ordered_cats: list[tuple[int, Any]] = [
            *new_roots,
            *existing_tombstones,
            *promoted_roots,
        ]
        placed_cats: set[str] = {
            pair[1]["entity"]["id"]
            for pair in ordered_cats
            if isinstance(pair[1].get("entity"), dict)
            and isinstance(pair[1]["entity"].get("id"), str)
        }
        remaining_cats = list(other_cats)
        while remaining_cats:
            wave: list[tuple[int, Any]] = []
            next_rem: list[tuple[int, Any]] = []
            for pair in remaining_cats:
                ent = pair[1].get("entity")
                pid = ent.get("parent_id") if isinstance(ent, dict) else None
                if not isinstance(pid, str) or pid not in cat_ids or pid in placed_cats:
                    wave.append(pair)
                else:
                    next_rem.append(pair)
            if not wave:
                ordered_cats.extend(next_rem)
                break
            wave.sort(
                key=lambda pair: (
                    1
                    if isinstance(pair[1].get("entity"), dict)
                    and isinstance(pair[1]["entity"].get("id"), str)
                    and pair[1]["entity"]["id"] in existing_cat_parents
                    and existing_cat_parents[pair[1]["entity"]["id"]] is None
                    else 0
                )
            )
            for pair in wave:
                ordered_cats.append(pair)
                ent = pair[1].get("entity")
                cid = ent.get("id") if isinstance(ent, dict) else None
                if isinstance(cid, str):
                    placed_cats.add(cid)
            remaining_cats = next_rem
        cat_entries = ordered_cats
        cat_iter = iter(ordered_cats)
        indexed = [
            next(cat_iter)
            if isinstance(p[1], dict) and p[1].get("entity_type") == "category"
            else p
            for p in indexed
        ]

    results: list[dict[str, Any] | None] = [None] * len(items)

    # Pre-validate transfer groups contained within the same push batch so malformed pairs
    # (e.g., same-account out+in or duplicate transfer_in legs) reject ALL legs in the group
    # instead of applying the first leg and rejecting only the second.
    batch_transfer_groups: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for orig_idx, item in indexed:
        if not isinstance(item, dict) or item.get("entity_type") != "transaction":
            continue
        ent = item.get("entity")
        if not isinstance(ent, dict):
            continue
        ent_id = ent.get("id")
        tg_id = ent.get("transfer_group_id")
        tx_type = ent.get("type")
        if (
            isinstance(ent_id, str)
            and isinstance(tg_id, str)
            and tg_id
            and tx_type in ("transfer_out", "transfer_in")
        ):
            batch_transfer_groups.setdefault(tg_id, []).append((orig_idx, ent))

    for tg_id, legs in batch_transfer_groups.items():
        if len(legs) < 2:
            continue
        outs = [ent for _, ent in legs if ent.get("type") == "transfer_out"]
        ins = [ent for _, ent in legs if ent.get("type") == "transfer_in"]
        dup_out = len({ent["id"] for ent in outs}) > 1
        dup_in = len({ent["id"] for ent in ins}) > 1
        same_account = any(
            o.get("id") != i.get("id") and o.get("account_id") == i.get("account_id")
            for o in outs
            for i in ins
        )
        if dup_out or dup_in or same_account:
            msg = (
                "Transfer legs in batch must use distinct accounts"
                if same_account
                else f"Transfer group '{tg_id}' contains duplicate transfer legs"
            )
            for orig_idx, ent in legs:
                results[orig_idx] = {
                    "entity_type": "transaction",
                    "entity_id": str(ent.get("id", "")),
                    "status": "rejected",
                    "server_seq": None,
                    "reason_code": "invalid_transfer",
                    "message": msg,
                }

    # Map each leg of a valid multi-leg transfer group to its full group so paired
    # updates (such as swapping A -> B to B -> A) apply inside one savepoint with
    # deferred transfer constraint validation.
    valid_multi_leg_groups: dict[int, tuple[str, list[tuple[int, dict[str, Any]]]]] = {}
    for tg_id, legs in batch_transfer_groups.items():
        if len(legs) >= 2 and all(results[i] is None for i, _ in legs):
            for idx_i, _ in legs:
                valid_multi_leg_groups[idx_i] = (tg_id, legs)

    retryable_cat_reasons = ("category_kind_mismatch", "category_has_active_children")
    categories_retry_done = False

    def _retry_coordinated_categories() -> None:
        nonlocal categories_retry_done
        if categories_retry_done:
            return
        categories_retry_done = True
        if len(cat_entries) < 2:
            return

        # Phase A: individual per-item progress loop. Whenever an earlier category applied
        # (including during pass 1), retry each remaining category_kind_mismatch /
        # category_has_active_children candidate in its own savepoint until a pass makes no
        # progress. This resolves one-way dependencies (e.g. root both->expense + child
        # income->expense, or reparented child + demoted root) even if only one item remains.
        progress = any(
            results[c_idx] is not None and results[c_idx]["status"] == "applied"
            for c_idx, _ in cat_entries
        )
        while progress:
            progress = False
            pending = [
                (c_idx, c_item)
                for c_idx, c_item in cat_entries
                if results[c_idx] is not None
                and results[c_idx]["status"] == "rejected"
                and results[c_idx]["reason_code"] in retryable_cat_reasons
            ]
            if not pending:
                break
            for c_idx, c_item in pending:
                try:
                    with conn.transaction():
                        res = apply_single_entity(
                            conn,
                            entity_type="category",
                            raw_entity=c_item.get("entity"),
                            actor=actor,
                            metadata_extra={"device_id": device_id},
                        )
                    results[c_idx] = res
                    if res["status"] == "applied":
                        progress = True
                except (ApiError, PgError):
                    pass

        # Phase B: per-component deferred-trigger retry for mutual cycles/flips (e.g. root +
        # active child both switching expense -> income). Partition remaining candidates by
        # undirected connected components over incoming and existing DB parent links so an
        # unrelated invalid category never rolls back a valid coordinated pair.
        remaining = [
            (c_idx, c_item)
            for c_idx, c_item in cat_entries
            if results[c_idx] is not None
            and results[c_idx]["status"] == "rejected"
            and results[c_idx]["reason_code"] in retryable_cat_reasons
        ]
        if len(remaining) < 2:
            return

        uf_parent: dict[str, str] = {}

        def _uf_find(node: str) -> str:
            root = node
            while uf_parent.get(root, root) != root:
                root = uf_parent[root]
            cur = node
            while uf_parent.get(cur, cur) != root:
                nxt = uf_parent[cur]
                uf_parent[cur] = root
                cur = nxt
            return root

        def _uf_union(a: str, b: str) -> None:
            ra, rb = _uf_find(a), _uf_find(b)
            if ra != rb:
                uf_parent[rb] = ra

        for _, c_item in remaining:
            ent = c_item.get("entity")
            if not isinstance(ent, dict):
                continue
            cid = ent.get("id")
            if not isinstance(cid, str):
                continue
            uf_parent.setdefault(cid, cid)
            inc_pid = ent.get("parent_id")
            if isinstance(inc_pid, str):
                uf_parent.setdefault(inc_pid, inc_pid)
                _uf_union(cid, inc_pid)
            old_pid = existing_cat_parents.get(cid)
            if isinstance(old_pid, str):
                uf_parent.setdefault(old_pid, old_pid)
                _uf_union(cid, old_pid)

        components: dict[str, list[tuple[int, Any]]] = {}
        for pair in remaining:
            ent = pair[1].get("entity")
            cid = ent.get("id") if isinstance(ent, dict) else None
            if not isinstance(cid, str):
                continue
            components.setdefault(_uf_find(cid), []).append(pair)

        for comp in components.values():
            if len(comp) < 2:
                continue
            retry_outcomes: dict[int, dict[str, Any]] = {}
            try:
                with conn.transaction():
                    conn.execute("SET CONSTRAINTS trg_categories_invariants DEFERRED")
                    for c_idx, c_item in comp:
                        retry_outcomes[c_idx] = apply_single_entity(
                            conn,
                            entity_type="category",
                            raw_entity=c_item.get("entity"),
                            actor=actor,
                            metadata_extra={"device_id": device_id},
                            defer_category_db_check=True,
                        )
                    conn.execute("SET CONSTRAINTS trg_categories_invariants IMMEDIATE")
                for c_idx, c_res in retry_outcomes.items():
                    results[c_idx] = c_res
            except (ApiError, PgError):
                # Component is still invalid; keep original per-item rejected results.
                pass

    for orig_idx, item in indexed:
        if not categories_retry_done and _topo_tier(item) >= 3:
            _retry_coordinated_categories()
        if results[orig_idx] is not None:
            continue

        if orig_idx in valid_multi_leg_groups:
            group_tg_id, group_legs = valid_multi_leg_groups[orig_idx]
            group_outcomes: dict[int, dict[str, Any]] = {}
            try:
                with conn.transaction():
                    is_new_group = (
                        UUIDV7_RE.fullmatch(group_tg_id) is None
                        or conn.execute(
                            "SELECT 1 FROM transactions WHERE transfer_group_id = %s LIMIT 1",
                            (group_tg_id,),
                        ).fetchone()
                        is None
                    )
                    conn.execute("SET CONSTRAINTS trg_transactions_transfer_invariants DEFERRED")
                    for leg_idx, leg_ent in group_legs:
                        leg_id = str(leg_ent.get("id", ""))
                        try:
                            with conn.transaction():
                                leg_res = apply_single_entity(
                                    conn,
                                    entity_type="transaction",
                                    raw_entity=leg_ent,
                                    actor=actor,
                                    metadata_extra={"device_id": device_id},
                                    defer_transfer_db_check=True,
                                )
                            group_outcomes[leg_idx] = leg_res
                        except ApiError as err:
                            group_outcomes[leg_idx] = {
                                "entity_type": "transaction",
                                "entity_id": leg_id,
                                "status": "rejected",
                                "server_seq": None,
                                "reason_code": err.code,
                                "message": err.message,
                            }
                        except PgError as exc:
                            translated = translate_pg_error(exc)
                            group_outcomes[leg_idx] = {
                                "entity_type": "transaction",
                                "entity_id": leg_id,
                                "status": "rejected",
                                "server_seq": None,
                                "reason_code": translated.code if translated else "invalid_field",
                                "message": translated.message if translated else str(exc),
                            }
                    # For a brand-new transfer pair sent together in one batch, roll back both
                    # legs if either leg failed validation so no one-sided debit/credit commits.
                    if is_new_group and any(
                        r["status"] == "rejected" for r in group_outcomes.values()
                    ):
                        raise ApiError(
                            "invalid_transfer",
                            "Companion leg of new transfer was rejected; rolled back transfer pair",
                        )
                    conn.execute("SET CONSTRAINTS trg_transactions_transfer_invariants IMMEDIATE")
                for leg_idx, leg_res in group_outcomes.items():
                    results[leg_idx] = leg_res
            except ApiError as err:
                for leg_idx, leg_ent in group_legs:
                    prev_res = group_outcomes.get(leg_idx)
                    if prev_res is not None and prev_res["status"] == "rejected":
                        results[leg_idx] = prev_res
                    else:
                        results[leg_idx] = {
                            "entity_type": "transaction",
                            "entity_id": str(leg_ent.get("id", "")),
                            "status": "rejected",
                            "server_seq": None,
                            "reason_code": err.code,
                            "message": err.message,
                        }
            except PgError as exc:
                translated = translate_pg_error(exc)
                code = translated.code if translated else "invalid_field"
                msg = translated.message if translated else str(exc)
                for leg_idx, leg_ent in group_legs:
                    prev_res = group_outcomes.get(leg_idx)
                    if prev_res is not None and prev_res["status"] == "rejected":
                        results[leg_idx] = prev_res
                    else:
                        results[leg_idx] = {
                            "entity_type": "transaction",
                            "entity_id": str(leg_ent.get("id", "")),
                            "status": "rejected",
                            "server_seq": None,
                            "reason_code": code,
                            "message": msg,
                        }
            continue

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

    if not categories_retry_done:
        _retry_coordinated_categories()

    return [r for r in results if r is not None]


def _collect_future_dependencies(
    conn: Connection[Any],
    page_items: list[dict[str, Any]],
    page_max_seq: int,
) -> list[dict[str, Any]]:
    """Find accounts/categories referenced by `page_items` whose server_seq > page_max_seq.

    When an account or category is updated after its dependent transactions, its server_seq
    moves forward past those transactions. Including those future-seq dependencies on the
    page keeps every page self-contained for client-side topological apply without skipping
    the cursor (`next_seq` stays at `page_max_seq`).
    """
    needed_acc_ids: set[str] = set()
    needed_cat_ids: set[str] = set()
    included_keys = {(c["entity_type"], c["entity"]["id"]) for c in page_items}

    for item in page_items:
        etype = item["entity_type"]
        ent = item["entity"]
        if etype == "transaction":
            needed_acc_ids.add(ent["account_id"])
            if ent["category_id"] is not None:
                needed_cat_ids.add(ent["category_id"])
        elif etype == "category" and ent["parent_id"] is not None:
            needed_cat_ids.add(ent["parent_id"])

    deps: dict[tuple[str, str], dict[str, Any]] = {}

    # Resolve referenced categories (and their Level-1 parents) that sit past page_max_seq
    frontier = set(needed_cat_ids)
    while frontier:
        missing = [
            cid
            for cid in frontier
            if ("category", cid) not in included_keys and ("category", cid) not in deps
        ]
        frontier = set()
        if not missing:
            break
        rows = conn.execute(
            "SELECT * FROM categories WHERE id = ANY(%s::UUID[])",
            (missing,),
        ).fetchall()
        for row in rows:
            cid = str(row["id"])
            seq = int(row["server_seq"])
            if seq > page_max_seq:
                cat_dict = serialize_category_row(row)
                deps[("category", cid)] = {
                    "server_seq": seq,
                    "entity_type": "category",
                    "entity": cat_dict,
                }
                if cat_dict["parent_id"] is not None:
                    frontier.add(cat_dict["parent_id"])

    missing_accs = [aid for aid in needed_acc_ids if ("account", aid) not in included_keys]
    if missing_accs:
        rows = conn.execute(
            "SELECT * FROM accounts WHERE id = ANY(%s::UUID[])",
            (missing_accs,),
        ).fetchall()
        for row in rows:
            aid = str(row["id"])
            seq = int(row["server_seq"])
            if seq > page_max_seq:
                deps[("account", aid)] = {
                    "server_seq": seq,
                    "entity_type": "account",
                    "entity": serialize_account_row(row),
                }

    return sorted(deps.values(), key=lambda c: c["server_seq"])


def pull_changes(
    conn: Connection[Any],
    *,
    since_seq: int,
    limit: int,
) -> dict[str, Any]:
    """Fetch snapshot-consistent, dependency-complete changes ordered by server_seq ASC."""
    # Single REPEATABLE READ READ ONLY snapshot prevents concurrent updates from
    # shifting server_seq between index selection and entity reads.
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")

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
        raw_page = rows[:limit]

        page_items: list[dict[str, Any]] = []
        for item in raw_page:
            etype = str(item["entity_type"])
            eid = str(item["entity_id"])
            fetched = _fetch_existing(conn, etype, eid)
            if fetched is None:
                continue
            entity_dict, seq = fetched
            page_items.append(
                {
                    "server_seq": seq,
                    "entity_type": etype,
                    "entity": entity_dict,
                }
            )

        if not page_items:
            return {
                "since_seq": since_seq,
                "next_seq": since_seq,
                "has_more": False,
                "changes": [],
            }

        page_max_seq = page_items[-1]["server_seq"]
        future_deps: list[dict[str, Any]] = []
        if has_more:
            future_deps = _collect_future_dependencies(conn, page_items, page_max_seq)
            # Shrink contiguous prefix so len(page_items) + len(future_deps) <= limit
            # while always keeping at least 1 primary item so the cursor advances.
            while len(page_items) > 1 and len(page_items) + len(future_deps) > limit:
                overflow = len(page_items) + len(future_deps) - limit
                new_len = max(1, len(page_items) - overflow)
                page_items = page_items[:new_len]
                page_max_seq = page_items[-1]["server_seq"]
                future_deps = _collect_future_dependencies(conn, page_items, page_max_seq)
            # Strictly honor len(changes) <= limit even for tiny limits (e.g. limit=1):
            # if a single primary item plus its future deps exceeds limit, omit future_deps
            # (clients buffer across has_more == true before final topological apply).
            if len(page_items) + len(future_deps) > limit:
                future_deps = []

        changes = sorted([*page_items, *future_deps], key=lambda c: c["server_seq"])
        next_seq = page_max_seq

    return {
        "since_seq": since_seq,
        "next_seq": next_seq,
        "has_more": has_more,
        "changes": changes,
    }
