"""Strict canonical validator for runecash_snapshot.json v1 against frozen M0 contracts."""

from __future__ import annotations

import re
from typing import Any

from mk_to_runecash.errors import MigrationError
from mk_to_runecash.money import CURRENCY_RE, I64_MAX, I64_MIN
from mk_to_runecash.timestamps import is_valid_utc_ms_timestamp
from mk_to_runecash.uuidv7 import is_valid_uuidv7

ORIGIN_RE = re.compile(r"^(mobile|migration|agent:[a-z0-9][a-z0-9_-]{0,47})$")
VALID_CATEGORY_KINDS = frozenset({"expense", "income", "both"})
VALID_TX_TYPES = frozenset({"expense", "income", "transfer_out", "transfer_in"})
VALID_TX_STATUS = frozenset({"confirmed", "draft"})


def _is_exact_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_snapshot_v1(
    snapshot: dict[str, Any],
    *,
    require_migration_rules: bool = True,
) -> dict[str, int]:
    """Validate every invariant from domain-rules.md and snapshot-v1.md.

    Returns computed confirmed balances per account_id (in minor units).
    Raises MigrationError on any violation.
    """
    schema_version = snapshot.get("schema_version")
    if not _is_exact_int(schema_version) or schema_version != 1:
        raise MigrationError(
            f"Unsupported schema_version: {schema_version!r}",
            code="unsupported_schema_version",
        )
    if not is_valid_utc_ms_timestamp(snapshot.get("exported_at", "")):
        raise MigrationError(
            f"Invalid exported_at timestamp: {snapshot.get('exported_at')!r}",
            code="invalid_timestamp",
        )
    if require_migration_rules and snapshot.get("source") != "mk_to_runecash":
        raise MigrationError(
            f"Expected source='mk_to_runecash', got {snapshot.get('source')!r}",
            code="invalid_field",
        )

    accounts_list = snapshot.get("accounts")
    categories_list = snapshot.get("categories")
    transactions_list = snapshot.get("transactions")
    if (
        not isinstance(accounts_list, list)
        or not isinstance(categories_list, list)
        or not isinstance(transactions_list, list)
    ):
        raise MigrationError(
            "Snapshot must contain list fields 'accounts', 'categories', and 'transactions'",
            code="invalid_field",
        )

    # 1. Accounts validation + deterministic sort check (id ASC)
    accounts: dict[str, dict[str, Any]] = {}
    acc_ids: list[str] = []
    for acc in accounts_list:
        aid = acc.get("id")
        if not is_valid_uuidv7(aid):
            raise MigrationError(f"Invalid account UUIDv7: {aid!r}", code="invalid_uuidv7")
        if aid in accounts:
            raise MigrationError(f"Duplicate account id: {aid}", code="duplicate_entity_id")
        name = acc.get("name")
        if not isinstance(name, str) or not (1 <= len(name.strip()) <= 120):
            raise MigrationError(f"Invalid account name: {name!r}", code="invalid_field")
        cur = acc.get("currency")
        if not isinstance(cur, str) or not CURRENCY_RE.match(cur):
            raise MigrationError(f"Invalid account currency: {cur!r}", code="invalid_currency")
        ob = acc.get("opening_balance_minor")
        if not _is_exact_int(ob) or not (I64_MIN <= ob <= I64_MAX):
            raise MigrationError(f"Invalid opening_balance_minor: {ob!r}", code="invalid_amount")
        for ts_key in ("opening_balance_at", "updated_at"):
            if not is_valid_utc_ms_timestamp(acc.get(ts_key, "")):
                raise MigrationError(
                    f"Invalid account.{ts_key}: {acc.get(ts_key)!r}", code="invalid_timestamp"
                )
        for opt_ts in ("archived_at", "deleted_at"):
            if acc.get(opt_ts) is not None and not is_valid_utc_ms_timestamp(acc[opt_ts]):
                raise MigrationError(
                    f"Invalid account.{opt_ts}: {acc[opt_ts]!r}", code="invalid_timestamp"
                )
        if require_migration_rules and acc.get("deleted_at") is not None:
            raise MigrationError(
                "Migration accounts must have deleted_at=null", code="invalid_field"
            )
        accounts[aid] = acc
        acc_ids.append(aid)

    if acc_ids != sorted(acc_ids):
        raise MigrationError(
            "Accounts are not deterministically sorted by id ASC", code="invalid_sort_order"
        )

    # 2. Categories validation + strict 2-level hierarchy + deterministic sort check
    categories: dict[str, dict[str, Any]] = {}
    cat_sort_keys: list[tuple[bool, str, str]] = []
    for cat in categories_list:
        cid = cat.get("id")
        if not is_valid_uuidv7(cid):
            raise MigrationError(f"Invalid category UUIDv7: {cid!r}", code="invalid_uuidv7")
        if cid in categories:
            raise MigrationError(f"Duplicate category id: {cid}", code="duplicate_entity_id")
        name = cat.get("name")
        if not isinstance(name, str) or not (1 <= len(name.strip()) <= 120):
            raise MigrationError(f"Invalid category name: {name!r}", code="invalid_field")
        kind = cat.get("kind")
        if kind not in VALID_CATEGORY_KINDS:
            raise MigrationError(f"Invalid category kind: {kind!r}", code="invalid_field")
        if cat.get("color") is not None and (
            not isinstance(cat["color"], str) or len(cat["color"]) > 32
        ):
            raise MigrationError(f"Invalid category color: {cat['color']!r}", code="invalid_field")
        if cat.get("icon") is not None and (
            not isinstance(cat["icon"], str) or len(cat["icon"]) > 64
        ):
            raise MigrationError(f"Invalid category icon: {cat['icon']!r}", code="invalid_field")
        if not is_valid_utc_ms_timestamp(cat.get("updated_at", "")):
            raise MigrationError(
                f"Invalid category.updated_at: {cat.get('updated_at')!r}", code="invalid_timestamp"
            )
        if cat.get("deleted_at") is not None and not is_valid_utc_ms_timestamp(cat["deleted_at"]):
            raise MigrationError(
                f"Invalid category.deleted_at: {cat['deleted_at']!r}", code="invalid_timestamp"
            )
        if require_migration_rules and cat.get("deleted_at") is not None:
            raise MigrationError(
                "Migration categories must have deleted_at=null", code="invalid_field"
            )

        pid = cat.get("parent_id")
        if pid is not None:
            if not is_valid_uuidv7(pid):
                raise MigrationError(f"Invalid parent_id UUIDv7: {pid!r}", code="invalid_uuidv7")
            if pid == cid:
                raise MigrationError(f"Category {cid} self-parents", code="category_self_parent")
            parent = categories.get(pid)
            if parent is None:
                raise MigrationError(
                    f"Category {cid} references missing or out-of-order parent {pid}",
                    code="foreign_key_missing",
                )
            if parent.get("parent_id") is not None:
                raise MigrationError(
                    f"Category {cid} exceeds depth 2", code="category_depth_exceeded"
                )
            if parent["kind"] != "both" and kind != parent["kind"]:
                raise MigrationError(
                    f"Category {cid} kind={kind} conflicts with parent kind={parent['kind']}",
                    code="category_kind_mismatch",
                )
        categories[cid] = cat
        cat_sort_keys.append((pid is not None, pid or "", cid))

    if cat_sort_keys != sorted(cat_sort_keys):
        raise MigrationError(
            "Categories are not deterministically sorted by (parent_id IS NOT NULL, parent_id, id)",
            code="invalid_sort_order",
        )

    # 3. Transactions validation + transfer pair integrity + balance computation
    tx_ids: set[str] = set()
    tx_sort_keys: list[tuple[str, str]] = []
    transfer_groups: dict[str, list[dict[str, Any]]] = {}
    balances: dict[str, int] = {aid: acc["opening_balance_minor"] for aid, acc in accounts.items()}

    for tx in transactions_list:
        tid = tx.get("id")
        if not is_valid_uuidv7(tid):
            raise MigrationError(f"Invalid transaction UUIDv7: {tid!r}", code="invalid_uuidv7")
        if tid in tx_ids:
            raise MigrationError(f"Duplicate transaction id: {tid}", code="duplicate_entity_id")
        tx_ids.add(tid)

        aid = tx.get("account_id")
        if not is_valid_uuidv7(aid) or aid not in accounts:
            raise MigrationError(
                f"Transaction {tid} references missing account_id={aid!r}",
                code="foreign_key_missing",
            )

        tx_type = tx.get("type")
        if tx_type not in VALID_TX_TYPES:
            raise MigrationError(f"Invalid transaction type: {tx_type!r}", code="invalid_field")

        amt = tx.get("amount_minor")
        if not _is_exact_int(amt) or amt <= 0 or amt > I64_MAX:
            raise MigrationError(
                f"Transaction {tid} amount_minor must be > 0 integer, got {amt!r}",
                code="invalid_amount",
            )

        for ts_key in ("occurred_at", "updated_at"):
            if not is_valid_utc_ms_timestamp(tx.get(ts_key, "")):
                raise MigrationError(
                    f"Invalid transaction.{ts_key}: {tx.get(ts_key)!r}", code="invalid_timestamp"
                )
        if tx.get("deleted_at") is not None and not is_valid_utc_ms_timestamp(tx["deleted_at"]):
            raise MigrationError(
                f"Invalid transaction.deleted_at: {tx['deleted_at']!r}", code="invalid_timestamp"
            )

        note = tx.get("note")
        if note is not None and (not isinstance(note, str) or len(note) > 2000):
            raise MigrationError(f"Invalid transaction note on {tid}", code="invalid_field")

        tags = tx.get("tags")
        if (
            not isinstance(tags, list)
            or len(tags) > 32
            or any(not isinstance(t, str) or not (1 <= len(t.strip()) <= 64) for t in tags)
            or tags != sorted(set(tags))
        ):
            raise MigrationError(
                f"Invalid or unsorted tags on {tid}: {tags!r}", code="invalid_field"
            )

        status = tx.get("status")
        if status not in VALID_TX_STATUS:
            raise MigrationError(f"Invalid status on {tid}: {status!r}", code="invalid_field")
        origin = tx.get("origin")
        if not isinstance(origin, str) or not ORIGIN_RE.match(origin):
            raise MigrationError(f"Invalid origin on {tid}: {origin!r}", code="invalid_origin")

        if require_migration_rules:
            if origin != "migration":
                raise MigrationError(
                    f"Migration transaction {tid} must have origin='migration'",
                    code="invalid_origin",
                )
            if status != "confirmed":
                raise MigrationError(
                    f"Migration transaction {tid} must have status='confirmed'",
                    code="invalid_field",
                )
            if tx.get("deleted_at") is not None:
                raise MigrationError(
                    f"Migration transaction {tid} must have deleted_at=null",
                    code="invalid_field",
                )

        cat_id = tx.get("category_id")
        tg_id = tx.get("transfer_group_id")
        if tx_type in ("transfer_out", "transfer_in"):
            if not is_valid_uuidv7(tg_id):
                raise MigrationError(
                    f"Transfer {tid} missing valid transfer_group_id", code="invalid_transfer"
                )
            if cat_id is not None:
                raise MigrationError(
                    f"Transfer {tid} must have category_id=null", code="invalid_transfer"
                )
            transfer_groups.setdefault(tg_id, []).append(tx)
        else:
            if tg_id is not None:
                raise MigrationError(
                    f"Non-transfer {tid} must have transfer_group_id=null", code="invalid_transfer"
                )
            if cat_id is not None:
                if not is_valid_uuidv7(cat_id) or cat_id not in categories:
                    raise MigrationError(
                        f"Transaction {tid} references missing category_id={cat_id!r}",
                        code="foreign_key_missing",
                    )
                cat_kind = categories[cat_id]["kind"]
                if cat_kind != "both" and cat_kind != tx_type:
                    raise MigrationError(
                        f"Transaction {tid} type={tx_type!r} conflicts with "
                        f"category kind={cat_kind!r}",
                        code="category_kind_mismatch",
                    )

        tx_sort_keys.append((tx["occurred_at"], tid))

        if tx.get("deleted_at") is None and status == "confirmed":
            if tx_type in ("income", "transfer_in"):
                balances[aid] += amt
            else:
                balances[aid] -= amt

    if tx_sort_keys != sorted(tx_sort_keys):
        raise MigrationError(
            "Transactions are not deterministically sorted by (occurred_at ASC, id ASC)",
            code="invalid_sort_order",
        )

    for tg_id, legs in transfer_groups.items():
        types = {leg["type"] for leg in legs}
        if len(legs) > 2:
            raise MigrationError(
                f"Transfer group {tg_id} has {len(legs)} legs (max 2)", code="invalid_transfer"
            )
        if require_migration_rules and types != {"transfer_out", "transfer_in"}:
            raise MigrationError(
                f"Migration transfer group {tg_id} is incomplete: {sorted(types)}",
                code="invalid_transfer",
            )
        if len(legs) == 2:
            if types != {"transfer_out", "transfer_in"}:
                raise MigrationError(
                    f"Transfer group {tg_id} must pair transfer_out and transfer_in",
                    code="invalid_transfer",
                )
            if legs[0]["account_id"] == legs[1]["account_id"]:
                raise MigrationError(
                    f"Transfer group {tg_id} links the same account on both legs",
                    code="invalid_transfer",
                )

    return balances
