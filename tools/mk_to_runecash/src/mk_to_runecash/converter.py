"""Core Money Keeper -> RuneCash snapshot v1 conversion, deduplication, and reconciliation."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from mk_to_runecash.category_map import ResolvedCategoryTree, load_category_map
from mk_to_runecash.errors import MigrationError
from mk_to_runecash.timestamps import (
    is_valid_utc_ms_timestamp,
    load_timezone,
    now_utc_ms,
    start_of_local_day_utc,
)
from mk_to_runecash.uuidv7 import UuidV7Generator
from mk_to_runecash.validator import validate_snapshot_v1
from mk_to_runecash.xlsx_parser import ParsedSheet, RawTransactionRow, parse_workbook


@dataclass
class _MergedAccount:
    name: str
    currency: str
    opening_balance_minor: int
    closing_balance_minor: int
    opening_balance_at_utc: str
    rows: list[RawTransactionRow]


@dataclass
class ConversionResult:
    snapshot: dict[str, Any]
    accounts_count: int
    categories_count: int
    transactions_count: int
    deduplicated_rows_count: int


def _verify_sheet_balance_chain(sheet: ParsedSheet) -> None:
    """Verify exact minor-unit Opening -> Closing balance chain for a single worksheet."""
    running = sheet.opening_balance_minor
    sum_in = 0
    sum_out = 0

    for row in sheet.rows:
        prev = running
        if row.tx_type in ("income", "transfer_in"):
            running += row.amount_minor
            sum_in += row.amount_minor
        else:
            running -= row.amount_minor
            sum_out += row.amount_minor

        if row.running_balance_minor is not None and running != row.running_balance_minor:
            raise MigrationError(
                f"Running balance mismatch: expected {running} minor units "
                f"(prev={prev}, {row.tx_type}={row.amount_minor}), "
                f"sheet has {row.running_balance_minor}",
                code="balance_mismatch",
                file_path=sheet.file_path,
                sheet=sheet.sheet_name,
                row=row.row_num,
            )
        row.prev_balance_minor = prev
        row.computed_balance_minor = running

    expected_closing = sheet.opening_balance_minor + sum_in - sum_out
    if expected_closing != sheet.closing_balance_minor:
        blame_row = sheet.closing_balance_row or (sheet.rows[-1].row_num if sheet.rows else 1)
        raise MigrationError(
            f"Closing balance mismatch: opening({sheet.opening_balance_minor}) "
            f"+ in({sum_in}) - out({sum_out}) = {expected_closing}, "
            f"sheet Closing balance is {sheet.closing_balance_minor}",
            code="balance_mismatch",
            file_path=sheet.file_path,
            sheet=sheet.sheet_name,
            row=blame_row,
        )

    if sheet.total_income_minor is not None and sum_in != sheet.total_income_minor:
        raise MigrationError(
            f"Total income mismatch: sum(income, transfer_in)={sum_in}, "
            f"sheet Total income is {sheet.total_income_minor}",
            code="balance_mismatch",
            file_path=sheet.file_path,
            sheet=sheet.sheet_name,
            row=sheet.total_income_row or 1,
        )

    if sheet.total_expense_minor is not None and sum_out != sheet.total_expense_minor:
        raise MigrationError(
            f"Total expense mismatch: sum(expense, transfer_out)={sum_out}, "
            f"sheet Total expense is {sheet.total_expense_minor}",
            code="balance_mismatch",
            file_path=sheet.file_path,
            sheet=sheet.sheet_name,
            row=sheet.total_expense_row or 1,
        )


def _row_dedupe_key(row: RawTransactionRow) -> tuple[Any, ...]:
    """Deduplication key anchored by exact running balances before & after each row.

    Distinguishes multiple identical transactions occurring in the same minute because
    each row transitions the account from a distinct `(prev_balance, after_balance)`.
    """
    return (
        row.occurred_at_utc,
        row.tx_type,
        row.amount_minor,
        row.parent_category,
        row.category,
        row.note or "",
        tuple(row.tags),
        row.prev_balance_minor,
        row.computed_balance_minor,
    )


def _is_contiguous_subsequence(
    needle: list[tuple[Any, ...]], haystack: list[tuple[Any, ...]]
) -> bool:
    if not needle:
        return True
    n = len(needle)
    if n > len(haystack):
        return False
    return any(haystack[i : i + n] == needle for i in range(len(haystack) - n + 1))


def _merge_account_segments(
    account_name: str,
    segments: list[ParsedSheet],
    tz: ZoneInfo,
    exported_at: str,
) -> tuple[_MergedAccount, int]:
    """Merge and deduplicate multi-file worksheets for a single account."""
    currency = segments[0].currency
    for seg in segments[1:]:
        if seg.currency != currency:
            raise MigrationError(
                f"Account {account_name!r} has conflicting currencies across files: "
                f"{currency!r} vs {seg.currency!r}",
                code="invalid_currency",
                file_path=seg.file_path,
                sheet=seg.sheet_name,
                row=1,
            )

    def seg_sort_key(item: tuple[int, ParsedSheet]) -> tuple[int, str, str, int, int]:
        idx, seg = item
        if seg.rows:
            return (
                0,
                seg.rows[0].occurred_at_utc,
                seg.rows[-1].occurred_at_utc,
                -len(seg.rows),
                idx,
            )
        return (1, seg.opening_balance_at_utc or "", "", 0, idx)

    ordered = [seg for _, seg in sorted(enumerate(segments), key=seg_sort_key)]

    # Start from the earliest non-empty segment (or first segment if all empty).
    non_empty = [s for s in ordered if s.rows]
    if not non_empty:
        base = ordered[0]
        for other in ordered[1:]:
            if other.opening_balance_minor != base.opening_balance_minor:
                raise MigrationError(
                    f"Empty sheets for account {account_name!r} disagree on balance: "
                    f"{base.opening_balance_minor} vs {other.opening_balance_minor}",
                    code="balance_mismatch",
                    file_path=other.file_path,
                    sheet=other.sheet_name,
                    row=other.closing_balance_row or 1,
                )
        opening_at = base.opening_balance_at_utc or exported_at
        return (
            _MergedAccount(
                name=account_name,
                currency=currency,
                opening_balance_minor=base.opening_balance_minor,
                closing_balance_minor=base.closing_balance_minor,
                opening_balance_at_utc=opening_at,
                rows=[],
            ),
            0,
        )

    first = non_empty[0]
    merged_rows: list[RawTransactionRow] = list(first.rows)
    merged_keys: list[tuple[Any, ...]] = [_row_dedupe_key(r) for r in merged_rows]
    merged_opening = first.opening_balance_minor
    merged_closing = first.closing_balance_minor
    deduped_count = 0

    for seg in non_empty[1:]:
        seg_keys = [_row_dedupe_key(r) for r in seg.rows]

        # Case 1: Segment is completely contained in already-merged history.
        if _is_contiguous_subsequence(seg_keys, merged_keys):
            deduped_count += len(seg.rows)
            continue

        # Case 2: Find maximal suffix of merged_keys matching prefix of seg_keys.
        max_overlap = min(len(merged_keys), len(seg_keys))
        overlap = 0
        for k in range(max_overlap, 0, -1):
            if merged_keys[-k:] == seg_keys[:k]:
                overlap = k
                break

        if overlap > 0:
            deduped_count += overlap
            new_rows = seg.rows[overlap:]
            merged_rows.extend(new_rows)
            merged_keys.extend(seg_keys[overlap:])
            merged_closing = seg.closing_balance_minor
        elif merged_closing == seg.opening_balance_minor:
            # Exact adjacent consecutive export with zero overlap.
            merged_rows.extend(seg.rows)
            merged_keys.extend(seg_keys)
            merged_closing = seg.closing_balance_minor
        else:
            # Non-contiguous overlap or gap — reject explicitly with sheet + row context.
            raise MigrationError(
                f"Balance discontinuity when merging multi-file sheets for account "
                f"{account_name!r}: previous closing balance is {merged_closing}, "
                f"next file opens at {seg.opening_balance_minor} with no matching overlap",
                code="balance_mismatch",
                file_path=seg.file_path,
                sheet=seg.sheet_name,
                row=seg.rows[0].row_num,
            )

    # Final mathematical proof over the entire merged chronological chain.
    running = merged_opening
    for row in merged_rows:
        delta = row.amount_minor if row.tx_type in ("income", "transfer_in") else -row.amount_minor
        running += delta
        if running != row.computed_balance_minor:
            raise MigrationError(
                f"Merged running balance mismatch for account {account_name!r}: "
                f"expected {running}, row recorded {row.computed_balance_minor}",
                code="balance_mismatch",
                file_path=row.file_path,
                sheet=row.sheet_name,
                row=row.row_num,
            )
    if running != merged_closing:
        last_row = merged_rows[-1]
        raise MigrationError(
            f"Merged closing balance mismatch for account {account_name!r}: "
            f"computed {running}, expected {merged_closing}",
            code="balance_mismatch",
            file_path=last_row.file_path,
            sheet=last_row.sheet_name,
            row=last_row.row_num,
        )

    if first.opening_balance_at_utc is not None:
        opening_at = first.opening_balance_at_utc
    else:
        earliest_dt = merged_rows[0].occurred_at_dt
        assert earliest_dt is not None
        local_day = earliest_dt.astimezone(tz).date()
        opening_at = start_of_local_day_utc(local_day, tz)

    return (
        _MergedAccount(
            name=account_name,
            currency=currency,
            opening_balance_minor=merged_opening,
            closing_balance_minor=merged_closing,
            opening_balance_at_utc=opening_at,
            rows=merged_rows,
        ),
        deduped_count,
    )


def _pair_transfers(
    merged_accounts: list[_MergedAccount],
    id_gen: UuidV7Generator,
) -> dict[int, str]:
    """Pair every transfer_out with its matching transfer_in on a distinct account.

    Returns a mapping `id(row_obj) -> transfer_group_id (UUIDv7)`.
    """
    outs: list[tuple[_MergedAccount, RawTransactionRow]] = []
    ins: list[tuple[_MergedAccount, RawTransactionRow]] = []

    for acc in merged_accounts:
        for row in acc.rows:
            if row.tx_type == "transfer_out":
                outs.append((acc, row))
            elif row.tx_type == "transfer_in":
                ins.append((acc, row))

    if len(outs) != len(ins):
        unmatched = outs[0][1] if len(outs) > len(ins) else ins[0][1]
        raise MigrationError(
            f"Unbalanced transfer legs across workbook(s): "
            f"{len(outs)} transfer_out vs {len(ins)} transfer_in",
            code="invalid_transfer",
            file_path=unmatched.file_path,
            sheet=unmatched.sheet_name,
            row=unmatched.row_num,
        )

    used_in: set[int] = set()
    pair_ids: dict[int, str] = {}

    for out_acc, out_row in outs:
        candidates: list[tuple[int, int]] = []
        for idx, (in_acc, in_row) in enumerate(ins):
            if idx in used_in:
                continue
            if in_acc.name == out_acc.name:
                continue
            if in_row.occurred_at_utc != out_row.occurred_at_utc:
                continue

            same_cur = in_acc.currency == out_acc.currency
            if same_cur and in_row.amount_minor != out_row.amount_minor:
                continue

            score = 0
            if out_row.transfer_account and out_row.transfer_account == in_acc.name:
                score += 4
            if in_row.transfer_account and in_row.transfer_account == out_acc.name:
                score += 4
            if (out_row.note or "") == (in_row.note or "") and (out_row.note is not None):
                score += 2
            if same_cur:
                score += 1
            candidates.append((score, idx))

        if not candidates:
            raise MigrationError(
                f"Orphan transfer_out on account {out_acc.name!r} at {out_row.occurred_at_utc} "
                f"with no matching transfer_in on another account",
                code="invalid_transfer",
                file_path=out_row.file_path,
                sheet=out_row.sheet_name,
                row=out_row.row_num,
            )

        candidates.sort(key=lambda pair: (-pair[0], pair[1]))
        chosen_idx = candidates[0][1]
        used_in.add(chosen_idx)
        _, matched_in = ins[chosen_idx]

        tg_id = id_gen.next_id()
        pair_ids[id(out_row)] = tg_id
        pair_ids[id(matched_in)] = tg_id

    return pair_ids


def convert_workbooks(
    xlsx_paths: list[Path],
    *,
    category_map_path: Path,
    tz_name: str | None,
    exported_at: str | None = None,
) -> ConversionResult:
    """Parse, reconcile, deduplicate, map, validate, and build a canonical snapshot v1."""
    if not xlsx_paths:
        raise MigrationError("At least one input .xlsx file is required", code="invalid_args")

    tz = load_timezone(tz_name)

    if exported_at is not None:
        if not is_valid_utc_ms_timestamp(exported_at):
            raise MigrationError(
                f"--exported-at must be UTC RFC 3339 ms, got {exported_at!r}",
                code="invalid_timestamp",
            )
        ts_exported = exported_at
    else:
        ts_exported = now_utc_ms()

    cat_tree: ResolvedCategoryTree = load_category_map(category_map_path)

    all_sheets: list[ParsedSheet] = []
    for path in xlsx_paths:
        all_sheets.extend(parse_workbook(path, tz=tz, require_balances=True))

    if not all_sheets:
        raise MigrationError(
            "No worksheets found in input workbooks", code="invalid_sheet_structure"
        )

    # 1. Verify Opening -> Closing balance chain independently for EVERY sheet first.
    for sheet in all_sheets:
        _verify_sheet_balance_chain(sheet)

    # 2. Group sheets by account name and deduplicate overlapping files using running balance.
    by_account: dict[str, list[ParsedSheet]] = {}
    for sheet in all_sheets:
        by_account.setdefault(sheet.account_name, []).append(sheet)

    merged_accounts: list[_MergedAccount] = []
    total_deduped = 0
    for acc_name in sorted(by_account.keys()):
        merged, deduped = _merge_account_segments(acc_name, by_account[acc_name], tz, ts_exported)
        merged_accounts.append(merged)
        total_deduped += deduped

    id_gen = UuidV7Generator()

    # 3. Assign UUIDv7s to accounts.
    account_id_by_name: dict[str, str] = {}
    accounts_json: list[dict[str, Any]] = []
    expected_closing_by_id: dict[str, int] = {}

    for acc in merged_accounts:
        aid = id_gen.next_id()
        account_id_by_name[acc.name] = aid
        expected_closing_by_id[aid] = acc.closing_balance_minor
        accounts_json.append(
            {
                "id": aid,
                "name": acc.name,
                "currency": acc.currency,
                "opening_balance_minor": acc.opening_balance_minor,
                "opening_balance_at": acc.opening_balance_at_utc,
                "archived_at": None,
                "updated_at": ts_exported,
                "deleted_at": None,
            }
        )

    # 4. Assign UUIDv7s to strict 2-level categories (roots first, then children).
    root_id_by_name: dict[str, str] = {}
    child_id_by_pair: dict[tuple[str, str], str] = {}
    categories_json: list[dict[str, Any]] = []

    for parent_name in sorted(cat_tree.roots.keys()):
        kind, color, icon = cat_tree.roots[parent_name]
        cid = id_gen.next_id()
        root_id_by_name[parent_name] = cid
        categories_json.append(
            {
                "id": cid,
                "parent_id": None,
                "name": parent_name,
                "kind": kind,
                "color": color,
                "icon": icon,
                "updated_at": ts_exported,
                "deleted_at": None,
            }
        )

    for parent_name, child_name in sorted(cat_tree.children.keys()):
        kind, color, icon = cat_tree.children[(parent_name, child_name)]
        cid = id_gen.next_id()
        child_id_by_pair[(parent_name, child_name)] = cid
        categories_json.append(
            {
                "id": cid,
                "parent_id": root_id_by_name[parent_name],
                "name": child_name,
                "kind": kind,
                "color": color,
                "icon": icon,
                "updated_at": ts_exported,
                "deleted_at": None,
            }
        )

    # 5. Pair transfers across accounts.
    transfer_group_by_row = _pair_transfers(merged_accounts, id_gen)

    # 6. Collect all transactions in deterministic chronological order so monotonic UUIDv7s
    # preserve intra-minute execution sequence when sorted by (occurred_at ASC, id ASC).
    ordered_rows: list[tuple[str, str, int, _MergedAccount, RawTransactionRow]] = []
    for acc in merged_accounts:
        for seq_idx, row in enumerate(acc.rows):
            ordered_rows.append((row.occurred_at_utc, acc.name, seq_idx, acc, row))
    ordered_rows.sort(key=lambda item: (item[0], item[1], item[2]))

    tx_id_gen = UuidV7Generator()
    transactions_json: list[dict[str, Any]] = []
    for _, _, _, acc, row in ordered_rows:
        account_id = account_id_by_name[acc.name]
        category_id: str | None = None
        transfer_group_id: str | None = None

        if row.tx_type in ("transfer_out", "transfer_in"):
            transfer_group_id = transfer_group_by_row[id(row)]
            category_id = None
        else:
            pair = (row.parent_category, row.category)
            spec = cat_tree.mapping.get(pair)
            if spec is None:
                raise MigrationError(
                    f"Unmapped category pair (parent={row.parent_category!r}, "
                    f"category={row.category!r}); run extract-categories and map all pairs",
                    code="unmapped_category",
                    file_path=row.file_path,
                    sheet=row.sheet_name,
                    row=row.row_num,
                )
            if spec.kind != "both" and spec.kind != row.tx_type:
                raise MigrationError(
                    f"Transaction type {row.tx_type!r} is incompatible with mapped category "
                    f"{spec.parent!r}"
                    + (f" -> {spec.child!r}" if spec.child else "")
                    + f" (kind={spec.kind!r})",
                    code="category_kind_mismatch",
                    file_path=row.file_path,
                    sheet=row.sheet_name,
                    row=row.row_num,
                )
            if spec.child is None:
                category_id = root_id_by_name[spec.parent]
            else:
                category_id = child_id_by_pair[(spec.parent, spec.child)]

        # Anchor transaction UUIDv7 timestamp to occurred_at ms (monotonic for same-minute txs).
        assert row.occurred_at_dt is not None
        tx_ts_ms = _dt_to_epoch_ms(row.occurred_at_dt)
        tx_id = tx_id_gen.next_id(ts_ms=tx_ts_ms)

        transactions_json.append(
            {
                "id": tx_id,
                "account_id": account_id,
                "category_id": category_id,
                "type": row.tx_type,
                "amount_minor": row.amount_minor,
                "occurred_at": row.occurred_at_utc,
                "note": row.note,
                "tags": sorted(set(row.tags)),
                "transfer_group_id": transfer_group_id,
                "status": "confirmed",
                "origin": "migration",
                "updated_at": ts_exported,
                "deleted_at": None,
            }
        )

    # 7. Deterministic sorting strictly matching contracts/snapshot-v1.md § 3.
    accounts_json.sort(key=lambda a: a["id"])
    categories_json.sort(key=lambda c: (c["parent_id"] is not None, c["parent_id"] or "", c["id"]))
    transactions_json.sort(key=lambda t: (t["occurred_at"], t["id"]))

    snapshot: dict[str, Any] = {
        "schema_version": 1,
        "exported_at": ts_exported,
        "source": "mk_to_runecash",
        "accounts": accounts_json,
        "categories": categories_json,
        "transactions": transactions_json,
    }

    # 8. Strict full-contract validation and final balance cross-check before returning.
    computed_balances = validate_snapshot_v1(snapshot, require_migration_rules=True)
    for aid, expected in expected_closing_by_id.items():
        if computed_balances[aid] != expected:
            raise MigrationError(
                f"Final snapshot balance check failed for account {aid}: "
                f"computed {computed_balances[aid]}, expected {expected}",
                code="balance_mismatch",
            )

    return ConversionResult(
        snapshot=snapshot,
        accounts_count=len(accounts_json),
        categories_count=len(categories_json),
        transactions_count=len(transactions_json),
        deduplicated_rows_count=total_deduped,
    )


def _dt_to_epoch_ms(dt: datetime) -> int:
    epoch = datetime(1970, 1, 1, tzinfo=dt.tzinfo)
    delta = dt - epoch
    return (delta.days * 86_400 + delta.seconds) * 1000 + (delta.microseconds // 1000)


def write_json_atomic(data: dict[str, Any], out_path: Path) -> None:
    """Write formatted UTF-8 JSON atomically so failures never leave a partial output file."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".mk_tmp_", suffix=".json", dir=out_path.parent)
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, out_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
