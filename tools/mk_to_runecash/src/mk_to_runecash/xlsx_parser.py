"""MISA Money Keeper .xlsx parser with exact XML decimal extraction.

Reads raw numeric `<v>` text directly from the `.xlsx` worksheet XML so that
monetary values never pass through IEEE 754 `float`.
"""

from __future__ import annotations

import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import openpyxl
from openpyxl.utils.exceptions import InvalidFileException

from mk_to_runecash.errors import MigrationError
from mk_to_runecash.money import (
    CURRENCY_RE,
    decimal_to_minor,
    parse_decimal_amount,
    validate_currency,
)
from mk_to_runecash.timestamps import (
    end_of_local_day_utc,
    format_utc_ms,
    parse_mk_date,
    parse_mk_datetime,
    start_of_local_day_utc,
)

_MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_HEADER_ALIASES: dict[str, set[str]] = {
    "date": {"date", "ngày", "ngay", "дата", "date/time", "datetime", "date time"},
    "time": {"time", "giờ", "gio", "время"},
    "type": {
        "type",
        "transaction type",
        "tx type",
        "loại giao dịch",
        "loai giao dich",
        "loại",
        "тип",
        "тип операции",
    },
    "parent_category": {
        "parent category",
        "parent",
        "hạng mục cha",
        "hang muc cha",
        "родительская категория",
    },
    "category": {"category", "hạng mục", "hang muc", "категория"},
    "amount": {"amount", "số tiền", "so tien", "сумма"},
    "income": {"income", "thu", "доход", "приход"},
    "expense": {"expense", "chi", "расход"},
    "balance": {
        "balance",
        "running balance",
        "balance after",
        "số dư",
        "so du",
        "остаток",
        "баланс",
    },
    "note": {
        "note",
        "notes",
        "description",
        "memo",
        "diễn giải",
        "dien giai",
        "ghi chú",
        "ghi chu",
        "комментарий",
        "примечание",
        "описание",
    },
    "currency": {"currency", "loại tiền", "loai tien", "đơn vị tiền tệ", "валюта"},
    "transfer_account": {
        "transfer account",
        "counterparty",
        "related account",
        "to/from account",
        "tài khoản đối ứng",
        "счёт контрагента",
        "счет контрагента",
    },
    "tags": {"tags", "tag", "thẻ", "теги"},
}

_SUMMARY_ALIASES: dict[str, set[str]] = {
    "account": {"account", "account name", "wallet", "tài khoản", "tai khoan", "счёт", "счет"},
    "currency": {"currency", "loại tiền", "loai tien", "đơn vị tiền tệ", "валюта"},
    "period": {"period", "date range", "thời gian", "период"},
    "opening_balance": {
        "opening balance",
        "initial balance",
        "số dư đầu kỳ",
        "so du dau ky",
        "начальный остаток",
    },
    "total_income": {"total income", "tổng thu", "tong thu", "всего доходов"},
    "total_expense": {"total expense", "tổng chi", "tong chi", "всего расходов"},
    "closing_balance": {
        "closing balance",
        "ending balance",
        "số dư cuối kỳ",
        "so du cuoi ky",
        "конечный остаток",
    },
}

_TX_TYPE_ALIASES: dict[str, str] = {
    # Expense
    "expense": "expense",
    "chi": "expense",
    "chi tiền": "expense",
    "chi tiêu": "expense",
    "расход": "expense",
    # Income
    "income": "income",
    "thu": "income",
    "thu tiền": "income",
    "доход": "income",
    "приход": "income",
    # Transfer out
    "transfer out": "transfer_out",
    "transfer_out": "transfer_out",
    "transfer-out": "transfer_out",
    "chuyển khoản đi": "transfer_out",
    "chuyển đi": "transfer_out",
    "перевод (исходящий)": "transfer_out",
    "исходящий перевод": "transfer_out",
    # Transfer in
    "transfer in": "transfer_in",
    "transfer_in": "transfer_in",
    "transfer-in": "transfer_in",
    "chuyển khoản đến": "transfer_in",
    "chuyển đến": "transfer_in",
    "перевод (входящий)": "transfer_in",
    "входящий перевод": "transfer_in",
}

_FOOTER_PREFIXES = (
    "total",
    "tổng",
    "итого",
    "exported",
    "generated",
    "misa",
    "money keeper",
    "opening balance",
    "closing balance",
    "số dư",
    "начальный остаток",
    "конечный остаток",
    "page ",
    "---",
)

_PAREN_CURRENCY_RE = re.compile(r"[\(\[]([A-Z]{3})[\)\]]")
_TRAILING_CURRENCY_RE = re.compile(r"(?:^|\s)([A-Z]{3})$")
_PERIOD_DATE_RE = re.compile(r"(\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})")


@dataclass
class RawTransactionRow:
    file_path: Path
    sheet_name: str
    row_num: int
    occurred_at_utc: str
    occurred_at_dt: datetime | None
    tx_type: str
    parent_category: str
    category: str
    amount_minor: int
    running_balance_minor: int | None
    note: str | None
    tags: list[str] = field(default_factory=list)
    transfer_account: str | None = None
    prev_balance_minor: int = 0
    computed_balance_minor: int = 0


@dataclass
class ParsedSheet:
    file_path: Path
    sheet_name: str
    account_name: str
    currency: str
    opening_balance_minor: int
    closing_balance_minor: int
    closing_balance_row: int | None
    total_income_minor: int | None
    total_income_row: int | None
    total_expense_minor: int | None
    total_expense_row: int | None
    opening_balance_at_utc: str | None
    rows: list[RawTransactionRow]  # Ordered chronologically (oldest first)
    period_end_utc: str | None = None


def _normalize_label(val: object) -> str:
    if not isinstance(val, str):
        return ""
    return " ".join(val.strip().rstrip(":").lower().split())


MAX_XML_BYTES = 64 * 1024 * 1024


def _read_zip_member(zf: zipfile.ZipFile, member: str, xlsx_path: Path) -> bytes:
    """Read a ZIP member with an explicit uncompressed-size cap (zip-bomb guard)."""
    info = zf.getinfo(member)
    if info.file_size > MAX_XML_BYTES:
        raise MigrationError(
            f"Workbook XML part {member!r} exceeds {MAX_XML_BYTES} uncompressed bytes",
            code="invalid_workbook",
            file_path=xlsx_path,
        )
    return zf.read(member)


def _extract_raw_numeric_cells(xlsx_path: Path) -> dict[str, dict[str, str]]:
    """Extract raw `<v>` text for numeric XML cells keyed by sheet name and coordinate.

    Prevents openpyxl's internal `float()` conversion from ever touching amounts.
    """
    result: dict[str, dict[str, str]] = {}
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        wb_xml = ET.fromstring(_read_zip_member(zf, "xl/workbook.xml", xlsx_path))
        rels_xml = ET.fromstring(_read_zip_member(zf, "xl/_rels/workbook.xml.rels", xlsx_path))

        rel_targets: dict[str, str] = {}
        for rel in rels_xml.findall(f"{{{_PKG_REL_NS}}}Relationship"):
            rid = rel.attrib.get("Id")
            target = rel.attrib.get("Target")
            if rid and target:
                # Some producers write relationship targets with Windows separators.
                target = target.replace("\\", "/")
                if target.startswith("/"):
                    rel_targets[rid] = target.lstrip("/")
                else:
                    rel_targets[rid] = posixpath.normpath(posixpath.join("xl", target))

        sheets_el = wb_xml.find(f"{{{_MAIN_NS}}}sheets")
        if sheets_el is None:
            return result

        for sheet_el in sheets_el.findall(f"{{{_MAIN_NS}}}sheet"):
            name = sheet_el.attrib.get("name")
            rid = sheet_el.attrib.get(f"{{{_REL_NS}}}id")
            if not name or not rid or rid not in rel_targets:
                continue
            target_path = rel_targets[rid]
            if target_path not in zf.namelist():
                continue

            coords: dict[str, str] = {}
            ws_xml = ET.fromstring(_read_zip_member(zf, target_path, xlsx_path))
            for c_el in ws_xml.iter(f"{{{_MAIN_NS}}}c"):
                cell_type = c_el.attrib.get("t")
                # Numeric cells have no `t` attribute or `t="n"`.
                if cell_type not in (None, "n"):
                    continue
                coord = c_el.attrib.get("r")
                v_el = c_el.find(f"{{{_MAIN_NS}}}v")
                if coord and v_el is not None and v_el.text is not None:
                    coords[coord] = v_el.text.strip()
            result[name] = coords
    return result


@dataclass(frozen=True)
class _CellMoney:
    value: Any
    from_excel_numeric_xml: bool = False


def _raw_money_value(cell: Any, raw_nums: dict[str, str]) -> _CellMoney:
    if cell.coordinate in raw_nums:
        return _CellMoney(raw_nums[cell.coordinate], from_excel_numeric_xml=True)
    return _CellMoney(cell.value, from_excel_numeric_xml=False)


def _find_summary_key(text: str) -> str | None:
    norm = _normalize_label(text)
    for key, aliases in _SUMMARY_ALIASES.items():
        if norm in aliases:
            return key
    return None


def _parse_inline_kv(cell_val: object) -> tuple[str, str] | None:
    if not isinstance(cell_val, str) or ":" not in cell_val:
        return None
    left, right = cell_val.split(":", 1)
    key = _find_summary_key(left)
    if key is not None and right.strip():
        return key, right.strip()
    return None


def _detect_stacked_summary_row(
    ws: Any,
    row_num: int,
    max_col: int,
    row_set: set[int],
) -> list[tuple[int, str]] | None:
    """Return `(0-based col_idx, summary_key)` pairs if `row_num` is a stacked summary
    header whose values sit directly underneath in `row_num + 1`, else `None`."""
    if (row_num + 1) not in row_set:
        return None
    row_cells = [ws.cell(row=row_num, column=c) for c in range(1, max_col + 1)]
    label_cols: list[tuple[int, str]] = []
    for idx, cell in enumerate(row_cells):
        if isinstance(cell.value, str):
            k = _find_summary_key(cell.value)
            if k is not None:
                label_cols.append((idx, k))
    if len(label_cols) < 2:
        return None
    adjacent_horizontal = all(
        (col_idx + 1 < len(row_cells))
        and row_cells[col_idx + 1].value is not None
        and _find_summary_key(str(row_cells[col_idx + 1].value)) is None
        for col_idx, _ in label_cols
    )
    if adjacent_horizontal:
        return None
    next_cells = [ws.cell(row=row_num + 1, column=c) for c in range(1, max_col + 1)]
    if not all(next_cells[col_idx].value is not None for col_idx, _ in label_cols):
        return None
    return label_cols


def _scan_summary_rows(
    ws: Any,
    row_indices: list[int],
    raw_nums: dict[str, str],
    *,
    file_path: Path,
    sheet_name: str,
) -> dict[str, tuple[Any, int]]:
    """Extract summary fields from metadata/footer rows (horizontal, vertical, or inline)."""
    found: dict[str, tuple[Any, int]] = {}
    max_col = ws.max_column or 0

    def _val_str(v: Any) -> str:
        raw = v.value if isinstance(v, _CellMoney) else v
        return str(raw).strip()

    def record(key: str, val: Any, row_num: int) -> None:
        if key in found and _val_str(found[key][0]) != _val_str(val):
            raise MigrationError(
                f"Conflicting {key!r} values on sheet: {found[key][0]!r} (row {found[key][1]}) "
                f"vs {val!r} (row {row_num})",
                code="balance_mismatch",
                file_path=file_path,
                sheet=sheet_name,
                row=row_num,
            )
        found[key] = (val, row_num)

    row_set = set(row_indices)
    for r in row_indices:
        stacked = _detect_stacked_summary_row(ws, r, max_col, row_set)
        if stacked is not None:
            next_cells = [ws.cell(row=r + 1, column=c) for c in range(1, max_col + 1)]
            for col_idx, k in stacked:
                raw_val = _raw_money_value(next_cells[col_idx], raw_nums)
                record(k, raw_val, r + 1)
            continue

        row_cells = [ws.cell(row=r, column=c) for c in range(1, max_col + 1)]

        # Horizontal `Label | Value` pairs and inline `Label: Value` cells.
        col_idx = 0
        while col_idx < len(row_cells):
            cell = row_cells[col_idx]
            val = cell.value
            if val is None:
                col_idx += 1
                continue
            inline = _parse_inline_kv(val)
            if inline is not None:
                record(inline[0], inline[1], r)
                col_idx += 1
                continue
            if isinstance(val, str):
                k = _find_summary_key(val)
                if k is not None:
                    # Find next non-empty cell to the right that is not itself a label.
                    for j in range(col_idx + 1, len(row_cells)):
                        candidate = row_cells[j]
                        if candidate.value is None or (
                            isinstance(candidate.value, str) and not candidate.value.strip()
                        ):
                            continue
                        if isinstance(candidate.value, str) and _find_summary_key(candidate.value):
                            break
                        record(k, _raw_money_value(candidate, raw_nums), r)
                        col_idx = j
                        break
            col_idx += 1

    return found


def _find_table_header(ws: Any) -> tuple[int, dict[str, int]] | None:
    """Locate the transaction table header row and map canonical column names to 1-based cols."""
    max_row = ws.max_row or 0
    max_col = ws.max_column or 0
    for r in range(1, max_row + 1):
        col_map: dict[str, int] = {}
        for c in range(1, max_col + 1):
            val = ws.cell(row=r, column=c).value
            norm = _normalize_label(val)
            if not norm:
                continue
            for canonical, aliases in _HEADER_ALIASES.items():
                if norm in aliases and canonical not in col_map:
                    col_map[canonical] = c
                    break
        has_date = "date" in col_map
        has_money = "amount" in col_map or ("income" in col_map and "expense" in col_map)
        if has_date and has_money:
            return r, col_map
    return None


def _detect_currency(
    summary: dict[str, tuple[Any, int]],
    sheet_name: str,
    account_name: str,
    col_map: dict[str, int],
    ws: Any,
    first_data_row: int,
    *,
    file_path: Path,
) -> str:
    if "currency" in summary:
        raw_cur_obj, row_num = summary["currency"]
        raw_cur = raw_cur_obj.value if isinstance(raw_cur_obj, _CellMoney) else raw_cur_obj
        return validate_currency(str(raw_cur), file_path=file_path, sheet=sheet_name, row=row_num)

    if "currency" in col_map:
        val = ws.cell(row=first_data_row, column=col_map["currency"]).value
        if val is not None and str(val).strip():
            return validate_currency(
                str(val), file_path=file_path, sheet=sheet_name, row=first_data_row
            )

    for label in (account_name, sheet_name):
        m = _PAREN_CURRENCY_RE.search(label)
        if m and CURRENCY_RE.match(m.group(1)):
            return m.group(1)
        m2 = _TRAILING_CURRENCY_RE.search(label.strip())
        if m2 and CURRENCY_RE.match(m2.group(1)):
            return m2.group(1)

    raise MigrationError(
        "Could not determine ISO-4217 currency for worksheet; add a 'Currency' metadata row "
        "or '(XXX)' currency code on the sheet",
        code="invalid_currency",
        file_path=file_path,
        sheet=sheet_name,
        row=1,
    )


def _is_row_blank(ws: Any, row_num: int, cols: list[int]) -> bool:
    for c in cols:
        val = ws.cell(row=row_num, column=c).value
        if val is not None and (not isinstance(val, str) or val.strip() != ""):
            return False
    return True


def _is_footer_marker(date_val: object) -> bool:
    if date_val is None:
        return True
    if isinstance(date_val, str):
        norm = date_val.strip().lower()
        if not norm:
            return True
        return any(norm.startswith(prefix) for prefix in _FOOTER_PREFIXES)
    return False


_TX_DATA_COL_KEYS = ("type", "amount", "income", "expense", "parent_category", "category")


def _row_has_transaction_data(ws: Any, row_num: int, col_map: dict[str, int]) -> bool:
    """True when a row carries values in transaction columns other than Date."""
    for key in _TX_DATA_COL_KEYS:
        col = col_map.get(key)
        if col is None:
            continue
        val = ws.cell(row=row_num, column=col).value
        if val is not None and (not isinstance(val, str) or val.strip()):
            return True
    return False


_TX_DATE_RE = re.compile(
    r"^(?:\d{1,2}/\d{1,2}/\d{4}|\d{4}-\d{2}-\d{2})"
    r"(?:[T\s]+\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)


def _looks_like_tx_date(val: object) -> bool:
    """True only for standalone date/datetime values, not prose containing a date."""
    if isinstance(val, (datetime, date)):
        return True
    if isinstance(val, str):
        return bool(_TX_DATE_RE.match(val.strip()))
    return False


def _row_has_numeric_money_cell(ws: Any, row_num: int, col_map: dict[str, int]) -> bool:
    """True when any money column (Amount/Income/Expense) holds a numeric-looking value."""
    for key in ("amount", "income", "expense"):
        col = col_map.get(key)
        if col is None:
            continue
        val = ws.cell(row=row_num, column=col).value
        if val is None or isinstance(val, bool):
            continue
        if isinstance(val, (int, float)):
            return True
        if isinstance(val, str) and any(ch.isdigit() for ch in val):
            return True
    return False


def _row_has_valid_tx_type(ws: Any, row_num: int, col_map: dict[str, int]) -> bool:
    """True when the Type column holds a recognized transaction type alias."""
    col = col_map.get("type")
    if col is None:
        return False
    val = ws.cell(row=row_num, column=col).value
    if not isinstance(val, str) or not val.strip():
        return False
    return " ".join(val.strip().lower().split()) in _TX_TYPE_ALIASES


def _row_has_category_or_time(ws: Any, row_num: int, col_map: dict[str, int]) -> bool:
    """True when Time, Parent Category, or Category columns hold a non-empty value."""
    for key in ("time", "parent_category", "category"):
        col = col_map.get(key)
        if col is None:
            continue
        val = ws.cell(row=row_num, column=col).value
        if val is not None and (not isinstance(val, str) or val.strip()):
            return True
    return False


def _summary_cell_columns(row_values: list[object]) -> set[int]:
    """Return 1-based column indices consumed by recognized summary labels/values.

    Mirrors `_scan_summary_rows` (inline `Label: Value`, horizontal `Label | Value`,
    and stacked header labels).
    """
    n = len(row_values)
    idx = 0
    cols: set[int] = set()
    while idx < n:
        val = row_values[idx]
        if val is None or (isinstance(val, str) and not val.strip()):
            idx += 1
            continue
        if _parse_inline_kv(val) is not None:
            cols.add(idx + 1)
            idx += 1
            continue
        if isinstance(val, str) and _find_summary_key(val) is not None:
            cols.add(idx + 1)
            next_idx = idx + 1
            while next_idx < n:
                cand = row_values[next_idx]
                if cand is None or (isinstance(cand, str) and not cand.strip()):
                    next_idx += 1
                    continue
                if isinstance(cand, str) and (
                    _find_summary_key(cand) is not None or _parse_inline_kv(cand) is not None
                ):
                    idx = next_idx
                else:
                    cols.add(next_idx + 1)
                    idx = next_idx + 1
                break
            else:
                idx = n
            continue
        idx += 1
    return cols


def _require_footer_only_below(
    ws: Any,
    first_row: int,
    last_row: int,
    col_map: dict[str, int],
    table_cols: list[int],
    *,
    file_path: Path,
    sheet_name: str,
) -> None:
    """Fail loudly when rows beneath the table's blank separator still hold transactions.

    Money Keeper exports end with a blank row followed by service footer text. An
    interior blank row would otherwise silently drop all trailing history, so any
    row below the separator that still looks like a transaction (a Date value or
    populated transaction columns without a footer/summary marker) is an error.
    """
    date_col = col_map.get("date")
    max_col = ws.max_column or (max(table_cols) if table_cols else 0)
    footer_row_set = set(range(first_row, last_row + 1))
    # Track rows confirmed as stacked summary value rows (labels on row r, values on row r+1).
    stacked_value_rows: set[int] = set()
    for r in range(first_row, last_row + 1):
        stacked = _detect_stacked_summary_row(ws, r, max_col, footer_row_set)
        if stacked is not None:
            label_col_indices = {col_idx for col_idx, _ in stacked}
            next_row = r + 1
            non_empty_indices = {
                c - 1
                for c in range(1, max_col + 1)
                if ws.cell(row=next_row, column=c).value is not None
                and (
                    not isinstance(ws.cell(row=next_row, column=c).value, str)
                    or bool(ws.cell(row=next_row, column=c).value.strip())
                )
            }
            if non_empty_indices <= label_col_indices:
                stacked_value_rows.add(next_row)

    for r in range(first_row, last_row + 1):
        if r in stacked_value_rows or _is_row_blank(ws, r, table_cols):
            continue
        all_cells = [ws.cell(row=r, column=c).value for c in range(1, max_col + 1)]
        first_non_empty = next(
            (v for v in all_cells if v is not None and (not isinstance(v, str) or v.strip())),
            None,
        )
        date_val = ws.cell(row=r, column=date_col).value if date_col else None
        date_is_tx = _looks_like_tx_date(date_val)
        has_money = _row_has_numeric_money_cell(ws, r, col_map)
        has_tx_type = _row_has_valid_tx_type(ws, r, col_map)
        has_tx_data = _row_has_transaction_data(ws, r, col_map)

        # 1. Explicit footer markers (e.g. "Total", "Exported from...", "Generated...").
        # Accept a dated Total row (e.g. Total | 1/31/2026 | ... | 10.00) when it lacks
        # transaction-identifying fields (valid Type, or Time/Category in typeless sheets).
        is_named_footer = any(
            isinstance(v, str) and bool(v.strip()) and _is_footer_marker(v)
            for v in (date_val, first_non_empty)
        )
        if is_named_footer:
            has_tx_identity = has_tx_type or (
                date_is_tx and has_money and _row_has_category_or_time(ws, r, col_map)
            )
            if not (date_is_tx and has_tx_identity):
                continue

        # 2. A row satisfying the table's required transaction signature (Date + valid Type, or
        # Date + numeric money when Type is not required) is a trailing transaction, even if
        # Category/Note text matches summary labels.
        requires_type = "amount" in col_map and "type" in col_map
        if date_is_tx and (has_tx_type or (has_money and not requires_type)):
            raise MigrationError(
                "Transaction data found below the blank separator row beneath the table; "
                "interior blank rows are not supported and trailing history would be lost",
                code="invalid_sheet_structure",
                file_path=file_path,
                sheet=sheet_name,
                row=r,
            )

        # 3. Genuine summary rows: every non-empty cell outside recognized summary pairs may
        # only be a standalone uppercase ISO-4217 currency code (e.g. "USD").
        summary_cols = _summary_cell_columns(all_cells)
        if summary_cols:
            has_foreign_cell = any(
                c_idx not in summary_cols
                and val is not None
                and (not isinstance(val, str) or bool(val.strip()))
                and not (
                    isinstance(val, str)
                    and CURRENCY_RE.match(val.strip())
                    and val.strip().lower() not in _TX_TYPE_ALIASES
                )
                for c_idx, val in enumerate(all_cells, start=1)
            )
            if not has_foreign_cell:
                continue

        # 4. Any remaining row with a transaction date or populated transaction columns fails.
        if date_is_tx or has_tx_data:
            raise MigrationError(
                "Transaction data found below the blank separator row beneath the table; "
                "interior blank rows are not supported and trailing history would be lost",
                code="invalid_sheet_structure",
                file_path=file_path,
                sheet=sheet_name,
                row=r,
            )


def _parse_tx_type(
    raw: object,
    *,
    file_path: Path,
    sheet_name: str,
    row_num: int,
) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise MigrationError(
            f"Missing or invalid transaction type {raw!r}",
            code="invalid_field",
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
    norm = " ".join(raw.strip().lower().split())
    mapped = _TX_TYPE_ALIASES.get(norm)
    if mapped is None:
        raise MigrationError(
            f"Unrecognized transaction type {raw!r}",
            code="invalid_field",
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
    return mapped


def _parse_tags(
    raw: object,
    *,
    file_path: Path,
    sheet_name: str,
    row_num: int,
) -> list[str]:
    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    parts = [p.strip() for p in re.split(r"[,;]", text) if p.strip()]
    unique = sorted(set(parts))
    if len(unique) > 32:
        raise MigrationError(
            f"Too many tags ({len(unique)} > 32)",
            code="invalid_field",
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
    for tag in unique:
        if len(tag) > 64:
            raise MigrationError(
                f"Tag {tag!r} exceeds 64 characters",
                code="invalid_field",
                file_path=file_path,
                sheet=sheet_name,
                row=row_num,
            )
    return unique


def _parse_period_bounds_utc(
    summary: dict[str, tuple[Any, int]],
    tz: ZoneInfo | None,
    *,
    file_path: Path,
    sheet_name: str,
) -> tuple[str | None, str | None]:
    if tz is None or "period" not in summary:
        return None, None
    raw_period_obj, row_num = summary["period"]
    raw_period = raw_period_obj.value if isinstance(raw_period_obj, _CellMoney) else raw_period_obj
    matches = _PERIOD_DATE_RE.findall(str(raw_period))
    if not matches:
        return None, None
    start_day = parse_mk_date(matches[0], file_path=file_path, sheet=sheet_name, row=row_num)
    start_utc = start_of_local_day_utc(start_day, tz)
    end_utc: str | None = None
    if len(matches) >= 2:
        end_day = parse_mk_date(matches[1], file_path=file_path, sheet=sheet_name, row=row_num)
        end_utc = end_of_local_day_utc(end_day, tz)
    return start_utc, end_utc


def parse_workbook(
    xlsx_path: Path,
    *,
    tz: ZoneInfo | None,
    require_balances: bool = True,
) -> list[ParsedSheet]:
    """Parse all worksheets in a Money Keeper `.xlsx` export."""
    if not xlsx_path.is_file():
        raise MigrationError(
            f"Input workbook not found: {xlsx_path}",
            code="file_not_found",
            file_path=xlsx_path,
        )

    try:
        raw_nums_by_sheet = _extract_raw_numeric_cells(xlsx_path)
    except MigrationError:
        raise
    except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError) as exc:
        raise MigrationError(
            f"Cannot read workbook archive: {exc}",
            code="invalid_workbook",
            file_path=xlsx_path,
        ) from exc

    try:
        wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, ET.ParseError, OSError) as exc:
        raise MigrationError(
            f"Cannot open workbook: {exc}",
            code="invalid_workbook",
            file_path=xlsx_path,
        ) from exc
    try:
        parsed_sheets: list[ParsedSheet] = []
        for sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
            raw_nums = raw_nums_by_sheet.get(sheet_name, {})
            parsed_sheets.append(
                _parse_worksheet(
                    ws,
                    raw_nums,
                    file_path=xlsx_path,
                    sheet_name=sheet_name,
                    tz=tz,
                    require_balances=require_balances,
                )
            )
        return parsed_sheets
    finally:
        wb.close()


def _parse_worksheet(
    ws: Any,
    raw_nums: dict[str, str],
    *,
    file_path: Path,
    sheet_name: str,
    tz: ZoneInfo | None,
    require_balances: bool,
) -> ParsedSheet:
    header_info = _find_table_header(ws)
    if header_info is None:
        raise MigrationError(
            "Could not locate transaction table header row (expected Date and Amount columns)",
            code="invalid_sheet_structure",
            file_path=file_path,
            sheet=sheet_name,
            row=1,
        )
    header_row, col_map = header_info
    max_row = ws.max_row or header_row
    table_cols = sorted(col_map.values())

    # Identify transaction data row range, stopping at the first blank row or footer marker.
    # A row with an empty Date cell is a footer only when it carries no transaction data;
    # otherwise it is a corrupted transaction row and must fail loudly.
    tx_row_numbers: list[int] = []
    footer_start_row = max_row + 1
    for r in range(header_row + 1, max_row + 1):
        if _is_row_blank(ws, r, table_cols):
            footer_start_row = r + 1
            _require_footer_only_below(
                ws,
                r + 1,
                max_row,
                col_map,
                table_cols,
                file_path=file_path,
                sheet_name=sheet_name,
            )
            break
        date_val = ws.cell(row=r, column=col_map["date"]).value
        if _is_footer_marker(date_val):
            date_is_empty = date_val is None or (isinstance(date_val, str) and not date_val.strip())
            if date_is_empty and _row_has_transaction_data(ws, r, col_map):
                raise MigrationError(
                    "Transaction row is missing its Date value while other transaction "
                    "cells (type/amount/category) are populated",
                    code="invalid_timestamp",
                    file_path=file_path,
                    sheet=sheet_name,
                    row=r,
                )
            footer_start_row = r
            _require_footer_only_below(
                ws,
                r + 1,
                max_row,
                col_map,
                table_cols,
                file_path=file_path,
                sheet_name=sheet_name,
            )
            break
        tx_row_numbers.append(r)

    meta_rows = list(range(1, header_row)) + list(range(footer_start_row, max_row + 1))
    summary = _scan_summary_rows(
        ws,
        meta_rows,
        raw_nums,
        file_path=file_path,
        sheet_name=sheet_name,
    )

    if "account" in summary:
        acc_obj = summary["account"][0]
        account_name = str(acc_obj.value if isinstance(acc_obj, _CellMoney) else acc_obj).strip()
    else:
        account_name = sheet_name.strip()
    if not (1 <= len(account_name) <= 120):
        raise MigrationError(
            f"Account name {account_name!r} must have trimmed length 1..=120",
            code="invalid_field",
            file_path=file_path,
            sheet=sheet_name,
            row=1,
        )

    first_data_row = tx_row_numbers[0] if tx_row_numbers else header_row + 1
    currency = _detect_currency(
        summary,
        sheet_name,
        account_name,
        col_map,
        ws,
        first_data_row,
        file_path=file_path,
    )

    opening_minor = 0
    closing_minor = 0
    closing_row: int | None = None
    total_income_minor: int | None = None
    total_income_row: int | None = None
    total_expense_minor: int | None = None
    total_expense_row: int | None = None

    def _unpack_money(obj: Any) -> tuple[Any, bool]:
        if isinstance(obj, _CellMoney):
            return obj.value, obj.from_excel_numeric_xml
        return obj, False

    if "opening_balance" in summary:
        raw_obj, r_num = summary["opening_balance"]
        raw_val, from_xml = _unpack_money(raw_obj)
        dec = parse_decimal_amount(
            raw_val,
            currency=currency,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )
        opening_minor = decimal_to_minor(
            dec,
            currency,
            allow_zero=True,
            allow_negative=True,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )
    elif require_balances:
        raise MigrationError(
            "Missing required 'Opening balance' summary field on worksheet",
            code="missing_summary",
            file_path=file_path,
            sheet=sheet_name,
            row=1,
        )

    if "closing_balance" in summary:
        raw_obj, r_num = summary["closing_balance"]
        raw_val, from_xml = _unpack_money(raw_obj)
        closing_row = r_num
        dec = parse_decimal_amount(
            raw_val,
            currency=currency,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )
        closing_minor = decimal_to_minor(
            dec,
            currency,
            allow_zero=True,
            allow_negative=True,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )
    elif require_balances:
        raise MigrationError(
            "Missing required 'Closing balance' summary field on worksheet",
            code="missing_summary",
            file_path=file_path,
            sheet=sheet_name,
            row=1,
        )

    if "total_income" in summary:
        raw_obj, r_num = summary["total_income"]
        raw_val, from_xml = _unpack_money(raw_obj)
        total_income_row = r_num
        dec = parse_decimal_amount(
            raw_val,
            currency=currency,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )
        total_income_minor = decimal_to_minor(
            dec,
            currency,
            allow_zero=True,
            allow_negative=False,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )

    if "total_expense" in summary:
        raw_obj, r_num = summary["total_expense"]
        raw_val, from_xml = _unpack_money(raw_obj)
        total_expense_row = r_num
        dec = parse_decimal_amount(
            raw_val,
            currency=currency,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )
        total_expense_minor = decimal_to_minor(
            abs(dec),
            currency,
            allow_zero=True,
            allow_negative=False,
            from_excel_numeric_xml=from_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=r_num,
        )

    raw_rows: list[RawTransactionRow] = []
    for r in tx_row_numbers:
        raw_rows.append(
            _parse_transaction_row(
                ws,
                r,
                col_map,
                raw_nums,
                currency=currency,
                tz=tz,
                file_path=file_path,
                sheet_name=sheet_name,
            )
        )

    # Money Keeper exports rows in reverse chronological order (newest at top, oldest at bottom).
    # Reverse to chronological order unless timestamps are strictly ascending.
    if (
        len(raw_rows) >= 2
        and raw_rows[0].occurred_at_dt is not None
        and raw_rows[-1].occurred_at_dt is not None
        and raw_rows[0].occurred_at_dt < raw_rows[-1].occurred_at_dt
    ):
        chronological_rows = raw_rows
    else:
        chronological_rows = list(reversed(raw_rows))

    opening_at_utc, period_end_utc = _parse_period_bounds_utc(
        summary, tz, file_path=file_path, sheet_name=sheet_name
    )

    return ParsedSheet(
        file_path=file_path,
        sheet_name=sheet_name,
        account_name=account_name,
        currency=currency,
        opening_balance_minor=opening_minor,
        closing_balance_minor=closing_minor,
        closing_balance_row=closing_row,
        total_income_minor=total_income_minor,
        total_income_row=total_income_row,
        total_expense_minor=total_expense_minor,
        total_expense_row=total_expense_row,
        opening_balance_at_utc=opening_at_utc,
        rows=chronological_rows,
        period_end_utc=period_end_utc,
    )


def _parse_transaction_row(
    ws: Any,
    row_num: int,
    col_map: dict[str, int],
    raw_nums: dict[str, str],
    *,
    currency: str,
    tz: ZoneInfo | None,
    file_path: Path,
    sheet_name: str,
) -> RawTransactionRow:
    if "currency" in col_map:
        row_cur_val = ws.cell(row=row_num, column=col_map["currency"]).value
        if row_cur_val is not None and str(row_cur_val).strip():
            row_cur = validate_currency(
                str(row_cur_val), file_path=file_path, sheet=sheet_name, row=row_num
            )
            if row_cur != currency:
                raise MigrationError(
                    f"Row currency {row_cur!r} conflicts with sheet currency {currency!r}",
                    code="invalid_currency",
                    file_path=file_path,
                    sheet=sheet_name,
                    row=row_num,
                )

    date_val = ws.cell(row=row_num, column=col_map["date"]).value
    has_time_col = "time" in col_map
    time_val = ws.cell(row=row_num, column=col_map["time"]).value if has_time_col else None

    if tz is not None:
        occurred_dt = parse_mk_datetime(
            date_val,
            time_val,
            tz,
            has_time_column=has_time_col,
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
        occurred_utc = format_utc_ms(occurred_dt)
    else:
        occurred_dt = None
        occurred_utc = ""

    tx_type, amount_minor = _parse_row_type_and_amount(
        ws,
        row_num,
        col_map,
        raw_nums,
        currency=currency,
        file_path=file_path,
        sheet_name=sheet_name,
    )

    parent_cat = ""
    if "parent_category" in col_map:
        p_val = ws.cell(row=row_num, column=col_map["parent_category"]).value
        if p_val is not None:
            parent_cat = str(p_val).strip()

    category = ""
    if "category" in col_map:
        c_val = ws.cell(row=row_num, column=col_map["category"]).value
        if c_val is not None:
            category = str(c_val).strip()

    running_balance_minor: int | None = None
    if "balance" in col_map:
        bal_cell = ws.cell(row=row_num, column=col_map["balance"])
        bal_money = _raw_money_value(bal_cell, raw_nums)
        bal_raw = bal_money.value
        if bal_raw is not None and (not isinstance(bal_raw, str) or bal_raw.strip()):
            bal_dec = parse_decimal_amount(
                bal_raw,
                currency=currency,
                from_excel_numeric_xml=bal_money.from_excel_numeric_xml,
                file_path=file_path,
                sheet=sheet_name,
                row=row_num,
            )
            running_balance_minor = decimal_to_minor(
                bal_dec,
                currency,
                allow_zero=True,
                allow_negative=True,
                from_excel_numeric_xml=bal_money.from_excel_numeric_xml,
                file_path=file_path,
                sheet=sheet_name,
                row=row_num,
            )

    note: str | None = None
    if "note" in col_map:
        n_val = ws.cell(row=row_num, column=col_map["note"]).value
        if n_val is not None:
            n_str = str(n_val).strip()
            if n_str:
                if len(n_str) > 2000:
                    raise MigrationError(
                        f"Transaction note exceeds 2000 characters ({len(n_str)})",
                        code="invalid_field",
                        file_path=file_path,
                        sheet=sheet_name,
                        row=row_num,
                    )
                note = n_str

    tags: list[str] = []
    if "tags" in col_map:
        tags = _parse_tags(
            ws.cell(row=row_num, column=col_map["tags"]).value,
            file_path=file_path,
            sheet_name=sheet_name,
            row_num=row_num,
        )

    transfer_account: str | None = None
    if "transfer_account" in col_map:
        ta_val = ws.cell(row=row_num, column=col_map["transfer_account"]).value
        if ta_val is not None and str(ta_val).strip():
            transfer_account = str(ta_val).strip()

    return RawTransactionRow(
        file_path=file_path,
        sheet_name=sheet_name,
        row_num=row_num,
        occurred_at_utc=occurred_utc,
        occurred_at_dt=occurred_dt,
        tx_type=tx_type,
        parent_category=parent_cat,
        category=category,
        amount_minor=amount_minor,
        running_balance_minor=running_balance_minor,
        note=note,
        tags=tags,
        transfer_account=transfer_account,
    )


def _parse_row_type_and_amount(
    ws: Any,
    row_num: int,
    col_map: dict[str, int],
    raw_nums: dict[str, str],
    *,
    currency: str,
    file_path: Path,
    sheet_name: str,
) -> tuple[str, int]:
    if "amount" in col_map:
        amt_cell = ws.cell(row=row_num, column=col_map["amount"])
        amt_money = _raw_money_value(amt_cell, raw_nums)
        amt_dec = parse_decimal_amount(
            amt_money.value,
            currency=currency,
            from_excel_numeric_xml=amt_money.from_excel_numeric_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
        if "type" in col_map:
            tx_type = _parse_tx_type(
                ws.cell(row=row_num, column=col_map["type"]).value,
                file_path=file_path,
                sheet_name=sheet_name,
                row_num=row_num,
            )
            if tx_type in ("income", "transfer_in") and amt_dec < 0:
                raise MigrationError(
                    f"Negative amount {amt_dec} contradicts transaction type {tx_type!r}",
                    code="invalid_amount",
                    file_path=file_path,
                    sheet=sheet_name,
                    row=row_num,
                )
            amount_minor = decimal_to_minor(
                abs(amt_dec),
                currency,
                allow_zero=False,
                allow_negative=False,
                from_excel_numeric_xml=amt_money.from_excel_numeric_xml,
                file_path=file_path,
                sheet=sheet_name,
                row=row_num,
            )
            return tx_type, amount_minor

        # No explicit Type column: sign determines income vs expense.
        if amt_dec == 0:
            raise MigrationError(
                "Transaction amount_minor must be strictly positive (> 0), got 0",
                code="invalid_amount",
                file_path=file_path,
                sheet=sheet_name,
                row=row_num,
            )
        tx_type = "expense" if amt_dec < 0 else "income"
        amount_minor = decimal_to_minor(
            abs(amt_dec),
            currency,
            allow_zero=False,
            allow_negative=False,
            from_excel_numeric_xml=amt_money.from_excel_numeric_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
        return tx_type, amount_minor

    # Separate Income and Expense columns.
    inc_money = _raw_money_value(ws.cell(row=row_num, column=col_map["income"]), raw_nums)
    exp_money = _raw_money_value(ws.cell(row=row_num, column=col_map["expense"]), raw_nums)
    inc_raw = inc_money.value
    exp_raw = exp_money.value
    inc_present = inc_raw is not None and (not isinstance(inc_raw, str) or bool(inc_raw.strip()))
    exp_present = exp_raw is not None and (not isinstance(exp_raw, str) or bool(exp_raw.strip()))

    inc_minor = 0
    exp_minor = 0
    if inc_present:
        inc_dec = parse_decimal_amount(
            inc_raw,
            currency=currency,
            from_excel_numeric_xml=inc_money.from_excel_numeric_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
        inc_minor = decimal_to_minor(
            inc_dec,
            currency,
            allow_zero=True,
            allow_negative=False,
            from_excel_numeric_xml=inc_money.from_excel_numeric_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
    if exp_present:
        exp_dec = parse_decimal_amount(
            exp_raw,
            currency=currency,
            from_excel_numeric_xml=exp_money.from_excel_numeric_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
        exp_minor = decimal_to_minor(
            abs(exp_dec),
            currency,
            allow_zero=True,
            allow_negative=False,
            from_excel_numeric_xml=exp_money.from_excel_numeric_xml,
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )

    if inc_minor > 0 and exp_minor > 0:
        raise MigrationError(
            "Both Income and Expense columns are non-zero in the same row",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet_name,
            row=row_num,
        )
    if inc_minor > 0:
        tx_type = "income"
        if "type" in col_map and ws.cell(row=row_num, column=col_map["type"]).value:
            tx_type = _parse_tx_type(
                ws.cell(row=row_num, column=col_map["type"]).value,
                file_path=file_path,
                sheet_name=sheet_name,
                row_num=row_num,
            )
        return tx_type, inc_minor
    if exp_minor > 0:
        tx_type = "expense"
        if "type" in col_map and ws.cell(row=row_num, column=col_map["type"]).value:
            tx_type = _parse_tx_type(
                ws.cell(row=row_num, column=col_map["type"]).value,
                file_path=file_path,
                sheet_name=sheet_name,
                row_num=row_num,
            )
        return tx_type, exp_minor

    raise MigrationError(
        "Transaction amount_minor must be strictly positive (> 0), both Income and Expense are 0",
        code="invalid_amount",
        file_path=file_path,
        sheet=sheet_name,
        row=row_num,
    )
