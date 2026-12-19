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

    # Case 2: 3-level category depth violation (Living -> Food -> Snack)
    deep_map = tmp_path / "deep_map.json"
    deep_map.write_text(
        json.dumps(
            {
                "version": 1,
                "mappings": [
                    {
                        "source_parent": "A",
                        "source_category": "B",
                        "parent": "Living",
                        "child": "Food",
                        "kind": "expense",
                    },
                    {
                        "source_parent": "Ăn uống",
                        "source_category": "Unmapped Snack",
                        "parent": "Food",
                        "child": "Snack",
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
