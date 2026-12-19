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
    end_of_local_day_utc,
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


def _row_transition_key(row: RawTransactionRow) -> tuple[Any, ...]:
    """Time, amount and exact balance transition, excluding editable descriptive fields."""
    return (
        row.occurred_at_utc,
        row.tx_type,
        row.amount_minor,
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


def _verify_empty_sheet_checkpoint(
    account_name: str,
    empty_seg: ParsedSheet,
    *,
    merged_opening: int,
    merged_closing: int,
    merged_rows: list[RawTransactionRow],
) -> None:
    """Verify an empty worksheet's balance agrees with the merged ledger history.

    Empty (zero-row) worksheets act as balance checkpoints: a later export that
    reports a different balance than the merged history exposes a missing
    intervening export, and an empty sheet overlapping merged transactions
    exposes contradictory inputs.
    """
    bal = empty_seg.opening_balance_minor
    row_ref = empty_seg.closing_balance_row or 1
    p_start = empty_seg.opening_balance_at_utc
    p_end = empty_seg.period_end_utc

    if not merged_rows:
        return

    first_tx_ts = merged_rows[0].occurred_at_utc
    last_tx_ts = merged_rows[-1].occurred_at_utc

    if p_start is not None and p_start > last_tx_ts:
        if bal != merged_closing:
            raise MigrationError(
                f"Empty worksheet balance mismatch for account {account_name!r}: "
                f"merged history ends at {merged_closing}, but a later empty export "
                f"reports {bal} (an intervening export is probably missing)",
                code="balance_mismatch",
                file_path=empty_seg.file_path,
                sheet=empty_seg.sheet_name,
                row=row_ref,
            )
        return

    if p_end is not None and p_end < first_tx_ts:
        if bal != merged_opening:
            raise MigrationError(
                f"Empty worksheet balance mismatch for account {account_name!r}: "
                f"an earlier empty export reports {bal}, but merged history opens at "
                f"{merged_opening} (an intervening export is probably missing)",
                code="balance_mismatch",
                file_path=empty_seg.file_path,
                sheet=empty_seg.sheet_name,
                row=row_ref,
            )
        return

    if p_start is not None and p_end is not None:
        in_period = [r for r in merged_rows if p_start <= r.occurred_at_utc <= p_end]
        if in_period:
            raise MigrationError(
                f"Empty worksheet for account {account_name!r} claims zero transactions "
                f"during {p_start}..{p_end}, but another export has {len(in_period)} "
                "transaction(s) in that period",
                code="overlap_conflict",
                file_path=empty_seg.file_path,
                sheet=empty_seg.sheet_name,
                row=row_ref,
            )
        expected_bal = merged_opening
        for r in merged_rows:
            if r.occurred_at_utc < p_start:
                expected_bal = r.computed_balance_minor
            else:
                break
        if bal != expected_bal:
            raise MigrationError(
                f"Empty worksheet balance mismatch for account {account_name!r}: "
                f"ledger balance before {p_start} is {expected_bal}, empty export reports {bal}",
                code="balance_mismatch",
                file_path=empty_seg.file_path,
                sheet=empty_seg.sheet_name,
                row=row_ref,
            )
        return

    if bal not in (merged_opening, merged_closing):
        raise MigrationError(
            f"Empty worksheet balance mismatch for account {account_name!r}: empty export "
            f"reports {bal}, matching neither merged opening ({merged_opening}) nor "
            f"merged closing ({merged_closing})",
            code="balance_mismatch",
            file_path=empty_seg.file_path,
            sheet=empty_seg.sheet_name,
            row=row_ref,
        )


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

    def _row_financial_key(r: RawTransactionRow) -> tuple[Any, ...]:
        """Financial + descriptive identity excluding category, used to detect category edits."""
        return (
            r.occurred_at_utc,
            r.tx_type,
            r.amount_minor,
            r.note or "",
            tuple(r.tags),
            r.prev_balance_minor,
            r.computed_balance_minor,
        )

    def _row_core_key(r: RawTransactionRow) -> tuple[Any, ...]:
        """Financial + category identity excluding note/tags, used to detect note/tag edits."""
        return (
            r.occurred_at_utc,
            r.tx_type,
            r.amount_minor,
            r.parent_category,
            r.category,
            r.prev_balance_minor,
            r.computed_balance_minor,
        )

    def _row_day_bounds(r: RawTransactionRow) -> tuple[str, str]:
        assert r.occurred_at_dt is not None
        local_day = r.occurred_at_dt.astimezone(tz).date()
        return start_of_local_day_utc(local_day, tz), end_of_local_day_utc(local_day, tz)

    def _has_edited_overlap(
        seg_rows: list[RawTransactionRow],
        cur_rows: list[RawTransactionRow],
        cur_core_keys: set[tuple[Any, ...]],
        cur_fin_seq: list[tuple[Any, ...]],
    ) -> bool:
        """Detect edited re-exports (note/tag edits or category edits) without
        false-positiving on genuinely distinct same-minute operations."""
        if any(_row_core_key(r) in cur_core_keys for r in seg_rows):
            return True
        seg_fin_seq = [_row_financial_key(r) for r in seg_rows]
        if len(seg_fin_seq) >= 2 and _is_contiguous_subsequence(seg_fin_seq, cur_fin_seq):
            return True
        if len(cur_fin_seq) >= 2 and _is_contiguous_subsequence(cur_fin_seq, seg_fin_seq):
            return True
        # Also detect partial boundary overlaps (length >= 2) where categories were edited
        # on all shared rows (notes/tags still matching) while both exports have unique rows.
        max_k = min(len(cur_fin_seq), len(seg_fin_seq))
        return any(
            cur_fin_seq[-k:] == seg_fin_seq[:k] or seg_fin_seq[-k:] == cur_fin_seq[:k]
            for k in range(2, max_k + 1)
        )

    def _can_concat_after(
        seg: ParsedSheet,
        cur_rows: list[RawTransactionRow],
        cur_closing: int,
        cur_period_end: str | None,
        cur_core_keys: set[tuple[Any, ...]],
        cur_fin_seq: list[tuple[Any, ...]],
    ) -> str | None:
        """Return None if `seg` can validly append after `cur_rows` with zero overlap,
        or a diagnostic error code/reason."""
        if seg.rows[0].occurred_at_utc < cur_rows[-1].occurred_at_utc:
            return "overlap_conflict"
        if _has_edited_overlap(seg.rows, cur_rows, cur_core_keys, cur_fin_seq):
            return "overlap_conflict"
        last_day_start, _ = _row_day_bounds(cur_rows[-1])
        if seg.opening_balance_at_utc is not None and seg.opening_balance_at_utc < last_day_start:
            return "overlap_conflict"
        _, next_day_end = _row_day_bounds(seg.rows[0])
        if cur_period_end is not None and cur_period_end > next_day_end:
            return "overlap_conflict"
        if cur_closing != seg.opening_balance_minor:
            return "balance_mismatch"
        return None

    def _can_concat_before(
        seg: ParsedSheet,
        cur_rows: list[RawTransactionRow],
        cur_opening: int,
        cur_period_start: str | None,
        cur_core_keys: set[tuple[Any, ...]],
        cur_fin_seq: list[tuple[Any, ...]],
    ) -> str | None:
        """Return None if `seg` can validly prepend before `cur_rows` with zero overlap,
        or a diagnostic error code/reason."""
        if seg.rows[-1].occurred_at_utc > cur_rows[0].occurred_at_utc:
            return "overlap_conflict"
        if _has_edited_overlap(seg.rows, cur_rows, cur_core_keys, cur_fin_seq):
            return "overlap_conflict"
        _, first_day_end = _row_day_bounds(cur_rows[0])
        if seg.period_end_utc is not None and seg.period_end_utc > first_day_end:
            return "overlap_conflict"
        prev_day_start, _ = _row_day_bounds(seg.rows[-1])
        if cur_period_start is not None and cur_period_start < prev_day_start:
            return "overlap_conflict"
        if seg.closing_balance_minor != cur_opening:
            return "balance_mismatch"
        return None

    # Two exports declaring exactly the same period with identical financial
    # transitions but different descriptive fields are ambiguous: they may be an
    # edited re-export or distinct same-minute operations. There is no stable
    # source-row identity to choose between those interpretations, so reject the
    # input instead of duplicating both versions.
    for left_idx, left in enumerate(non_empty):
        for right in non_empty[left_idx + 1 :]:
            if (
                left.opening_balance_at_utc is None
                or left.period_end_utc is None
                or left.opening_balance_at_utc != right.opening_balance_at_utc
                or left.period_end_utc != right.period_end_utc
            ):
                continue
            left_transitions = [_row_transition_key(r) for r in left.rows]
            if left_transitions != [_row_transition_key(r) for r in right.rows]:
                continue
            if [_row_dedupe_key(r) for r in left.rows] == [
                _row_dedupe_key(r) for r in right.rows
            ]:
                continue
            raise MigrationError(
                f"Ambiguous same-period exports for account {account_name!r}: "
                f"both declare {left.opening_balance_at_utc}..{left.period_end_utc} "
                "with identical time/amount/balance transitions, but different "
                "categories, notes or tags; cannot determine whether rows are edits "
                "or distinct operations",
                code="overlap_conflict",
                file_path=right.file_path,
                sheet=right.sheet_name,
                row=right.rows[0].row_num,
            )

    first = non_empty[0]
    merged_rows: list[RawTransactionRow] = list(first.rows)
    merged_keys: list[tuple[Any, ...]] = [_row_dedupe_key(r) for r in merged_rows]
    merged_core_keys: set[tuple[Any, ...]] = {_row_core_key(r) for r in merged_rows}
    merged_fin_seq: list[tuple[Any, ...]] = [_row_financial_key(r) for r in merged_rows]
    merged_opening = first.opening_balance_minor
    merged_closing = first.closing_balance_minor
    # Tie opening_balance_at strictly to the segment that defines the start of merged_rows.
    merged_opening_at_utc = first.opening_balance_at_utc
    merged_period_end_utc = first.period_end_utc
    deduped_count = 0

    def _update_period_end(seg: ParsedSheet) -> None:
        nonlocal merged_period_end_utc
        if seg.period_end_utc is not None and (
            merged_period_end_utc is None or seg.period_end_utc > merged_period_end_utc
        ):
            merged_period_end_utc = seg.period_end_utc

    pending = list(non_empty[1:])
    while pending:
        progressed = False
        next_pending: list[ParsedSheet] = []
        for seg in pending:
            seg_keys = [_row_dedupe_key(r) for r in seg.rows]

            # Case 1a: Segment is completely contained in already-merged history.
            if _is_contiguous_subsequence(seg_keys, merged_keys):
                deduped_count += len(seg.rows)
                if (
                    merged_keys[: len(seg_keys)] == seg_keys
                    and seg.opening_balance_at_utc is not None
                    and (
                        merged_opening_at_utc is None
                        or seg.opening_balance_at_utc < merged_opening_at_utc
                    )
                ):
                    merged_opening_at_utc = seg.opening_balance_at_utc
                _update_period_end(seg)
                progressed = True
                continue

            # Case 1b: Already-merged history is completely contained in segment.
            if _is_contiguous_subsequence(merged_keys, seg_keys):
                deduped_count += len(merged_rows)
                starts_same_row = seg_keys[: len(merged_keys)] == merged_keys
                merged_rows = list(seg.rows)
                merged_keys = list(seg_keys)
                merged_core_keys = {_row_core_key(r) for r in merged_rows}
                merged_fin_seq = [_row_financial_key(r) for r in merged_rows]
                merged_opening = seg.opening_balance_minor
                merged_closing = seg.closing_balance_minor
                if not starts_same_row or (
                    seg.opening_balance_at_utc is not None
                    and (
                        merged_opening_at_utc is None
                        or seg.opening_balance_at_utc < merged_opening_at_utc
                    )
                ):
                    merged_opening_at_utc = seg.opening_balance_at_utc
                _update_period_end(seg)
                progressed = True
                continue

            # Case 2a: Suffix of merged matches prefix of seg (append).
            max_overlap = min(len(merged_keys), len(seg_keys))
            suffix_overlap = 0
            for k in range(max_overlap, 0, -1):
                if merged_keys[-k:] == seg_keys[:k]:
                    suffix_overlap = k
                    break

            # Case 2b: Prefix of merged matches suffix of seg (prepend, e.g. mid-minute split).
            prefix_overlap = 0
            for k in range(max_overlap, 0, -1):
                if seg_keys[-k:] == merged_keys[:k]:
                    prefix_overlap = k
                    break

            if suffix_overlap > 0 and suffix_overlap >= prefix_overlap:
                deduped_count += suffix_overlap
                new_rows = seg.rows[suffix_overlap:]
                merged_rows.extend(new_rows)
                merged_keys.extend(seg_keys[suffix_overlap:])
                merged_core_keys.update(_row_core_key(r) for r in new_rows)
                merged_fin_seq.extend(_row_financial_key(r) for r in new_rows)
                merged_closing = seg.closing_balance_minor
                _update_period_end(seg)
                progressed = True
                continue

            if prefix_overlap > 0:
                deduped_count += prefix_overlap
                new_rows = seg.rows[:-prefix_overlap]
                merged_rows = [*new_rows, *merged_rows]
                merged_keys = [*seg_keys[:-prefix_overlap], *merged_keys]
                merged_core_keys.update(_row_core_key(r) for r in new_rows)
                merged_fin_seq = [*(_row_financial_key(r) for r in new_rows), *merged_fin_seq]
                merged_opening = seg.opening_balance_minor
                merged_opening_at_utc = seg.opening_balance_at_utc
                _update_period_end(seg)
                progressed = True
                continue

            # Case 3a: Zero-overlap adjacent append.
            if (
                _can_concat_after(
                    seg,
                    merged_rows,
                    merged_closing,
                    merged_period_end_utc,
                    merged_core_keys,
                    merged_fin_seq,
                )
                is None
            ):
                merged_rows.extend(seg.rows)
                merged_keys.extend(seg_keys)
                merged_core_keys.update(_row_core_key(r) for r in seg.rows)
                merged_fin_seq.extend(_row_financial_key(r) for r in seg.rows)
                merged_closing = seg.closing_balance_minor
                _update_period_end(seg)
                progressed = True
                continue

            # Case 3b: Zero-overlap adjacent prepend (e.g. shorter earlier mid-minute split).
            if (
                _can_concat_before(
                    seg,
                    merged_rows,
                    merged_opening,
                    merged_opening_at_utc,
                    merged_core_keys,
                    merged_fin_seq,
                )
                is None
            ):
                merged_rows = [*seg.rows, *merged_rows]
                merged_keys = [*seg_keys, *merged_keys]
                merged_core_keys.update(_row_core_key(r) for r in seg.rows)
                merged_fin_seq = [*(_row_financial_key(r) for r in seg.rows), *merged_fin_seq]
                merged_opening = seg.opening_balance_minor
                merged_opening_at_utc = seg.opening_balance_at_utc
                _update_period_end(seg)
                progressed = True
                continue

            next_pending.append(seg)

        if not progressed:
            seg = next_pending[0]
            after_err = _can_concat_after(
                seg,
                merged_rows,
                merged_closing,
                merged_period_end_utc,
                merged_core_keys,
                merged_fin_seq,
            )
            before_err = _can_concat_before(
                seg,
                merged_rows,
                merged_opening,
                merged_opening_at_utc,
                merged_core_keys,
                merged_fin_seq,
            )
            if after_err == "overlap_conflict" and before_err == "overlap_conflict":
                raise MigrationError(
                    f"Conflicting overlapping exports for account {account_name!r}: "
                    f"periods/timestamps overlap (merged spans {merged_rows[0].occurred_at_utc}.."
                    f"{merged_rows[-1].occurred_at_utc}, next spans {seg.rows[0].occurred_at_utc}.."
                    f"{seg.rows[-1].occurred_at_utc}) with no matching transaction sequence "
                    "(for example, a row note or amount was edited between exports)",
                    code="overlap_conflict",
                    file_path=seg.file_path,
                    sheet=seg.sheet_name,
                    row=seg.rows[0].row_num,
                )
            raise MigrationError(
                f"Balance discontinuity when merging multi-file sheets for account "
                f"{account_name!r}: merged balance range is {merged_opening}..{merged_closing}, "
                f"next file spans {seg.opening_balance_minor}..{seg.closing_balance_minor} "
                "with no matching overlap",
                code="balance_mismatch",
                file_path=seg.file_path,
                sheet=seg.sheet_name,
                row=seg.rows[0].row_num,
            )
        pending = next_pending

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

    # Empty worksheets for this account are balance checkpoints, not noise: a later
    # empty export disagreeing with the merged balance means an export is missing.
    for empty_seg in [s for s in ordered if not s.rows]:
        _verify_empty_sheet_checkpoint(
            account_name,
            empty_seg,
            merged_opening=merged_opening,
            merged_closing=merged_closing,
            merged_rows=merged_rows,
        )

    earliest_dt = merged_rows[0].occurred_at_dt
    assert earliest_dt is not None
    earliest_day_start = start_of_local_day_utc(earliest_dt.astimezone(tz).date(), tz)
    if (
        merged_opening_at_utc is not None
        and merged_opening_at_utc <= merged_rows[0].occurred_at_utc
    ):
        opening_at = merged_opening_at_utc
    else:
        opening_at = earliest_day_start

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


def _solve_unique_max_matching(
    edges_by_out: list[list[tuple[int, int]]],
    signature_fn: Any,
) -> list[list[int]]:
    """Find maximum-weight perfect bipartite matching(s), returning up to 2 distinct solutions.

    Each entry in `edges_by_out[i]` is `(in_idx, weight)` sorted descending by weight.
    Two returned solutions with equal weight and distinct canonical signatures prove
    the pairing is ambiguous (identical duplicate legs between the same accounts
    collapse to the same signature).
    """
    n = len(edges_by_out)
    # Branch on the most constrained transfer_out rows first for fast pruning.
    order = sorted(range(n), key=lambda i: (len(edges_by_out[i]), i))
    max_edge_by_pos = [max((w for _, w in edges_by_out[out_idx]), default=-1) for out_idx in order]
    suffix_upper = [0] * (n + 1)
    for pos in range(n - 1, -1, -1):
        suffix_upper[pos] = suffix_upper[pos + 1] + max(max_edge_by_pos[pos], 0)

    best_weight = -1
    best_solutions: list[list[int]] = []
    best_signatures: set[tuple[Any, ...]] = set()
    used_in = [False] * n
    current = [-1] * n

    def backtrack(pos: int, weight: int) -> None:
        nonlocal best_weight, best_solutions, best_signatures
        if pos == n:
            sig = signature_fn(current)
            if weight > best_weight:
                best_weight = weight
                best_solutions = [list(current)]
                best_signatures = {sig}
            elif weight == best_weight and sig not in best_signatures and len(best_solutions) < 2:
                best_solutions.append(list(current))
                best_signatures.add(sig)
            return

        if weight + suffix_upper[pos] < best_weight:
            return
        if len(best_solutions) >= 2 and weight + suffix_upper[pos] <= best_weight:
            return

        out_idx = order[pos]
        for in_idx, edge_w in edges_by_out[out_idx]:
            if used_in[in_idx]:
                continue
            used_in[in_idx] = True
            current[out_idx] = in_idx
            backtrack(pos + 1, weight + edge_w)
            used_in[in_idx] = False
            current[out_idx] = -1

    backtrack(0, 0)
    return best_solutions


def _pair_transfers(
    merged_accounts: list[_MergedAccount],
    id_gen: UuidV7Generator,
) -> dict[int, str]:
    """Pair every transfer_out with its matching transfer_in jointly per timestamp.

    Explicitly named counterparty accounts are hard constraints (mismatched names
    can never pair), same-currency fee transfers are allowed on explicitly
    confirmed links, and ambiguous equal-weight pairings abort instead of
    guessing by account iteration order.
    """
    outs_by_ts: dict[str, list[tuple[_MergedAccount, RawTransactionRow]]] = {}
    ins_by_ts: dict[str, list[tuple[_MergedAccount, RawTransactionRow]]] = {}

    for acc in merged_accounts:
        for row in acc.rows:
            if row.tx_type == "transfer_out":
                outs_by_ts.setdefault(row.occurred_at_utc, []).append((acc, row))
            elif row.tx_type == "transfer_in":
                ins_by_ts.setdefault(row.occurred_at_utc, []).append((acc, row))

    pair_ids: dict[int, str] = {}
    for ts in sorted(set(outs_by_ts) | set(ins_by_ts)):
        bucket_outs = outs_by_ts.get(ts, [])
        bucket_ins = ins_by_ts.get(ts, [])
        if len(bucket_outs) != len(bucket_ins):
            unmatched = (
                bucket_outs[0][1] if len(bucket_outs) > len(bucket_ins) else bucket_ins[0][1]
            )
            raise MigrationError(
                f"Unbalanced transfer legs at {ts}: "
                f"{len(bucket_outs)} transfer_out vs {len(bucket_ins)} transfer_in",
                code="invalid_transfer",
                file_path=unmatched.file_path,
                sheet=unmatched.sheet_name,
                row=unmatched.row_num,
            )

        edges_by_out: list[list[tuple[int, int]]] = []
        for out_acc, out_row in bucket_outs:
            edges: list[tuple[int, int]] = []
            for in_idx, (in_acc, in_row) in enumerate(bucket_ins):
                if in_acc.name == out_acc.name:
                    continue
                # Hard constraints for explicitly named counterparty accounts.
                if out_row.transfer_account and out_row.transfer_account != in_acc.name:
                    continue
                if in_row.transfer_account and in_row.transfer_account != out_acc.name:
                    continue

                same_cur = in_acc.currency == out_acc.currency
                explicit_link = (out_row.transfer_account == in_acc.name) or (
                    in_row.transfer_account == out_acc.name
                )
                # Same-currency transfers with differing amounts (e.g. a fee deducted)
                # are allowed only when counterparty accounts explicitly confirm the link.
                if same_cur and in_row.amount_minor != out_row.amount_minor and not explicit_link:
                    continue

                score = 0
                if out_row.transfer_account == in_acc.name:
                    score += 8
                if in_row.transfer_account == out_acc.name:
                    score += 8
                if same_cur and in_row.amount_minor == out_row.amount_minor:
                    score += 4
                if out_row.note is not None and out_row.note == in_row.note:
                    score += 2
                edges.append((in_idx, score))

            edges.sort(key=lambda item: (-item[1], item[0]))
            edges_by_out.append(edges)

        def _matching_signature(
            assignment: list[int],
            outs: list[tuple[_MergedAccount, RawTransactionRow]] = bucket_outs,
            ins: list[tuple[_MergedAccount, RawTransactionRow]] = bucket_ins,
        ) -> tuple[Any, ...]:
            return tuple(
                sorted(
                    (
                        outs[o_i][0].name,
                        outs[o_i][1].amount_minor,
                        outs[o_i][1].note or "",
                        ins[i_i][0].name,
                        ins[i_i][1].amount_minor,
                        ins[i_i][1].note or "",
                    )
                    for o_i, i_i in enumerate(assignment)
                )
            )

        solutions = _solve_unique_max_matching(edges_by_out, _matching_signature)
        if not solutions:
            first_out = bucket_outs[0][1]
            raise MigrationError(
                f"Could not pair transfer legs at {ts} without violating distinct-account, "
                "counterparty, or currency/amount constraints",
                code="invalid_transfer",
                file_path=first_out.file_path,
                sheet=first_out.sheet_name,
                row=first_out.row_num,
            )

        if len(solutions) > 1:
            first_out = bucket_outs[0][1]
            raise MigrationError(
                f"Ambiguous transfer pairing at {ts}: multiple distinct equal-score pairings "
                "exist; populate the 'Transfer Account' column or distinct notes to disambiguate",
                code="invalid_transfer",
                file_path=first_out.file_path,
                sheet=first_out.sheet_name,
                row=first_out.row_num,
            )

        chosen = solutions[0]
        for out_idx, in_idx in enumerate(chosen):
            _, out_row = bucket_outs[out_idx]
            _, matched_in = bucket_ins[in_idx]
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
