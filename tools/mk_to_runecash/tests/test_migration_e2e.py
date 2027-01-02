"""End-to-end tests for `mk-to-runecash` Money Keeper migration CLI.

Builds realistic synthetic MISA Money Keeper `.xlsx` workbooks via `openpyxl`,
invokes the real `mk-to-runecash` CLI entry point, and verifies every invariant
in `contracts/domain-rules.md` and `contracts/snapshot-v1.md`.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import zipfile
from decimal import Decimal
from pathlib import Path
from typing import Any

import openpyxl

from mk_to_runecash.uuidv7 import UUIDV7_RE
from mk_to_runecash.validator import validate_snapshot_v1

REPO_ROOT = Path(__file__).resolve().parents[3]


def _load_repo_contract_validator() -> Any:
    """Load frozen `scripts/validate_contracts.py` directly so tests verify real contract parity."""
    scripts_dir = str(REPO_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    spec = importlib.util.spec_from_file_location(
        "validate_contracts", REPO_ROOT / "scripts" / "validate_contracts.py"
    )
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    cli_bin = Path(sys.executable).parent / "mk-to-runecash"
    cmd = (
        [str(cli_bin), *args]
        if cli_bin.is_file()
        else [sys.executable, "-m", "mk_to_runecash", *args]
    )
    return subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        check=False,
    )


def _write_mk_sheet(
    ws: Any,
    *,
    account_name: str,
    currency: str,
    period: str,
    opening: str | Decimal,
    total_income: str | Decimal,
    total_expense: str | Decimal,
    closing: str | Decimal,
    rows: list[list[Any]],
    include_balance_col: bool = True,
    include_transfer_col: bool = True,
) -> None:
    """Populate a worksheet matching MISA Money Keeper's reverse-chronological layout."""
    ws.append(["MISA Money Keeper — Account Transaction Report"])
    ws.append(["Account", account_name, "Currency", currency])
    ws.append(["Period", period])
    ws.append(["Opening balance", opening, "Total income", total_income])
    ws.append(["Total expense", total_expense, "Closing balance", closing])
    ws.append([])  # Blank separator before table

    headers = ["Date", "Time", "Type", "Parent Category", "Category", "Amount"]
    if include_balance_col:
        headers.append("Balance")
    headers.extend(["Note", "Tags"])
    if include_transfer_col:
        headers.append("Transfer Account")
    ws.append(headers)  # Row 7 = table header

    for row in rows:
        ws.append(row)

    # Blank row + service footer beneath the table (as exported by MISA Money Keeper)
    ws.append([])
    ws.append(["Exported from MISA Money Keeper v10.4"])
    ws.append(["Generated automatically — do not edit totals manually"])


def _build_overlapping_workbooks(tmp_path: Path) -> tuple[Path, Path]:
    """Create two overlapping multi-currency Money Keeper `.xlsx` exports (Asia/Almaty).

    - Cards RUB: Opening 5000.00 -> Closing 13065.55 (8 unique txs; 4 overlap rows incl.
      two identical 350.00 coffees in the same minute 2/10/2026 14:00, plus FX transfer out).
    - Cash USD: Opening 200.00 -> Closing 215.45 (2 unique txs; 1 overlap FX transfer in).
    - VND Wallet (0 minor units): Opening 100,000 -> Closing 45,000 (1 unique tx).
    """
    file1 = tmp_path / "mk_jan_feb.xlsx"
    wb1 = openpyxl.Workbook()

    ws_rub1 = wb1.active
    ws_rub1.title = "Cards RUB"
    # Reverse chronological order (newest row at top = Row 8, oldest at bottom = Row 13)
    _write_mk_sheet(
        ws_rub1,
        account_name="Cards RUB",
        currency="RUB",
        period="1/1/2026 - 2/15/2026",
        opening="5,000.00",
        total_income="10,000.00",
        total_expense="3,914.66",
        closing="11,085.34",
        rows=[
            [
                "2/12/2026",
                "19:00",
                "Transfer out",
                "",
                "",
                "1,900.00",
                "11,085.34",
                "Exchange to USD",
                "fx, cash",
                "Cash USD",
            ],
            [
                "2/10/2026",
                "14:00",
                "Expense",
                "Транспорт",
                "Метро",
                Decimal("80.10"),
                Decimal("12985.34"),
                "Metro card",
                "commute",
                "",
            ],
            [
                "2/10/2026",
                "14:00",
                "Expense",
                "Ăn uống",
                "Кофе",
                "350.00",
                "13,065.44",
                "Flat white ☕",
                "cafe, morning",
                "",
            ],
            [
                "2/10/2026",
                "14:00",
                "Expense",
                "Ăn uống",
                "Кофе",
                "350.00",
                "13,415.44",
                "Flat white ☕",
                "cafe, morning",
                "",
            ],
            [
                "1/12/2026",
                "18:30",
                "Expense",
                "Ăn uống",
                "Chợ, siêu thị",
                "1,234.56",
                "13,765.44",
                "Weekly groceries",
                "",
                "",
            ],
            [
                "1/5/2026",
                "09:00",
                "Income",
                "",
                "Lương",
                "10,000.00",
                "15,000.00",
                "Зарплата 💰",
                "payroll",
                "",
            ],
        ],
    )

    ws_usd1 = wb1.create_sheet("Cash USD")
    _write_mk_sheet(
        ws_usd1,
        account_name="Cash USD",
        currency="USD",
        period="1/1/2026 - 2/15/2026",
        opening="200.00",
        total_income="20.00",
        total_expense="0.00",
        closing="220.00",
        rows=[
            [
                "2/12/2026",
                "19:00",
                "Transfer in",
                "",
                "",
                "20.00",
                "220.00",
                "Exchange to USD",
                "fx",
                "Cards RUB",
            ],
        ],
    )

    ws_vnd1 = wb1.create_sheet("VND Wallet")
    _write_mk_sheet(
        ws_vnd1,
        account_name="VND Wallet",
        currency="VND",
        period="1/1/2026 - 2/15/2026",
        opening="100,000",
        total_income="0",
        total_expense="55,000",
        closing="45,000",
        rows=[
            [
                "2/11/2026",
                "11:00",
                "Expense",
                "Ăn uống",
                "Phở",
                "55,000",
                "45,000",
                "Phở bò",
                "lunch",
                "",
            ],
        ],
    )
    wb1.save(file1)

    # Second overlapping export (Feb 10 - Feb 28): overlaps same-minute rows + FX transfer
    file2 = tmp_path / "mk_feb_mar.xlsx"
    wb2 = openpyxl.Workbook()

    ws_rub2 = wb2.active
    ws_rub2.title = "Cards RUB"
    _write_mk_sheet(
        ws_rub2,
        account_name="Cards RUB",
        currency="RUB",
        period="2/10/2026 - 2/28/2026",
        opening="13,765.44",
        total_income="2,000.20",
        total_expense="2,700.09",
        closing="13,065.55",
        rows=[
            [
                "2/20/2026",
                "12:00",
                "Income",
                "",
                "Lương",
                Decimal("2000.20"),
                Decimal("13065.55"),
                "Bonus",
                "payroll",
                "",
            ],
            [
                "2/18/2026",
                "10:15",
                "Expense",
                "Subscriptions",
                "Cloud",
                Decimal("19.99"),
                Decimal("11065.35"),
                "VPS renewal",
                "infra",
                "",
            ],
            [
                "2/12/2026",
                "19:00",
                "Transfer out",
                "",
                "",
                "1,900.00",
                "11,085.34",
                "Exchange to USD",
                "fx, cash",
                "Cash USD",
            ],
            [
                "2/10/2026",
                "14:00",
                "Expense",
                "Транспорт",
                "Метро",
                Decimal("80.10"),
                Decimal("12985.34"),
                "Metro card",
                "commute",
                "",
            ],
            [
                "2/10/2026",
                "14:00",
                "Expense",
                "Ăn uống",
                "Кофе",
                "350.00",
                "13,065.44",
                "Flat white ☕",
                "cafe, morning",
                "",
            ],
            [
                "2/10/2026",
                "14:00",
                "Expense",
                "Ăn uống",
                "Кофе",
                "350.00",
                "13,415.44",
                "Flat white ☕",
                "cafe, morning",
                "",
            ],
        ],
    )

    ws_usd2 = wb2.create_sheet("Cash USD")
    _write_mk_sheet(
        ws_usd2,
        account_name="Cash USD",
        currency="USD",
        period="2/10/2026 - 2/28/2026",
        opening="200.00",
        total_income="20.00",
        total_expense="4.55",
        closing="215.45",
        rows=[
            [
                "2/19/2026",
                "08:45",
                "Expense",
                "Food",
                "Coffee",
                Decimal("4.55"),
                Decimal("215.45"),
                "Airport latte",
                "travel",
                "",
            ],
            [
                "2/12/2026",
                "19:00",
                "Transfer in",
                "",
                "",
                "20.00",
                "220.00",
                "Exchange to USD",
                "fx",
                "Cards RUB",
            ],
        ],
    )
    wb2.save(file2)

    return file1, file2


def _assert_no_floats(obj: Any, path: str = "$") -> None:
    assert not isinstance(obj, float), f"Forbidden float found at {path}: {obj!r}"
    if isinstance(obj, dict):
        for k, v in obj.items():
            _assert_no_floats(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for idx, v in enumerate(obj):
            _assert_no_floats(v, f"{path}[{idx}]")


def test_e2e_extract_and_convert_multifile_multicurrency_snapshot(tmp_path: Path) -> None:
    file1, file2 = _build_overlapping_workbooks(tmp_path)
    draft_map_path = tmp_path / "draft_map.json"
    clean_map_path = tmp_path / "clean_map.json"
    snapshot_path = tmp_path / "runecash_snapshot.json"

    # Step 1: extract-categories across both overlapping workbooks
    res_extract = _run_cli(
        "extract-categories", str(file1), str(file2), "--out", str(draft_map_path)
    )
    assert res_extract.returncode == 0, f"extract-categories failed: {res_extract.stderr}"
    draft = json.loads(draft_map_path.read_text(encoding="utf-8"))
    assert draft["version"] == 1
    extracted_pairs = {(m["source_parent"], m["source_category"]) for m in draft["mappings"]}
    assert extracted_pairs == {
        ("", "Lương"),
        ("Food", "Coffee"),
        ("Subscriptions", "Cloud"),
        ("Ăn uống", "Chợ, siêu thị"),
        ("Ăn uống", "Phở"),
        ("Ăn uống", "Кофе"),
        ("Транспорт", "Метро"),
    }

    # Step 2: Owner normalizes Vietnamese/RU/EN categories into a strict 2-level RuneCash tree
    # (merging Vietnamese `Ăn uống -> Кофе` and English `Food -> Coffee` into `Food -> Coffee`).
    clean_map = {
        "version": 1,
        "mappings": [
            {
                "source_parent": "",
                "source_category": "Lương",
                "parent": "Salary",
                "child": None,
                "kind": "income",
                "parent_kind": "income",
                "color": "#2a9d8f",
                "icon": "briefcase",
            },
            {
                "source_parent": "Ăn uống",
                "source_category": "Кофе",
                "parent": "Food",
                "child": "Coffee",
                "kind": "expense",
                "parent_kind": "expense",
                "color": None,
                "icon": "coffee",
            },
            {
                "source_parent": "Food",
                "source_category": "Coffee",
                "parent": "Food",
                "child": "Coffee",
                "kind": "expense",
                "parent_kind": "expense",
                "color": None,
                "icon": "coffee",
            },
            {
                "source_parent": "Ăn uống",
                "source_category": "Chợ, siêu thị",
                "parent": "Food",
                "child": "Groceries",
                "kind": "expense",
                "parent_kind": "expense",
                "color": None,
                "icon": "shopping-cart",
            },
            {
                "source_parent": "Ăn uống",
                "source_category": "Phở",
                "parent": "Food",
                "child": "Dining Out",
                "kind": "expense",
                "parent_kind": "expense",
                "color": None,
                "icon": "utensils",
            },
            {
                "source_parent": "Транспорт",
                "source_category": "Метро",
                "parent": "Transport",
                "child": "Metro",
                "kind": "expense",
                "parent_kind": "expense",
                "color": None,
                "icon": "train",
            },
            {
                "source_parent": "Subscriptions",
                "source_category": "Cloud",
                "parent": "Subscriptions",
                "child": "Cloud",
                "kind": "expense",
                "parent_kind": "expense",
                "color": None,
                "icon": "server",
            },
        ],
    }
    clean_map_path.write_text(json.dumps(clean_map, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step 3: convert with explicit --tz Asia/Almaty (UTC+5)
    res_convert = _run_cli(
        "convert",
        str(file1),
        str(file2),
        "--map",
        str(clean_map_path),
        "--tz",
        "Asia/Almaty",
        "--out",
        str(snapshot_path),
    )
    assert res_convert.returncode == 0, f"convert failed: {res_convert.stderr}"
    assert "deduplicated 5 overlapping rows" in res_convert.stdout

    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    _assert_no_floats(snapshot)

    # Validate against both internal validator AND frozen repo contract validator
    internal_balances = validate_snapshot_v1(snapshot, require_migration_rules=True)
    contracts_mod = _load_repo_contract_validator()
    assert contracts_mod.validate_snapshot(snapshot) is None

    contract_balances = contracts_mod.compute_balances(
        snapshot["accounts"], snapshot["transactions"]
    )
    acc_by_name = {a["name"]: a for a in snapshot["accounts"]}
    assert set(acc_by_name.keys()) == {"Cards RUB", "Cash USD", "VND Wallet"}

    # Verify exact Opening -> Closing balances per account (never mixing currencies)
    rub_id = acc_by_name["Cards RUB"]["id"]
    usd_id = acc_by_name["Cash USD"]["id"]
    vnd_id = acc_by_name["VND Wallet"]["id"]

    assert acc_by_name["Cards RUB"]["currency"] == "RUB"
    assert acc_by_name["Cards RUB"]["opening_balance_minor"] == 500_000
    assert internal_balances[rub_id] == 1_306_555
    assert contract_balances[rub_id]["confirmed_balance_minor"] == 1_306_555

    assert acc_by_name["Cash USD"]["currency"] == "USD"
    assert acc_by_name["Cash USD"]["opening_balance_minor"] == 20_000
    assert internal_balances[usd_id] == 21_545
    assert contract_balances[usd_id]["confirmed_balance_minor"] == 21_545

    assert acc_by_name["VND Wallet"]["currency"] == "VND"
    assert acc_by_name["VND Wallet"]["opening_balance_minor"] == 100_000
    assert internal_balances[vnd_id] == 45_000
    assert contract_balances[vnd_id]["confirmed_balance_minor"] == 45_000

    # Verify deduplicated transaction counts:
    # Cards RUB: 8 unique txs, Cash USD: 2 unique txs, VND Wallet: 1 unique tx => 11 total
    txs = snapshot["transactions"]
    assert len(txs) == 11

    # Verify same-minute txs (2/10/2026 14:00 Asia/Almaty == 2026-02-10T09:00:00.000Z)
    same_min_txs = [t for t in txs if t["occurred_at"] == "2026-02-10T09:00:00.000Z"]
    assert len(same_min_txs) == 3
    # Both identical 350.00 coffees preserved and deduplicated, followed by 80.10 metro
    assert [t["amount_minor"] for t in same_min_txs] == [35_000, 35_000, 8_010]
    assert same_min_txs[0]["id"] < same_min_txs[1]["id"] < same_min_txs[2]["id"]
    assert same_min_txs[0]["note"] == "Flat white ☕"
    assert same_min_txs[0]["tags"] == ["cafe", "morning"]

    # Verify cross-currency transfer pair
    transfer_legs = [t for t in txs if t["type"] in ("transfer_out", "transfer_in")]
    assert len(transfer_legs) == 2
    assert transfer_legs[0]["transfer_group_id"] == transfer_legs[1]["transfer_group_id"]
    assert UUIDV7_RE.match(transfer_legs[0]["transfer_group_id"])
    assert transfer_legs[0]["category_id"] is None
    assert transfer_legs[1]["category_id"] is None
    assert {t["account_id"] for t in transfer_legs} == {rub_id, usd_id}
    assert {t["type"]: t["amount_minor"] for t in transfer_legs} == {
        "transfer_out": 190_000,
        "transfer_in": 2_000,
    }

    # Verify metadata & deterministic sorting
    assert snapshot["schema_version"] == 1
    assert snapshot["source"] == "mk_to_runecash"
    assert all(t["origin"] == "migration" and t["status"] == "confirmed" for t in txs)
    assert all(a["deleted_at"] is None for a in snapshot["accounts"])
    assert all(c["deleted_at"] is None for c in snapshot["categories"])
    assert all(t["deleted_at"] is None for t in txs)

    # Verify reversed CLI file input order produces identical balances and transaction count
    snapshot_rev_path = tmp_path / "snapshot_rev.json"
    res_rev = _run_cli(
        "convert",
        str(file2),
        str(file1),
        "--map",
        str(clean_map_path),
        "--tz",
        "Asia/Almaty",
        "--out",
        str(snapshot_rev_path),
    )
    assert res_rev.returncode == 0, res_rev.stderr
    snap_rev = json.loads(snapshot_rev_path.read_text(encoding="utf-8"))
    assert len(snap_rev["transactions"]) == 11
    rev_balances = validate_snapshot_v1(snap_rev, require_migration_rules=True)
    rev_acc = {a["name"]: a["id"] for a in snap_rev["accounts"]}
    assert rev_balances[rev_acc["Cards RUB"]] == 1_306_555
    assert rev_balances[rev_acc["Cash USD"]] == 21_545
    assert rev_balances[rev_acc["VND Wallet"]] == 45_000


def test_negative_balance_chain_mismatch_reports_sheet_and_row_and_writes_no_file(
    tmp_path: Path,
) -> None:
    bad_xlsx = tmp_path / "bad_balance.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Main RUB"
    # Row 7 = header, Row 8 = newest, Row 9 = CORRUPT balance (expected 14700.00), Row 10 = oldest
    _write_mk_sheet(
        ws,
        account_name="Main RUB",
        currency="RUB",
        period="1/1/2026 - 1/31/2026",
        opening="5000.00",
        total_income="10000.00",
        total_expense="500.00",
        closing="14500.00",
        rows=[
            [
                "1/15/2026",
                "12:00",
                "Expense",
                "Food",
                "Lunch",
                "200.00",
                "14500.00",
                "Lunch",
                "",
                "",
            ],
            [
                "1/10/2026",
                "10:00",
                "Expense",
                "Food",
                "Coffee",
                "300.00",
                "14600.00",
                "Broken bal",
                "",
                "",
            ],
            ["1/5/2026", "09:00", "Income", "", "Salary", "10000.00", "15000.00", "Pay", "", ""],
        ],
    )
    wb.save(bad_xlsx)

    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Lunch",
                        "parent": "Food",
                        "child": "Lunch",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "",
                        "source_category": "Salary",
                        "parent": "Salary",
                        "child": None,
                        "kind": "income",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    out_path = tmp_path / "should_not_exist.json"

    res = _run_cli(
        "convert",
        str(bad_xlsx),
        "--map",
        str(cat_map),
        "--tz",
        "Europe/Moscow",
        "--out",
        str(out_path),
    )
    assert res.returncode != 0
    assert "Main RUB" in res.stderr
    assert "row=9" in res.stderr
    assert not out_path.exists(), "Converter must never write a partial snapshot on balance error"


def test_negative_closing_balance_mismatch_without_running_balance_column(tmp_path: Path) -> None:
    bad_xlsx = tmp_path / "bad_closing.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Savings USD"
    _write_mk_sheet(
        ws,
        account_name="Savings USD",
        currency="USD",
        period="1/1/2026 - 1/31/2026",
        opening="100.00",
        total_income="50.00",
        total_expense="20.00",
        closing="130.01",  # Off by 1 cent! Closing balance is on row 5.
        rows=[
            ["1/10/2026", "10:00", "Expense", "Food", "Coffee", "20.00", "Coffee", ""],
            ["1/5/2026", "09:00", "Income", "", "Salary", "50.00", "Bonus", ""],
        ],
        include_balance_col=False,
        include_transfer_col=False,
    )
    wb.save(bad_xlsx)

    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "",
                        "source_category": "Salary",
                        "parent": "Salary",
                        "child": None,
                        "kind": "income",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    out_path = tmp_path / "no_partial.json"

    res = _run_cli(
        "convert", str(bad_xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_path)
    )
    assert res.returncode != 0
    assert "Savings USD" in res.stderr
    assert "row=5" in res.stderr
    assert not out_path.exists()


def test_negative_missing_or_invalid_timezone_refused(tmp_path: Path) -> None:
    file1, _ = _build_overlapping_workbooks(tmp_path)
    cat_map = tmp_path / "map.json"
    cat_map.write_text(json.dumps({"version": 1, "mappings": []}), encoding="utf-8")
    out_path = tmp_path / "out.json"

    # Missing --tz flag
    res_missing = _run_cli("convert", str(file1), "--map", str(cat_map), "--out", str(out_path))
    assert res_missing.returncode != 0
    assert "--tz" in res_missing.stderr
    assert not out_path.exists()

    # Unknown IANA timezone
    res_invalid = _run_cli(
        "convert",
        str(file1),
        "--map",
        str(cat_map),
        "--tz",
        "Mars/Olympus_Mons",
        "--out",
        str(out_path),
    )
    assert res_invalid.returncode != 0
    assert "invalid_timezone" in res_invalid.stderr
    assert not out_path.exists()


def test_negative_unmapped_category_and_invalid_category_tree(tmp_path: Path) -> None:
    xlsx = tmp_path / "single.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Wallet RUB"
    _write_mk_sheet(
        ws,
        account_name="Wallet RUB",
        currency="RUB",
        period="1/1/2026 - 1/31/2026",
        opening="1000.00",
        total_income="0.00",
        total_expense="250.00",
        closing="750.00",
        rows=[
            [
                "1/10/2026",
                "10:00",
                "Expense",
                "Ăn uống",
                "Unmapped Snack",
                "250.00",
                "750.00",
                "Snack",
                "",
                "",
            ],
        ],
    )
    wb.save(xlsx)
    out_path = tmp_path / "out.json"

    # Case 1: Unmapped category pair
    empty_map = tmp_path / "empty_map.json"
    empty_map.write_text(json.dumps({"version": 1, "mappings": []}), encoding="utf-8")
    res_unmapped = _run_cli(
        "convert",
        str(xlsx),
        "--map",
        str(empty_map),
        "--tz",
        "Europe/Moscow",
        "--out",
        str(out_path),
    )
    assert res_unmapped.returncode != 0
    assert "unmapped_category" in res_unmapped.stderr
    assert "Wallet RUB" in res_unmapped.stderr
    assert "row=8" in res_unmapped.stderr
    assert not out_path.exists()

    # Case 2: 3-level category depth violation via forbidden 3rd-level key
    deep_map = tmp_path / "deep_map.json"
    deep_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Ăn uống",
                        "source_category": "Unmapped Snack",
                        "parent": "Living",
                        "child": "Food",
                        "subchild": "Snack",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    res_deep = _run_cli(
        "convert",
        str(xlsx),
        "--map",
        str(deep_map),
        "--tz",
        "Europe/Moscow",
        "--out",
        str(out_path),
    )
    assert res_deep.returncode != 0
    assert "category_depth_exceeded" in res_deep.stderr
    assert not out_path.exists()

    # Case 2b: Boolean version (True == 1 in Python) must be rejected
    bool_map = tmp_path / "bool_map.json"
    bool_map.write_text(json.dumps({"version": True, "mappings": []}), encoding="utf-8")
    res_bool = _run_cli(
        "convert",
        str(xlsx),
        "--map",
        str(bool_map),
        "--tz",
        "Europe/Moscow",
        "--out",
        str(out_path),
    )
    assert res_bool.returncode != 0
    assert "invalid_category_map" in res_bool.stderr
    assert not out_path.exists()

    # Case 3: Kind incompatibility (expense transaction mapped to income category)
    wrong_kind_map = tmp_path / "wrong_kind.json"
    wrong_kind_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Ăn uống",
                        "source_category": "Unmapped Snack",
                        "parent": "Salary",
                        "child": "Bonus",
                        "kind": "income",
                        "parent_kind": "income",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    res_kind = _run_cli(
        "convert",
        str(xlsx),
        "--map",
        str(wrong_kind_map),
        "--tz",
        "Europe/Moscow",
        "--out",
        str(out_path),
    )
    assert res_kind.returncode != 0
    assert "category_kind_mismatch" in res_kind.stderr
    assert "Wallet RUB" in res_kind.stderr
    assert "row=8" in res_kind.stderr
    assert not out_path.exists()


def test_negative_orphan_transfer_and_excess_precision(tmp_path: Path) -> None:
    # Case 1: Orphan transfer_out without matching transfer_in
    orphan_xlsx = tmp_path / "orphan_transfer.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Cards RUB"
    _write_mk_sheet(
        ws,
        account_name="Cards RUB",
        currency="RUB",
        period="1/1/2026 - 1/31/2026",
        opening="1000.00",
        total_income="0.00",
        total_expense="500.00",
        closing="500.00",
        rows=[
            [
                "1/10/2026",
                "10:00",
                "Transfer out",
                "",
                "",
                "500.00",
                "500.00",
                "Orphan",
                "",
                "Cash USD",
            ],
        ],
    )
    wb.save(orphan_xlsx)
    cat_map = tmp_path / "map.json"
    cat_map.write_text(json.dumps({"version": 1, "mappings": []}), encoding="utf-8")
    out_path = tmp_path / "out.json"

    res_orphan = _run_cli(
        "convert", str(orphan_xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_path)
    )
    assert res_orphan.returncode != 0
    assert "invalid_transfer" in res_orphan.stderr
    assert "Cards RUB" in res_orphan.stderr
    assert "row=8" in res_orphan.stderr
    assert not out_path.exists()

    # Case 2: Sub-cent precision rejected instead of silently rounded
    prec_xlsx = tmp_path / "subcent.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.title = "Cash USD"
    _write_mk_sheet(
        ws2,
        account_name="Cash USD",
        currency="USD",
        period="1/1/2026 - 1/31/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="10.125",
        closing="89.875",
        rows=[
            [
                "1/10/2026",
                "10:00",
                "Expense",
                "Food",
                "Coffee",
                "10.125",
                "89.875",
                "Subcent",
                "",
                "",
            ],
        ],
    )
    wb2.save(prec_xlsx)
    res_prec = _run_cli(
        "convert", str(prec_xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_path)
    )
    assert res_prec.returncode != 0
    assert "invalid_amount" in res_prec.stderr
    assert "Cash USD" in res_prec.stderr
    assert not out_path.exists()


def _build_usd_transfer_workbook(
    path: Path, sheets: list[tuple[str, str, str, list[list[Any]]]]
) -> Path:
    """Build a USD workbook of transfer sheets: (title, opening, closing, rows)."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, opening, closing, rows in sheets:
        ins = [r for r in rows if r[2] in ("Transfer in", "Income")]
        outs = [r for r in rows if r[2] in ("Transfer out", "Expense")]
        total_in = str(sum((Decimal(str(r[5])) for r in ins), Decimal("0")))
        total_out = str(sum((Decimal(str(r[5])) for r in outs), Decimal("0")))
        _write_mk_sheet(
            wb.create_sheet(title),
            account_name=title,
            currency="USD",
            period="2/1/2026 - 2/28/2026",
            opening=opening,
            total_income=total_in,
            total_expense=total_out,
            closing=closing,
            rows=rows,
        )
    wb.save(path)
    return path


def test_e2e_same_minute_transfer_pairing_constraints_and_ambiguity(tmp_path: Path) -> None:
    """Explicit counterparty names are hard constraints; ambiguity aborts; fees pass."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(json.dumps({"version": 1, "mappings": []}), encoding="utf-8")

    # Case 1: only the second transfer_out names its counterparty. Greedy account-order
    # pairing would steal Gamma's transfer_in for the first (unnamed) leg.
    named = _build_usd_transfer_workbook(
        tmp_path / "named.xlsx",
        [
            (
                "Alpha USD",
                "20.00",
                "0.00",
                [["2/5/2026", "10:00", "Transfer out", "", "", "20.00", "0.00", "", "", ""]],
            ),
            (
                "Beta USD",
                "20.00",
                "0.00",
                [
                    [
                        "2/5/2026",
                        "10:00",
                        "Transfer out",
                        "",
                        "",
                        "20.00",
                        "0.00",
                        "",
                        "",
                        "Gamma USD",
                    ]
                ],
            ),
            (
                "Gamma USD",
                "0.00",
                "20.00",
                [["2/5/2026", "10:00", "Transfer in", "", "", "20.00", "20.00", "", "", ""]],
            ),
            (
                "Delta USD",
                "0.00",
                "20.00",
                [["2/5/2026", "10:00", "Transfer in", "", "", "20.00", "20.00", "", "", ""]],
            ),
        ],
    )
    out_named = tmp_path / "named_snapshot.json"
    res_named = _run_cli(
        "convert", str(named), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_named)
    )
    assert res_named.returncode == 0, res_named.stderr
    snap = json.loads(out_named.read_text(encoding="utf-8"))
    name_by_id = {a["id"]: a["name"] for a in snap["accounts"]}
    groups: dict[str, list[dict[str, Any]]] = {}
    for t in snap["transactions"]:
        groups.setdefault(t["transfer_group_id"], []).append(t)
    assert len(groups) == 2
    pair_by_out: dict[str, str] = {}
    for legs in groups.values():
        out_leg = next(t for t in legs if t["type"] == "transfer_out")
        in_leg = next(t for t in legs if t["type"] == "transfer_in")
        pair_by_out[name_by_id[out_leg["account_id"]]] = name_by_id[in_leg["account_id"]]
    assert pair_by_out == {"Alpha USD": "Delta USD", "Beta USD": "Gamma USD"}

    # Case 2: no counterparty names at all with identical same-minute USD transfers.
    ambiguous = _build_usd_transfer_workbook(
        tmp_path / "ambiguous.xlsx",
        [
            (
                "Alpha USD",
                "20.00",
                "0.00",
                [["2/5/2026", "10:00", "Transfer out", "", "", "20.00", "0.00", "", "", ""]],
            ),
            (
                "Beta USD",
                "20.00",
                "0.00",
                [["2/5/2026", "10:00", "Transfer out", "", "", "20.00", "0.00", "", "", ""]],
            ),
            (
                "Gamma USD",
                "0.00",
                "20.00",
                [["2/5/2026", "10:00", "Transfer in", "", "", "20.00", "20.00", "", "", ""]],
            ),
            (
                "Delta USD",
                "0.00",
                "20.00",
                [["2/5/2026", "10:00", "Transfer in", "", "", "20.00", "20.00", "", "", ""]],
            ),
        ],
    )
    out_amb = tmp_path / "ambiguous_snapshot.json"
    res_amb = _run_cli(
        "convert", str(ambiguous), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_amb)
    )
    assert res_amb.returncode != 0
    assert "invalid_transfer" in res_amb.stderr
    assert "Ambiguous transfer pairing" in res_amb.stderr
    assert not out_amb.exists()

    # Case 3: same-currency fee transfer (21.00 out, 20.00 in) on an explicit link.
    fee = _build_usd_transfer_workbook(
        tmp_path / "fee.xlsx",
        [
            (
                "Alpha USD",
                "21.00",
                "0.00",
                [
                    [
                        "2/5/2026",
                        "10:00",
                        "Transfer out",
                        "",
                        "",
                        "21.00",
                        "0.00",
                        "",
                        "",
                        "Beta USD",
                    ]
                ],
            ),
            (
                "Beta USD",
                "0.00",
                "20.00",
                [
                    [
                        "2/5/2026",
                        "10:00",
                        "Transfer in",
                        "",
                        "",
                        "20.00",
                        "20.00",
                        "",
                        "",
                        "Alpha USD",
                    ]
                ],
            ),
        ],
    )
    out_fee = tmp_path / "fee_snapshot.json"
    res_fee = _run_cli(
        "convert", str(fee), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_fee)
    )
    assert res_fee.returncode == 0, res_fee.stderr
    snap_fee = json.loads(out_fee.read_text(encoding="utf-8"))
    transfer_txs = snap_fee["transactions"]
    assert {t["amount_minor"] for t in transfer_txs} == {2100, 2000}
    assert len({t["transfer_group_id"] for t in transfer_txs}) == 1


def test_negative_malformed_separators_and_ambiguous_grouping(tmp_path: Path) -> None:
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def build(name: str, currency: str, opening: str, expense: str, closing: str) -> Path:
        xlsx = tmp_path / name
        wb = openpyxl.Workbook()
        _write_mk_sheet(
            wb.active,
            account_name="Wallet",
            currency=currency,
            period="1/1/2026 - 1/31/2026",
            opening=opening,
            total_income="0",
            total_expense=expense,
            closing=closing,
            rows=[
                [
                    "1/10/2026",
                    "10:00",
                    "Expense",
                    "Food",
                    "Coffee",
                    expense,
                    closing,
                    "Coffee",
                    "",
                    "",
                ],
            ],
        )
        wb.save(xlsx)
        return xlsx

    # Positive: BHD comma decimals with 3 minor units (0,500 -> 0.500 -> 500 minor).
    bhd = build("bhd.xlsx", "BHD", "0,500", "0,125", "0,375")
    out_bhd = tmp_path / "bhd_snapshot.json"
    res_bhd = _run_cli(
        "convert", str(bhd), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_bhd)
    )
    assert res_bhd.returncode == 0, res_bhd.stderr
    snap = json.loads(out_bhd.read_text(encoding="utf-8"))
    assert snap["accounts"][0]["currency"] == "BHD"
    assert snap["accounts"][0]["opening_balance_minor"] == 500
    assert snap["transactions"][0]["amount_minor"] == 125
    balances = validate_snapshot_v1(snap, require_migration_rules=True)
    assert balances[snap["accounts"][0]["id"]] == 375

    # Negative: malformed grouping and ambiguous comma forms must abort, not rescale.
    for name, currency, opening, expense, closing in (
        ("mcomma.xlsx", "USD", "1,234.56", "1,234,56", "1,234.56"),
        ("mdot.xlsx", "USD", "123.45", "1.23.45", "123.45"),
        ("subcent.xlsx", "USD", "0.50", "0,125", "0.50"),
        ("kwd_amb.xlsx", "KWD", "12,500", "0,125", "12,500"),
    ):
        bad = build(name, currency, opening, expense, closing)
        out_bad = tmp_path / f"{name}.json"
        res_bad = _run_cli(
            "convert", str(bad), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_bad)
        )
        assert res_bad.returncode != 0, f"{name} should fail: {res_bad.stdout}"
        assert "invalid_amount" in res_bad.stderr
        assert not out_bad.exists()
        if name.startswith("kwd"):
            assert "Ambiguous comma separator" in res_bad.stderr


def test_negative_interior_blank_row_and_missing_date_fail_loudly(tmp_path: Path) -> None:
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Lunch",
                        "parent": "Food",
                        "child": "Lunch",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # Interior blank row: transaction rows below the blank separator would be lost.
    xlsx = tmp_path / "interior_blank.xlsx"
    wb = openpyxl.Workbook()
    _write_mk_sheet(
        wb.active,
        account_name="Wallet RUB",
        currency="RUB",
        period="1/1/2026 - 1/31/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="30.00",
        closing="70.00",
        rows=[
            ["1/20/2026", "11:00", "Expense", "Food", "Lunch", "20.00", "70.00", "", "", ""],
            [],
            ["1/10/2026", "10:00", "Expense", "Food", "Coffee", "10.00", "90.00", "", "", ""],
        ],
    )
    wb.save(xlsx)
    out = tmp_path / "out.json"
    res = _run_cli("convert", str(xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out))
    assert res.returncode != 0
    assert "invalid_sheet_structure" in res.stderr
    assert "row=10" in res.stderr
    assert not out.exists()

    # Missing Date with populated transaction cells must abort with the row number.
    xlsx2 = tmp_path / "missing_date.xlsx"
    wb2 = openpyxl.Workbook()
    _write_mk_sheet(
        wb2.active,
        account_name="Wallet RUB",
        currency="RUB",
        period="1/1/2026 - 1/31/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="20.00",
        closing="80.00",
        rows=[
            ["", "10:00", "Expense", "Food", "Coffee", "20.00", "80.00", "Coffee", "", ""],
        ],
    )
    wb2.save(xlsx2)
    out2 = tmp_path / "out2.json"
    res2 = _run_cli("convert", str(xlsx2), "--map", str(cat_map), "--tz", "UTC", "--out", str(out2))
    assert res2.returncode != 0
    assert "invalid_timestamp" in res2.stderr
    assert "row=8" in res2.stderr
    assert not out2.exists()


def test_negative_and_positive_empty_export_balance_checkpoint(tmp_path: Path) -> None:
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    jan = tmp_path / "jan.xlsx"
    wb = openpyxl.Workbook()
    _write_mk_sheet(
        wb.active,
        account_name="Cards RUB",
        currency="RUB",
        period="1/1/2026 - 1/31/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="20.00",
        closing="80.00",
        rows=[
            ["1/10/2026", "10:00", "Expense", "Food", "Coffee", "20.00", "80.00", "", "", ""],
        ],
    )
    wb.save(jan)

    def build_empty(name: str, balance: str) -> Path:
        xlsx = tmp_path / name
        wb = openpyxl.Workbook()
        _write_mk_sheet(
            wb.active,
            account_name="Cards RUB",
            currency="RUB",
            period="3/1/2026 - 3/31/2026",
            opening=balance,
            total_income="0.00",
            total_expense="0.00",
            closing=balance,
            rows=[],
        )
        wb.save(xlsx)
        return xlsx

    # Later empty export disagreeing with the merged balance -> abort loudly.
    mar_bad = build_empty("mar_bad.xlsx", "70.00")
    out_bad = tmp_path / "bad.json"
    res_bad = _run_cli(
        "convert",
        str(jan),
        str(mar_bad),
        "--map",
        str(cat_map),
        "--tz",
        "UTC",
        "--out",
        str(out_bad),
    )
    assert res_bad.returncode != 0
    assert "balance_mismatch" in res_bad.stderr
    assert "Cards RUB" in res_bad.stderr
    assert not out_bad.exists()

    # Consistent later empty export merges cleanly as a balance checkpoint.
    mar_good = build_empty("mar_good.xlsx", "80.00")
    out_good = tmp_path / "good.json"
    res_good = _run_cli(
        "convert",
        str(jan),
        str(mar_good),
        "--map",
        str(cat_map),
        "--tz",
        "UTC",
        "--out",
        str(out_good),
    )
    assert res_good.returncode == 0, res_good.stderr
    snap = json.loads(out_good.read_text(encoding="utf-8"))
    assert len(snap["transactions"]) == 1
    balances = validate_snapshot_v1(snap, require_migration_rules=True)
    assert balances[snap["accounts"][0]["id"]] == 8000


def test_negative_dst_ambiguous_and_nonexistent_local_times(tmp_path: Path) -> None:
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    def build(name: str, date: str, time_str: str) -> Path:
        xlsx = tmp_path / name
        wb = openpyxl.Workbook()
        _write_mk_sheet(
            wb.active,
            account_name="Wallet USD",
            currency="USD",
            period="1/1/2025 - 12/31/2025",
            opening="100.00",
            total_income="0.00",
            total_expense="20.00",
            closing="80.00",
            rows=[
                [date, time_str, "Expense", "Food", "Coffee", "20.00", "80.00", "", "", ""],
            ],
        )
        wb.save(xlsx)
        return xlsx

    # America/New_York fell back on 2025-11-02: 01:30 local happened twice.
    amb = build("amb.xlsx", "11/2/2025", "01:30")
    out1 = tmp_path / "out1.json"
    res1 = _run_cli(
        "convert", str(amb), "--map", str(cat_map), "--tz", "America/New_York", "--out", str(out1)
    )
    assert res1.returncode != 0
    assert "ambiguous_timestamp" in res1.stderr
    assert not out1.exists()

    # America/New_York sprang forward on 2025-03-09: 02:30 local never happened.
    gap = build("gap.xlsx", "3/9/2025", "02:30")
    out2 = tmp_path / "out2.json"
    res2 = _run_cli(
        "convert", str(gap), "--map", str(cat_map), "--tz", "America/New_York", "--out", str(out2)
    )
    assert res2.returncode != 0
    assert "invalid_timestamp" in res2.stderr
    assert "ambiguous_timestamp" not in res2.stderr
    assert not out2.exists()


def test_negative_out_path_overwriting_inputs_refused(tmp_path: Path) -> None:
    file1, _file2 = _build_overlapping_workbooks(tmp_path)
    cat_map = tmp_path / "category_map.json"
    cat_map.write_text(json.dumps({"version": 1, "mappings": []}), encoding="utf-8")
    map_before = cat_map.read_text(encoding="utf-8")

    res_map = _run_cli(
        "convert", str(file1), "--map", str(cat_map), "--tz", "UTC", "--out", str(cat_map)
    )
    assert res_map.returncode != 0
    assert "invalid_args" in res_map.stderr
    assert cat_map.read_text(encoding="utf-8") == map_before

    res_input = _run_cli("extract-categories", str(file1), "--out", str(file1))
    assert res_input.returncode != 0
    assert "invalid_args" in res_input.stderr
    # The input workbook must still be a valid xlsx (not overwritten by JSON).
    wb = openpyxl.load_workbook(file1, data_only=True)
    assert wb.sheetnames == ["Cards RUB", "Cash USD", "VND Wallet"]
    wb.close()


def test_negative_corrupt_workbooks_rejected(tmp_path: Path) -> None:
    out = tmp_path / "out.json"

    garbage = tmp_path / "garbage.xlsx"
    garbage.write_bytes(b"this is definitely not a zip archive")
    res1 = _run_cli("extract-categories", str(garbage), "--out", str(out))
    assert res1.returncode != 0
    assert "invalid_workbook" in res1.stderr
    assert not out.exists()

    zip_only = tmp_path / "zip_only.xlsx"
    with zipfile.ZipFile(zip_only, "w") as zf:
        zf.writestr("junk.txt", "not an xlsx workbook")
    res2 = _run_cli("extract-categories", str(zip_only), "--out", str(out))
    assert res2.returncode != 0
    assert "invalid_workbook" in res2.stderr
    assert not out.exists()


def test_e2e_mid_minute_split_exports_merge_without_overlap(tmp_path: Path) -> None:
    """Two exports splitting mid-minute (equal boundary timestamp) must merge."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "",
                        "source_category": "Salary",
                        "parent": "Salary",
                        "child": None,
                        "kind": "income",
                    },
                    {
                        "source_parent": "",
                        "source_category": "Bonus",
                        "parent": "Bonus",
                        "child": None,
                        "kind": "income",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Tea",
                        "parent": "Food",
                        "child": "Tea",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    part1 = tmp_path / "part1.xlsx"
    wb1 = openpyxl.Workbook()
    _write_mk_sheet(
        wb1.active,
        account_name="Cards RUB",
        currency="RUB",
        period="1/1/2026 - 2/10/2026",
        opening="1000.00",
        total_income="100.00",
        total_expense="30.00",
        closing="1070.00",
        rows=[
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "30.00", "1070.00", "", "", ""],
            ["1/5/2026", "09:00", "Income", "", "Salary", "100.00", "1100.00", "", "", ""],
        ],
    )
    wb1.save(part1)

    part2 = tmp_path / "part2.xlsx"
    wb2 = openpyxl.Workbook()
    _write_mk_sheet(
        wb2.active,
        account_name="Cards RUB",
        currency="RUB",
        period="2/10/2026 - 2/28/2026",
        opening="1070.00",
        total_income="50.00",
        total_expense="20.00",
        closing="1100.00",
        rows=[
            ["2/20/2026", "12:00", "Income", "", "Bonus", "50.00", "1100.00", "", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Tea", "20.00", "1050.00", "", "", ""],
        ],
    )
    wb2.save(part2)

    out = tmp_path / "out.json"
    res = _run_cli(
        "convert", str(part1), str(part2), "--map", str(cat_map), "--tz", "UTC", "--out", str(out)
    )
    assert res.returncode == 0, res.stderr
    snap = json.loads(out.read_text(encoding="utf-8"))
    assert len(snap["transactions"]) == 4
    same_minute = [
        t for t in snap["transactions"] if t["occurred_at"] == "2026-02-10T14:00:00.000Z"
    ]
    assert sorted(t["amount_minor"] for t in same_minute) == [2000, 3000]
    balances = validate_snapshot_v1(snap, require_migration_rules=True)
    assert balances[snap["accounts"][0]["id"]] == 110000


def test_e2e_extract_categories_roundtrip_mixed_kind_root(tmp_path: Path) -> None:
    """The generated category draft must be accepted by convert as-is (round-trip)."""
    xlsx = tmp_path / "wallet.xlsx"
    wb = openpyxl.Workbook()
    _write_mk_sheet(
        wb.active,
        account_name="Wallet RUB",
        currency="RUB",
        period="1/1/2026 - 1/31/2026",
        opening="0.00",
        total_income="100.00",
        total_expense="20.00",
        closing="80.00",
        rows=[
            ["1/10/2026", "10:00", "Expense", "Investments", "Fees", "20.00", "80.00", "", "", ""],
            ["1/5/2026", "09:00", "Income", "", "Investments", "100.00", "100.00", "", "", ""],
        ],
    )
    wb.save(xlsx)

    draft_path = tmp_path / "draft_map.json"
    res_extract = _run_cli("extract-categories", str(xlsx), "--out", str(draft_path))
    assert res_extract.returncode == 0, res_extract.stderr
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    assert len(draft["mappings"]) == 2

    # Root used directly (income) and also carrying an expense child -> parent 'both'.
    out = tmp_path / "out.json"
    res = _run_cli("convert", str(xlsx), "--map", str(draft_path), "--tz", "UTC", "--out", str(out))
    assert res.returncode == 0, res.stderr
    snap = json.loads(out.read_text(encoding="utf-8"))

    roots = {c["name"]: c for c in snap["categories"] if c["parent_id"] is None}
    children = {c["name"]: c for c in snap["categories"] if c["parent_id"] is not None}
    assert roots["Investments"]["kind"] == "both"
    assert children["Fees"]["kind"] == "expense"
    assert children["Fees"]["parent_id"] == roots["Investments"]["id"]

    income_tx = next(t for t in snap["transactions"] if t["type"] == "income")
    expense_tx = next(t for t in snap["transactions"] if t["type"] == "expense")
    assert income_tx["category_id"] == roots["Investments"]["id"]
    assert expense_tx["category_id"] == children["Fees"]["id"]


def test_negative_edited_overlap_zero_net_rejected(tmp_path: Path) -> None:
    """Re-exporting the same period with an edited note and 0 net change must not duplicate."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "",
                        "source_category": "Refund",
                        "parent": "Refund",
                        "child": None,
                        "kind": "income",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Lunch",
                        "parent": "Food",
                        "child": "Lunch",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    def build(name: str, income_note: str) -> Path:
        xlsx = tmp_path / name
        wb = openpyxl.Workbook()
        _write_mk_sheet(
            wb.active,
            account_name="Wallet USD",
            currency="USD",
            period="2/1/2026 - 2/28/2026",
            opening="100.00",
            total_income="20.00",
            total_expense="20.00",
            closing="100.00",
            rows=[
                [
                    "2/10/2026",
                    "14:00",
                    "Expense",
                    "Food",
                    "Lunch",
                    "20.00",
                    "100.00",
                    "Lunch",
                    "",
                    "",
                ],
                [
                    "2/10/2026",
                    "14:00",
                    "Income",
                    "",
                    "Refund",
                    "20.00",
                    "120.00",
                    income_note,
                    "",
                    "",
                ],
            ],
        )
        wb.save(xlsx)
        return xlsx

    f1 = build("feb_v1.xlsx", "Original note")
    f2 = build("feb_v2.xlsx", "Edited note")
    out = tmp_path / "dup.json"
    res = _run_cli(
        "convert", str(f1), str(f2), "--map", str(cat_map), "--tz", "UTC", "--out", str(out)
    )
    assert res.returncode != 0
    assert "overlap_conflict" in res.stderr
    assert not out.exists()


def test_negative_same_period_category_and_note_edits_rejected(tmp_path: Path) -> None:
    """Same-period re-export with both categories and notes edited is an overlap conflict."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Tea",
                        "parent": "Food",
                        "child": "Tea",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "",
                        "source_category": "RefundA",
                        "parent": "RefundA",
                        "child": None,
                        "kind": "income",
                    },
                    {
                        "source_parent": "",
                        "source_category": "RefundB",
                        "parent": "RefundB",
                        "child": None,
                        "kind": "income",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    def build(name: str, expense_category: str, refund_category: str, note_suffix: str) -> Path:
        xlsx = tmp_path / name
        wb = openpyxl.Workbook()
        _write_mk_sheet(
            wb.active,
            account_name="Wallet USD",
            currency="USD",
            period="2/10/2026 - 2/10/2026",
            opening="100.00",
            total_income="10.00",
            total_expense="10.00",
            closing="100.00",
            rows=[
                [
                    "2/10/2026",
                    "14:00",
                    "Income",
                    "",
                    refund_category,
                    "10.00",
                    "100.00",
                    f"refund {note_suffix}",
                    "",
                    "",
                ],
                [
                    "2/10/2026",
                    "14:00",
                    "Expense",
                    "Food",
                    expense_category,
                    "10.00",
                    "90.00",
                    f"purchase {note_suffix}",
                    "",
                    "",
                ],
            ],
        )
        wb.save(xlsx)
        return xlsx

    f1 = build("same_day_v1.xlsx", "Coffee", "RefundA", "v1")
    f2 = build("same_day_v2.xlsx", "Tea", "RefundB", "v2")
    out = tmp_path / "same_day_edited.json"
    res = _run_cli(
        "convert", str(f1), str(f2), "--map", str(cat_map), "--tz", "UTC", "--out", str(out)
    )
    assert res.returncode != 0
    assert "overlap_conflict" in res.stderr
    assert not out.exists()


def test_e2e_homonymous_two_level_categories_allowed(tmp_path: Path) -> None:
    """A child category sharing a name with a separate root is a valid 2-level tree."""
    xlsx = tmp_path / "homonymous.xlsx"
    wb = openpyxl.Workbook()
    _write_mk_sheet(
        wb.active,
        account_name="Wallet USD",
        currency="USD",
        period="1/1/2026 - 1/31/2026",
        opening="500.00",
        total_income="0.00",
        total_expense="150.00",
        closing="350.00",
        rows=[
            ["1/15/2026", "12:00", "Expense", "Travel", "Flights", "100.00", "350.00", "", "", ""],
            ["1/10/2026", "09:00", "Expense", "Work", "Travel", "50.00", "450.00", "", "", ""],
        ],
    )
    wb.save(xlsx)

    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Work",
                        "source_category": "Travel",
                        "parent": "Work",
                        "child": "Travel",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Travel",
                        "source_category": "Flights",
                        "parent": "Travel",
                        "child": "Flights",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "homonymous.json"
    res = _run_cli("convert", str(xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out))
    assert res.returncode == 0, res.stderr
    snap = json.loads(out.read_text(encoding="utf-8"))
    validate_snapshot_v1(snap, require_migration_rules=True)
    contracts_mod = _load_repo_contract_validator()
    assert contracts_mod.validate_snapshot(snap) is None

    roots = {c["name"]: c["id"] for c in snap["categories"] if c["parent_id"] is None}
    children = {
        (c["parent_id"], c["name"]): c["id"]
        for c in snap["categories"]
        if c["parent_id"] is not None
    }
    assert set(roots) == {"Travel", "Work"}
    assert (roots["Work"], "Travel") in children
    assert (roots["Travel"], "Flights") in children
    assert children[(roots["Work"], "Travel")] != roots["Travel"]


def test_e2e_mid_minute_split_shorter_earlier_export_and_prefix_overlap(tmp_path: Path) -> None:
    """When earlier export is shorter than later export within the same minute, merge cleanly."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # Case A: prefix-overlap where earlier (len=2) < later (len=3), all in minute 14:00.
    f_early = tmp_path / "early_overlap.xlsx"
    wb1 = openpyxl.Workbook()
    _write_mk_sheet(
        wb1.active,
        account_name="Wallet RUB",
        currency="RUB",
        period="2/10/2026 - 2/10/2026",
        opening="120.00",
        total_income="0.00",
        total_expense="40.00",
        closing="80.00",
        rows=[
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "20.00", "80.00", "tx1", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "20.00", "100.00", "tx0", "", ""],
        ],
    )
    wb1.save(f_early)

    f_late = tmp_path / "late_overlap.xlsx"
    wb2 = openpyxl.Workbook()
    _write_mk_sheet(
        wb2.active,
        account_name="Wallet RUB",
        currency="RUB",
        period="2/10/2026 - 2/10/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="50.00",
        closing="50.00",
        rows=[
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "10.00", "50.00", "tx3", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "20.00", "60.00", "tx2", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "20.00", "80.00", "tx1", "", ""],
        ],
    )
    wb2.save(f_late)

    out_a = tmp_path / "prefix_overlap.json"
    res_a = _run_cli(
        "convert",
        str(f_early),
        str(f_late),
        "--map",
        str(cat_map),
        "--tz",
        "UTC",
        "--out",
        str(out_a),
    )
    assert res_a.returncode == 0, res_a.stderr
    snap_a = json.loads(out_a.read_text(encoding="utf-8"))
    assert [t["note"] for t in snap_a["transactions"]] == ["tx0", "tx1", "tx2", "tx3"]
    balances_a = validate_snapshot_v1(snap_a, require_migration_rules=True)
    assert balances_a[snap_a["accounts"][0]["id"]] == 5000

    # Case B: zero-overlap mid-minute split where earlier (len=1) < later (len=2).
    f_early_z = tmp_path / "early_zero.xlsx"
    wb3 = openpyxl.Workbook()
    _write_mk_sheet(
        wb3.active,
        account_name="Wallet RUB",
        currency="RUB",
        period="2/10/2026 - 2/10/2026",
        opening="120.00",
        total_income="0.00",
        total_expense="20.00",
        closing="100.00",
        rows=[
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "20.00", "100.00", "tx0", "", ""],
        ],
    )
    wb3.save(f_early_z)

    f_late_z = tmp_path / "late_zero.xlsx"
    wb4 = openpyxl.Workbook()
    _write_mk_sheet(
        wb4.active,
        account_name="Wallet RUB",
        currency="RUB",
        period="2/10/2026 - 2/10/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="40.00",
        closing="60.00",
        rows=[
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "20.00", "60.00", "tx2", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "20.00", "80.00", "tx1", "", ""],
        ],
    )
    wb4.save(f_late_z)

    out_b = tmp_path / "zero_prepend.json"
    res_b = _run_cli(
        "convert",
        str(f_early_z),
        str(f_late_z),
        "--map",
        str(cat_map),
        "--tz",
        "UTC",
        "--out",
        str(out_b),
    )
    assert res_b.returncode == 0, res_b.stderr
    snap_b = json.loads(out_b.read_text(encoding="utf-8"))
    assert [t["note"] for t in snap_b["transactions"]] == ["tx0", "tx1", "tx2"]
    balances_b = validate_snapshot_v1(snap_b, require_migration_rules=True)
    assert balances_b[snap_b["accounts"][0]["id"]] == 6000


def test_negative_excel_midnight_datetime_without_time_and_bool_schema_version(
    tmp_path: Path,
) -> None:
    """Native Excel midnight datetime with empty Time fails; bool schema_version rejected."""
    from datetime import datetime as dt_cls

    import pytest

    from mk_to_runecash.errors import MigrationError

    xlsx = tmp_path / "midnight_no_time.xlsx"
    wb = openpyxl.Workbook()
    _write_mk_sheet(
        wb.active,
        account_name="Wallet USD",
        currency="USD",
        period="1/1/2026 - 1/31/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="10.00",
        closing="90.00",
        rows=[
            [
                dt_cls(2026, 1, 10, 0, 0),
                None,
                "Expense",
                "Food",
                "Coffee",
                "10.00",
                "90.00",
                "",
                "",
                "",
            ],
        ],
    )
    wb.save(xlsx)

    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out.json"
    res = _run_cli("convert", str(xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out))
    assert res.returncode != 0
    assert "invalid_timestamp" in res.stderr
    assert "row=8" in res.stderr
    assert not out.exists()

    with pytest.raises(MigrationError, match="unsupported_schema_version"):
        validate_snapshot_v1(
            {
                "schema_version": True,
                "exported_at": "2026-12-19T12:00:00.000Z",
                "source": "mk_to_runecash",
                "accounts": [],
                "categories": [],
                "transactions": [],
            }
        )


def test_e2e_opening_balance_date_preserved_when_earlier_sheet_lacks_period(
    tmp_path: Path,
) -> None:
    """Later sheet's Period must never shift an earlier sheet's opening_balance_at past first tx."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # January sheet has NO Period metadata row, opening=100.00, tx on Jan 10.
    jan = tmp_path / "jan_no_period.xlsx"
    wb1 = openpyxl.Workbook()
    ws1 = wb1.active
    ws1.title = "Wallet USD"
    ws1.append(["Account", "Wallet USD", "Currency", "USD"])
    ws1.append(["Opening balance", "100.00", "Total income", "0.00"])
    ws1.append(["Total expense", "10.00", "Closing balance", "90.00"])
    ws1.append([])
    ws1.append(["Date", "Time", "Type", "Parent Category", "Category", "Amount", "Balance", "Note"])
    ws1.append(["1/10/2026", "09:00", "Expense", "Food", "Coffee", "10.00", "90.00", "Jan coffee"])
    wb1.save(jan)

    # February sheet HAS Period 2/1/2026 - 2/28/2026.
    feb = tmp_path / "feb_with_period.xlsx"
    wb2 = openpyxl.Workbook()
    _write_mk_sheet(
        wb2.active,
        account_name="Wallet USD",
        currency="USD",
        period="2/1/2026 - 2/28/2026",
        opening="90.00",
        total_income="0.00",
        total_expense="5.00",
        closing="85.00",
        rows=[
            [
                "2/5/2026",
                "10:00",
                "Expense",
                "Food",
                "Coffee",
                "5.00",
                "85.00",
                "Feb coffee",
                "",
                "",
            ],
        ],
    )
    wb2.save(feb)

    out = tmp_path / "merged_period.json"
    res = _run_cli(
        "convert", str(jan), str(feb), "--map", str(cat_map), "--tz", "UTC", "--out", str(out)
    )
    assert res.returncode == 0, res.stderr
    snap = json.loads(out.read_text(encoding="utf-8"))
    acc = snap["accounts"][0]
    assert acc["opening_balance_minor"] == 10000
    assert acc["opening_balance_at"] == "2026-01-10T00:00:00.000Z"
    assert acc["opening_balance_at"] <= snap["transactions"][0]["occurred_at"]


def test_e2e_stacked_footer_summary_below_table_accepted(tmp_path: Path) -> None:
    """A 2-row stacked summary block beneath the blank separator row must parse cleanly."""
    xlsx = tmp_path / "footer_summary.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Wallet USD"
    ws.append(["Account", "Wallet USD", "Currency", "USD"])
    ws.append(["Date", "Time", "Type", "Parent Category", "Category", "Amount", "Balance", "Note"])
    ws.append(["1/10/2026", "10:00", "Expense", "Food", "Coffee", "20.00", "80.00", "Coffee"])
    ws.append([])
    # Stacked summary below table: value "20.00" sits in col C (same column as "Type").
    ws.append(["Opening balance", "Total income", "Total expense", "Closing balance"])
    ws.append(["100.00", "0.00", "20.00", "80.00"])
    wb.save(xlsx)

    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "footer_summary.json"
    res = _run_cli("convert", str(xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out))
    assert res.returncode == 0, res.stderr
    snap = json.loads(out.read_text(encoding="utf-8"))
    balances = validate_snapshot_v1(snap, require_migration_rules=True)
    assert balances[snap["accounts"][0]["id"]] == 8000


def test_e2e_same_minute_distinct_ops_repeating_balance_transition_merge(tmp_path: Path) -> None:
    """Distinct same-minute ops that repeat a balance transition (100->90) must merge cleanly."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Tea",
                        "parent": "Food",
                        "child": "Tea",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "",
                        "source_category": "Refund",
                        "parent": "Refund",
                        "child": None,
                        "kind": "income",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    f1 = tmp_path / "part1.xlsx"
    wb1 = openpyxl.Workbook()
    _write_mk_sheet(
        wb1.active,
        account_name="Wallet USD",
        currency="USD",
        period="2/10/2026 - 2/10/2026",
        opening="100.00",
        total_income="10.00",
        total_expense="10.00",
        closing="100.00",
        rows=[
            ["2/10/2026", "14:00", "Income", "", "Refund", "10.00", "100.00", "Refund", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "10.00", "90.00", "Coffee", "", ""],
        ],
    )
    wb1.save(f1)

    f2 = tmp_path / "part2.xlsx"
    wb2 = openpyxl.Workbook()
    _write_mk_sheet(
        wb2.active,
        account_name="Wallet USD",
        currency="USD",
        period="2/10/2026 - 2/10/2026",
        opening="100.00",
        total_income="0.00",
        total_expense="10.00",
        closing="90.00",
        rows=[
            ["2/10/2026", "14:00", "Expense", "Food", "Tea", "10.00", "90.00", "Tea", "", ""],
        ],
    )
    wb2.save(f2)

    out = tmp_path / "distinct_same_min.json"
    res = _run_cli(
        "convert", str(f1), str(f2), "--map", str(cat_map), "--tz", "UTC", "--out", str(out)
    )
    assert res.returncode == 0, res.stderr
    snap = json.loads(out.read_text(encoding="utf-8"))
    assert [t["note"] for t in snap["transactions"]] == ["Coffee", "Refund", "Tea"]
    balances = validate_snapshot_v1(snap, require_migration_rules=True)
    assert balances[snap["accounts"][0]["id"]] == 9000


def test_negative_partial_boundary_overlap_with_edited_categories_rejected(tmp_path: Path) -> None:
    """Partial overlap (>=2 shared rows) whose categories changed must fail as overlap_conflict."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Food",
                        "source_category": "Tea",
                        "parent": "Food",
                        "child": "Tea",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "",
                        "source_category": "RefundA",
                        "parent": "RefundA",
                        "child": None,
                        "kind": "income",
                    },
                    {
                        "source_parent": "",
                        "source_category": "RefundB",
                        "parent": "RefundB",
                        "child": None,
                        "kind": "income",
                    },
                    {
                        "source_parent": "",
                        "source_category": "Salary",
                        "parent": "Salary",
                        "child": None,
                        "kind": "income",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    f1 = tmp_path / "feb9_10.xlsx"
    wb1 = openpyxl.Workbook()
    _write_mk_sheet(
        wb1.active,
        account_name="Wallet USD",
        currency="USD",
        period="2/9/2026 - 2/10/2026",
        opening="50.00",
        total_income="60.00",
        total_expense="10.00",
        closing="100.00",
        rows=[
            ["2/10/2026", "14:00", "Income", "", "RefundA", "10.00", "100.00", "ref", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Coffee", "10.00", "90.00", "buy", "", ""],
            ["2/9/2026", "09:00", "Income", "", "Salary", "50.00", "100.00", "pay", "", ""],
        ],
    )
    wb1.save(f1)

    f2 = tmp_path / "feb10_11.xlsx"
    wb2 = openpyxl.Workbook()
    _write_mk_sheet(
        wb2.active,
        account_name="Wallet USD",
        currency="USD",
        period="2/10/2026 - 2/11/2026",
        opening="100.00",
        total_income="10.00",
        total_expense="15.00",
        closing="95.00",
        rows=[
            ["2/11/2026", "09:00", "Expense", "Food", "Coffee", "5.00", "95.00", "next", "", ""],
            ["2/10/2026", "14:00", "Income", "", "RefundB", "10.00", "100.00", "ref", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Tea", "10.00", "90.00", "buy", "", ""],
        ],
    )
    wb2.save(f2)

    out = tmp_path / "partial_cat_edit.json"
    res = _run_cli(
        "convert", str(f1), str(f2), "--map", str(cat_map), "--tz", "UTC", "--out", str(out)
    )
    assert res.returncode != 0
    assert "overlap_conflict" in res.stderr
    assert not out.exists()

    # Positive counterpart: two independent purchase+refund pairs in the same minute with
    # different categories AND different notes must merge cleanly instead of falsely conflicting.
    f3 = tmp_path / "feb10_11_distinct_notes.xlsx"
    wb3 = openpyxl.Workbook()
    _write_mk_sheet(
        wb3.active,
        account_name="Wallet USD",
        currency="USD",
        period="2/10/2026 - 2/11/2026",
        opening="100.00",
        total_income="10.00",
        total_expense="15.00",
        closing="95.00",
        rows=[
            ["2/11/2026", "09:00", "Expense", "Food", "Coffee", "5.00", "95.00", "next", "", ""],
            ["2/10/2026", "14:00", "Income", "", "RefundB", "10.00", "100.00", "tea ref", "", ""],
            ["2/10/2026", "14:00", "Expense", "Food", "Tea", "10.00", "90.00", "tea buy", "", ""],
        ],
    )
    wb3.save(f3)
    out_ok = tmp_path / "distinct_pairs_ok.json"
    res_ok = _run_cli(
        "convert", str(f1), str(f3), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_ok)
    )
    assert res_ok.returncode == 0, res_ok.stderr
    snap_ok = json.loads(out_ok.read_text(encoding="utf-8"))
    assert len(snap_ok["transactions"]) == 6
    balances_ok = validate_snapshot_v1(snap_ok, require_migration_rules=True)
    assert balances_ok[snap_ok["accounts"][0]["id"]] == 9500


def test_negative_summary_like_notes_below_blank_separator_rejected(tmp_path: Path) -> None:
    """Transactions below the blank separator must not be hidden by summary-looking notes."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Lunch",
                        "parent": "Food",
                        "child": "Lunch",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "",
                        "source_category": "Refund",
                        "parent": "Refund",
                        "child": None,
                        "kind": "income",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    xlsx = tmp_path / "summary_like_notes.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Wallet USD"
    ws.append(["Account", "Wallet USD", "Currency", "USD"])
    ws.append(["Period", "2/10/2026 - 2/10/2026"])
    ws.append(["Opening balance", "100.00"])
    ws.append(["Closing balance", "100.00"])
    ws.append([])
    ws.append(
        [
            "Date",
            "Time",
            "Type",
            "Parent Category",
            "Category",
            "Amount",
            "Balance",
            "Note",
            "Tags",
            "Transfer Account",
        ]
    )
    ws.append([])
    ws.append(
        ["2/10/2026", "14:00", "Income", "", "Refund", "10.00", "100.00", "Currency: USD", "", ""]
    )
    ws.append(
        [
            "2/10/2026",
            "14:00",
            "Expense",
            "Food",
            "Lunch",
            "10.00",
            "90.00",
            "Account: Wallet USD",
            "",
            "",
        ]
    )
    ws.append(["Exported from MISA Money Keeper v10.4"])
    wb.save(xlsx)

    out = tmp_path / "summary_like_notes.json"
    res = _run_cli("convert", str(xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out))
    assert res.returncode != 0
    assert "invalid_sheet_structure" in res.stderr
    assert not out.exists()


def test_negative_vnd_single_dot_thousands_and_path_tz_and_leading_col_footer(
    tmp_path: Path,
) -> None:
    """Reject ambiguous single-dot VND thousands, path-like --tz; accept leading-col footer."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Pho",
                        "parent": "Food",
                        "child": "Pho",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # F1: VND text cells with single-dot thousands ("500.000", "50.000") must NOT silently
    # divide by 1,000 into 500 and 50 minor units — must abort with invalid_amount.
    vnd_dot = tmp_path / "vnd_dot.xlsx"
    wb = openpyxl.Workbook()
    _write_mk_sheet(
        wb.active,
        account_name="VND Wallet",
        currency="VND",
        period="1/1/2026 - 1/31/2026",
        opening="500.000",
        total_income="0",
        total_expense="50.000",
        closing="450.000",
        rows=[
            ["1/10/2026", "12:00", "Expense", "Food", "Pho", "50.000", "450.000", "Pho", "", ""],
        ],
    )
    wb.save(vnd_dot)
    out_vnd = tmp_path / "vnd_dot.json"
    res_vnd = _run_cli(
        "convert", str(vnd_dot), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_vnd)
    )
    assert res_vnd.returncode != 0
    assert "invalid_amount" in res_vnd.stderr
    assert "Ambiguous dot separator" in res_vnd.stderr
    assert not out_vnd.exists()

    # F3: Path-like --tz value (raises ValueError in ZoneInfo) returns clean invalid_timezone.
    res_tz = _run_cli(
        "convert", str(vnd_dot), "--map", str(cat_map), "--tz", "/etc/passwd", "--out", str(out_vnd)
    )
    assert res_tz.returncode != 0
    assert "invalid_timezone" in res_tz.stderr
    assert "Traceback" not in res_tz.stderr
    assert not out_vnd.exists()

    # F2: Leading non-table `No.` column with inline summary and "Total" footer in col A.
    leading = tmp_path / "leading_col.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.title = "Wallet USD"
    ws2.append(["Account: Wallet USD", "Currency: USD"])
    ws2.append(["Opening balance: 100.00"])
    ws2.append(["No.", "Date", "Time", "Type", "Parent Category", "Category", "Amount", "Balance"])
    ws2.append([1, "1/10/2026", "12:00", "Expense", "Food", "Pho", "10.00", "90.00"])
    ws2.append([])
    ws2.append(["Opening balance", "100.00", "Total income", "0.00"])
    ws2.append(["Total expense", "10.00", "Closing balance", "90.00"])
    ws2.append(["Total", "", "", "", "", "", "10.00", ""])
    ws2.append(["Closing balance: 90.00"])
    wb2.save(leading)

    out_lead = tmp_path / "leading_col.json"
    res_lead = _run_cli(
        "convert", str(leading), "--map", str(cat_map), "--tz", "UTC", "--out", str(out_lead)
    )
    assert res_lead.returncode == 0, res_lead.stderr
    snap = json.loads(out_lead.read_text(encoding="utf-8"))
    balances = validate_snapshot_v1(snap, require_migration_rules=True)
    assert balances[snap["accounts"][0]["id"]] == 9000


def test_e2e_footer_period_in_date_col_and_ending_balance_right_of_date(tmp_path: Path) -> None:
    """Footer Period in Date col and Ending balance right of Date col must both parse cleanly."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    xlsx = tmp_path / "footer_period_and_ending.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Wallet USD"
    ws.append(["Account", "Wallet USD", "Currency", "USD"])
    ws.append(["Opening balance", "100.00"])
    ws.append(["Date", "Time", "Type", "Parent Category", "Category", "Amount", "Balance", "Note"])
    ws.append(["1/15/2026", "10:00", "Expense", "Food", "Coffee", "10.00", "90.00", "Latte"])
    ws.append([])
    # Period inline KV in Date col (col A), and Ending balance in Amount|Balance (cols F|G).
    ws.append(["Period: 1/10/2026 - 1/31/2026"])
    ws.append(["", "", "", "", "", "Ending balance", "90.00"])
    wb.save(xlsx)

    out = tmp_path / "footer_period_and_ending.json"
    res = _run_cli("convert", str(xlsx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out))
    assert res.returncode == 0, res.stderr
    snap = json.loads(out.read_text(encoding="utf-8"))
    acc = snap["accounts"][0]
    assert acc["opening_balance_at"] == "2026-01-10T00:00:00.000Z"
    balances = validate_snapshot_v1(snap, require_migration_rules=True)
    assert balances[acc["id"]] == 9000


def test_e2e_footer_summary_currency_dated_total_and_disguised_tx_rejected(tmp_path: Path) -> None:
    """Reject dated txs disguised as summary pairs; accept summary+currency and dated Total."""
    cat_map = tmp_path / "map.json"
    cat_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "Food",
                        "source_category": "Coffee",
                        "parent": "Food",
                        "child": "Coffee",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "",
                        "source_category": "Period",
                        "parent": "Misc",
                        "child": None,
                        "kind": "both",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    # Case 1 (negative): Category="Period", Date="1/15/2026", Note="Ending balance" + money
    # below a blank row must fail with invalid_sheet_structure instead of dropping offsetting rows.
    disguised = tmp_path / "disguised_summary_tx.xlsx"
    wb1 = openpyxl.Workbook()
    ws1 = wb1.active
    ws1.title = "Wallet USD"
    ws1.append(["Account", "Wallet USD", "Currency", "USD"])
    ws1.append(["Opening balance", "100.00", "Closing balance", "90.00"])
    ws1.append(["Category", "Date", "Note", "Income", "Expense"])
    ws1.append(["Coffee", "1/10/2026", "Morning", None, "10.00"])
    ws1.append([])
    ws1.append(["Period", "1/15/2026", "Ending balance", "90.00", None])
    ws1.append(["Period", "1/15/2026", "Ending balance", None, "90.00"])
    wb1.save(disguised)

    out1 = tmp_path / "disguised.json"
    res1 = _run_cli(
        "convert", str(disguised), "--map", str(cat_map), "--tz", "UTC", "--out", str(out1)
    )
    assert res1.returncode != 0
    assert "invalid_sheet_structure" in res1.stderr
    assert not out1.exists()

    # Case 2 (positive): Summary row with standalone currency code "USD" AND dated Total row
    # (empty Type) beneath the blank separator must both be accepted.
    valid_footer = tmp_path / "summary_currency_and_dated_total.xlsx"
    wb2 = openpyxl.Workbook()
    ws2 = wb2.active
    ws2.title = "Wallet USD"
    ws2.append(["Account", "Wallet USD", "Currency", "USD"])
    ws2.append(["Opening balance", "100.00"])
    ws2.append(["No.", "Date", "Time", "Type", "Parent Category", "Category", "Amount", "Balance"])
    ws2.append([1, "1/15/2026", "10:00", "Expense", "Food", "Coffee", "10.00", "90.00"])
    ws2.append([])
    ws2.append(["Period", "1/10/2026 - 1/31/2026", "Ending balance", "90.00", "USD"])
    ws2.append(["Total", "1/31/2026", "", "", "", "", "10.00", ""])
    wb2.save(valid_footer)

    out2 = tmp_path / "valid_footer.json"
    res2 = _run_cli(
        "convert", str(valid_footer), "--map", str(cat_map), "--tz", "UTC", "--out", str(out2)
    )
    assert res2.returncode == 0, res2.stderr
    snap2 = json.loads(out2.read_text(encoding="utf-8"))
    acc2 = snap2["accounts"][0]
    assert acc2["opening_balance_at"] == "2026-01-10T00:00:00.000Z"
    balances2 = validate_snapshot_v1(snap2, require_migration_rules=True)
    assert balances2[acc2["id"]] == 9000

    # Case 3 (negative control): Dated transaction below separator in the same layout still fails.
    trailing_tx = tmp_path / "trailing_tx_with_no_col.xlsx"
    wb3 = openpyxl.Workbook()
    ws3 = wb3.active
    ws3.title = "Wallet USD"
    ws3.append(["Account", "Wallet USD", "Currency", "USD"])
    ws3.append(["Opening balance", "100.00", "Closing balance", "80.00"])
    ws3.append(["No.", "Date", "Time", "Type", "Parent Category", "Category", "Amount", "Balance"])
    ws3.append([1, "1/15/2026", "10:00", "Expense", "Food", "Coffee", "10.00", "90.00"])
    ws3.append([])
    ws3.append([2, "1/16/2026", "10:00", "Expense", "Food", "Coffee", "10.00", "80.00"])
    wb3.save(trailing_tx)

    out3 = tmp_path / "trailing_tx.json"
    res3 = _run_cli(
        "convert", str(trailing_tx), "--map", str(cat_map), "--tz", "UTC", "--out", str(out3)
    )
    assert res3.returncode != 0
    assert "invalid_sheet_structure" in res3.stderr
    assert not out3.exists()

    # Case 4 (negative): Separate Income/Expense sheet with empty Type column and offsetting
    # dated rows whose first cell starts with "Total" ("Total Rewards") must fail loudly.
    total_cat = tmp_path / "total_rewards_split_cols.xlsx"
    wb4 = openpyxl.Workbook()
    ws4 = wb4.active
    ws4.title = "Wallet USD"
    ws4.append(["Account", "Wallet USD", "Currency", "USD"])
    ws4.append(["Opening balance", "100.00", "Closing balance", "90.00"])
    ws4.append(["Category", "Date", "Time", "Type", "Income", "Expense"])
    ws4.append(["Coffee", "1/10/2026", "09:00", "Expense", None, "10.00"])
    ws4.append([])
    ws4.append(["Total Rewards", "1/15/2026", "10:00", "", "5.00", None])
    ws4.append(["Total Rewards", "1/15/2026", "10:00", "", None, "5.00"])
    wb4.save(total_cat)

    out4 = tmp_path / "total_rewards.json"
    res4 = _run_cli(
        "convert", str(total_cat), "--map", str(cat_map), "--tz", "UTC", "--out", str(out4)
    )
    assert res4.returncode != 0
    assert "invalid_sheet_structure" in res4.stderr
    assert not out4.exists()

    # Case 5 (positive): Single-date Period + Ending balance footer row whose cells align with
    # Date and Amount on an Amount+Type sheet (with empty Type) must parse as summary metadata.
    single_date_footer = tmp_path / "single_date_period_summary.xlsx"
    wb5 = openpyxl.Workbook()
    ws5 = wb5.active
    ws5.title = "Wallet USD"
    ws5.append(["Account", "Wallet USD", "Currency", "USD"])
    ws5.append(["Opening balance", "100.00"])
    ws5.append(["No.", "Date", "Time", "Type", "Parent Category", "Category", "Amount", "Balance"])
    ws5.append([1, "1/15/2026", "10:00", "Expense", "Food", "Coffee", "10.00", "90.00"])
    ws5.append([])
    ws5.append(["Period", "1/15/2026", "", "", "", "Ending balance", "90.00", ""])
    wb5.save(single_date_footer)

    out5 = tmp_path / "single_date_footer.json"
    res5 = _run_cli(
        "convert",
        str(single_date_footer),
        "--map",
        str(cat_map),
        "--tz",
        "UTC",
        "--out",
        str(out5),
    )
    assert res5.returncode == 0, res5.stderr
    snap5 = json.loads(out5.read_text(encoding="utf-8"))
    acc5 = snap5["accounts"][0]
    assert acc5["opening_balance_at"] == "2026-01-15T00:00:00.000Z"
    balances5 = validate_snapshot_v1(snap5, require_migration_rules=True)
    assert balances5[acc5["id"]] == 9000
