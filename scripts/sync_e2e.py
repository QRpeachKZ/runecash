#!/usr/bin/env python3
"""Real zero-mock two-halves Sync E2E suite for RuneCash (M2/M3 acceptance).

Exercises 8 end-to-end journeys across:
  - Track C: real `mk-to-runecash` CLI + `openpyxl` workbook generation
  - Track A: real `runecash-sync-cli` + SQLite WAL + real headless `runecash-app --tree`
  - Track B: real Docker Compose stack (Caddy reverse-proxy, FastAPI, PostgreSQL,
    `runecash-mcp-hermes` read_write, and `runecash-mcp-readonly` read_only)
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

PROXY_URL = "http://127.0.0.1:18080"
API_URL = "http://127.0.0.1:18000"
MCP_RW_URL = "http://127.0.0.1:18090/mcp"
MCP_RO_URL = "http://127.0.0.1:18091/mcp"

MOBILE_TOKEN = "e2e-mobile-sync-token"
HERMES_API_TOKEN = "e2e-hermes-rw-token"
HERMES_MCP_TOKEN = "e2e-hermes-mcp-auth-token"
ANALYST_MCP_TOKEN = "e2e-analyst-mcp-auth-token"
DEVICE_ID = "pixel-sync-e2e-1"


class Harness:
    def __init__(
        self,
        *,
        repo_root: Path,
        work_dir: Path,
        log_dir: Path,
        project_name: str,
        cli_bin: Path,
        app_bin: Path,
    ) -> None:
        self.repo_root = repo_root
        self.work_dir = work_dir
        self.log_dir = log_dir
        self.project_name = project_name
        self.cli_bin = cli_bin
        self.app_bin = app_bin
        self.deploy_dir = repo_root / "server" / "deploy"
        self.tools_dir = repo_root / "tools" / "mk_to_runecash"
        self.mobile_db = work_dir / "mobile.db"

    def compose_cmd(self, *args: str) -> list[str]:
        return [
            "docker",
            "compose",
            "-p",
            self.project_name,
            "-f",
            str(self.deploy_dir / "docker-compose.yml"),
            "-f",
            str(self.deploy_dir / "docker-compose.e2e.yml"),
            *args,
        ]

    def run_cmd(
        self,
        cmd: list[str],
        *,
        env: dict[str, str] | None = None,
        log_name: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        merged_env = os.environ.copy()
        if env:
            for k, v in env.items():
                if v == "":
                    merged_env.pop(k, None)
                else:
                    merged_env[k] = v
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            env=merged_env,
            check=False,
        )
        if log_name:
            (self.log_dir / log_name).write_text(
                f"CMD: {' '.join(cmd)}\nEXIT: {proc.returncode}\n"
                f"--- STDOUT ---\n{proc.stdout}\n--- STDERR ---\n{proc.stderr}\n",
                encoding="utf-8",
            )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Command failed (exit={proc.returncode}): {' '.join(cmd)}\n"
                f"stderr: {proc.stderr.strip()}\nstdout: {proc.stdout.strip()}"
            )
        return proc

    def sync_cli(self, *args: str, db: Path | None = None, log_name: str | None = None) -> Any:
        target_db = db or self.mobile_db
        proc = self.run_cmd(
            [str(self.cli_bin), "--db", str(target_db), *args],
            log_name=log_name,
        )
        return json.loads(proc.stdout)

    def psql_json(self, sql: str) -> Any:
        proc = self.run_cmd(
            self.compose_cmd(
                "exec",
                "-T",
                "runecash-db",
                "psql",
                "-U",
                "runecash_e2e",
                "-d",
                "runecash_e2e",
                "-v",
                "ON_ERROR_STOP=1",
                "-t",
                "-A",
                "-c",
                sql,
            )
        )
        raw = proc.stdout.strip() or "[]"
        return json.loads(raw)

    def psql_scalar(self, sql: str) -> str:
        proc = self.run_cmd(
            self.compose_cmd(
                "exec",
                "-T",
                "runecash-db",
                "psql",
                "-U",
                "runecash_e2e",
                "-d",
                "runecash_e2e",
                "-v",
                "ON_ERROR_STOP=1",
                "-t",
                "-A",
                "-c",
                sql,
            )
        )
        return proc.stdout.strip()

    def fetch_audit_rows(self, entity_id: str) -> list[dict[str, Any]]:
        return self.psql_json(
            "SELECT COALESCE(json_agg(row_to_json(t) ORDER BY created_at ASC, id ASC), '[]'::json) "
            "FROM (SELECT id, entity_type, entity_id, action, actor, before, after, metadata, created_at "
            f"FROM audit_log WHERE entity_id = '{entity_id}') t;"
        )

    def run_headless_tree(self, screen: str, out_name: str) -> str:
        tree_path = self.log_dir / out_name
        self.run_cmd(
            [str(self.app_bin), "--tree", str(tree_path), "--at", "0.25"],
            env={
                "RUNECASH_DB_PATH": str(self.mobile_db),
                "RUNECASH_THEME": "light",
                "RUNECASH_LANG": "en",
                "RUNECASH_START_SCREEN": screen,
            },
            log_name=f"{out_name}.log",
        )
        return tree_path.read_text(encoding="utf-8")


def _extract_mcp_json(result: Any) -> dict[str, Any]:
    if result.isError:
        raise AssertionError(f"MCP tool returned error: {result.content}")
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


def _fmt_utc_ms(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _parse_utc_ms(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def _assert_balance_parity(
    mobile_balances: list[dict[str, Any]],
    mcp_accounts: list[dict[str, Any]],
) -> None:
    mob_map = {
        b["account"]["id"]: (
            b["account"]["currency"],
            b["confirmed_balance_minor"],
            b["draft_delta_minor"],
            b["draft_count"],
        )
        for b in mobile_balances
    }
    srv_map = {
        a["id"]: (
            a["currency"],
            a["confirmed_balance_minor"],
            a["draft_delta_minor"],
            a["draft_count"],
        )
        for a in mcp_accounts
    }
    assert mob_map == srv_map, f"Account balance parity mismatch:\nmobile={mob_map}\nserver={srv_map}"


def _assert_report_parity(
    mobile_report: dict[str, Any],
    mcp_summary: dict[str, Any],
) -> None:
    mob_cur = {
        cur: {
            "income_minor": v["income_minor"],
            "expense_minor": v["expense_minor"],
            "net_minor": v["net_minor"],
        }
        for cur, v in mobile_report["by_currency"].items()
    }
    srv_cur = mcp_summary["by_currency"]
    assert mob_cur == srv_cur, f"Report summary parity mismatch:\nmobile={mob_cur}\nserver={srv_cur}"
    assert set(srv_cur.keys()) == {"RUB", "USD"}, f"Expected strictly RUB and USD, got {srv_cur.keys()}"
    for forbidden in ("total", "combined_total", "all_currencies", "total_minor"):
        assert forbidden not in mcp_summary, f"Forbidden cross-currency key '{forbidden}' in MCP summary"
        assert forbidden not in mobile_report, f"Forbidden cross-currency key '{forbidden}' in mobile report"


async def _mcp_call_ro(
    *,
    verify_tools: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    async with (
        httpx.AsyncClient(
            headers={"Authorization": f"Bearer {ANALYST_MCP_TOKEN}"},
            timeout=15.0,
        ) as http_client,
        streamable_http_client(MCP_RO_URL, http_client=http_client) as (read_s, write_s, _),
        ClientSession(read_s, write_s) as session,
    ):
        await session.initialize()
        if verify_tools:
            tools_res = await session.list_tools()
            names = {t.name for t in tools_res.tools}
            expected_read = {
                "get_accounts",
                "list_categories",
                "list_transactions",
                "get_summary",
            }
            forbidden_write = {
                "add_transaction",
                "add_transfer",
                "update_transaction",
                "delete_transaction",
            }
            assert names == expected_read, f"read_only MCP tool mismatch: {names}"
            assert names.isdisjoint(forbidden_write), f"read_only MCP exposed write tools: {names}"
        accounts = _extract_mcp_json(await session.call_tool("get_accounts", {}))
        summary = _extract_mcp_json(
            await session.call_tool("get_summary", {"group_by": "parent_category"})
        )
        return accounts, summary


def _run_step(name: str, fn: Any) -> Any:
    t0 = time.monotonic()
    try:
        res = fn()
        ms = int((time.monotonic() - t0) * 1000)
        print(f"PASS sync-e2e/{name} {ms}ms", flush=True)
        return res
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        print(f"FAIL sync-e2e/{name} {ms}ms: {exc}", file=sys.stderr, flush=True)
        raise


async def _run_async_step(name: str, coro: Any) -> Any:
    t0 = time.monotonic()
    try:
        res = await coro()
        ms = int((time.monotonic() - t0) * 1000)
        print(f"PASS sync-e2e/{name} {ms}ms", flush=True)
        return res
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        print(f"FAIL sync-e2e/{name} {ms}ms: {exc}", file=sys.stderr, flush=True)
        raise


async def run_all_journeys(h: Harness) -> None:
    state: dict[str, Any] = {}

    # -------------------------------------------------------------------------
    # Journey 1: Track C -> Mobile Offline Snapshot Bootstrap
    # -------------------------------------------------------------------------
    def journey_1() -> None:
        xlsx_path = h.work_dir / "money_keeper_export.xlsx"
        snap_path = h.work_dir / "runecash_snapshot.json"

        gen_script = """
import sys
import openpyxl

out_path = sys.argv[1]
wb = openpyxl.Workbook()

ws_rub = wb.active
ws_rub.title = "Cards RUB"
ws_rub.append(["MISA Money Keeper — Account Transaction Report"])
ws_rub.append(["Account", "Cards RUB", "Currency", "RUB"])
ws_rub.append(["Period", "12/1/2026 - 12/18/2026"])
ws_rub.append(["Opening balance", "10,000.00", "Total income", "5,000.00"])
ws_rub.append(["Total expense", "2,650.00", "Closing balance", "12,350.00"])
ws_rub.append([])
hdr = [
    "Date", "Time", "Type", "Parent Category", "Category",
    "Amount", "Balance", "Note", "Tags", "Transfer Account",
]
ws_rub.append(hdr)
# Reverse-chronological rows
ws_rub.append([
    "12/15/2026", "18:00", "Transfer out", "", "", "950.00", "12,350.00",
    "Seed FX to USD", "fx", "Cash USD",
])
ws_rub.append([
    "12/14/2026", "09:30", "Expense", "Transport", "Metro", "200.00",
    "13,300.00", "Metro pass", "commute", "",
])
ws_rub.append([
    "12/12/2026", "13:00", "Expense", "Food", "Groceries", "1,500.00",
    "13,500.00", "Seed groceries", "food", "",
])
ws_rub.append([
    "12/10/2026", "10:00", "Income", "Salary", "Main", "5,000.00",
    "15,000.00", "Seed salary", "work", "",
])
ws_rub.append([])
ws_rub.append(["Exported from MISA Money Keeper v10.4"])

ws_usd = wb.create_sheet("Cash USD")
ws_usd.append(["MISA Money Keeper — Account Transaction Report"])
ws_usd.append(["Account", "Cash USD", "Currency", "USD"])
ws_usd.append(["Period", "12/1/2026 - 12/18/2026"])
ws_usd.append(["Opening balance", "200.00", "Total income", "10.00"])
ws_usd.append(["Total expense", "12.50", "Closing balance", "197.50"])
ws_usd.append([])
ws_usd.append(hdr)
ws_usd.append([
    "12/16/2026", "12:00", "Expense", "Food", "Groceries", "12.50",
    "197.50", "USD snack", "travel", "",
])
ws_usd.append([
    "12/15/2026", "18:00", "Transfer in", "", "", "10.00",
    "210.00", "Seed FX to USD", "fx", "Cards RUB",
])
ws_usd.append([])
ws_usd.append(["Exported from MISA Money Keeper v10.4"])

wb.save(out_path)
"""
        cat_map_path = h.work_dir / "category_map.json"
        clean_uv_env = {"VIRTUAL_ENV": ""}
        h.run_cmd(
            ["uv", "run", "--directory", str(h.tools_dir), "python", "-c", gen_script, str(xlsx_path)],
            env=clean_uv_env,
            log_name="j1-generate-xlsx.log",
        )
        h.run_cmd(
            [
                "uv",
                "run",
                "--directory",
                str(h.tools_dir),
                "mk-to-runecash",
                "extract-categories",
                str(xlsx_path),
                "--out",
                str(cat_map_path),
            ],
            env=clean_uv_env,
            log_name="j1-mk-extract-categories.log",
        )
        h.run_cmd(
            [
                "uv",
                "run",
                "--directory",
                str(h.tools_dir),
                "mk-to-runecash",
                "convert",
                "--map",
                str(cat_map_path),
                "--tz",
                "UTC",
                "--out",
                str(snap_path),
                str(xlsx_path),
            ],
            env=clean_uv_env,
            log_name="j1-mk-convert.log",
        )

        snap = json.loads(snap_path.read_text(encoding="utf-8"))
        assert snap["schema_version"] == 1
        assert len(snap["accounts"]) == 2
        assert len(snap["transactions"]) == 6

        init_out = h.sync_cli("init-db", log_name="j1-init-db.json")
        assert init_out["schema_version"] == 3, f"expected schema v3, got {init_out}"
        assert init_out["journal_mode"].lower() == "wal"

        imp_out = h.sync_cli("import-snapshot", str(snap_path), log_name="j1-import.json")
        expected_imp = len(snap["accounts"]) + len(snap["categories"]) + len(snap["transactions"])
        assert imp_out["applied"] == expected_imp

        balances = h.sync_cli("balances", log_name="j1-balances.json")
        by_name = {b["account"]["name"]: b for b in balances}
        assert by_name["Cards RUB"]["confirmed_balance_minor"] == 1_235_000, by_name
        assert by_name["Cash USD"]["confirmed_balance_minor"] == 19_750, by_name

        report = h.sync_cli("reports", log_name="j1-reports.json")
        assert report["by_currency"]["RUB"]["income_minor"] == 500_000
        assert report["by_currency"]["RUB"]["expense_minor"] == 170_000
        assert report["by_currency"]["RUB"]["net_minor"] == 330_000
        assert report["by_currency"]["USD"]["income_minor"] == 0
        assert report["by_currency"]["USD"]["expense_minor"] == 1_250
        assert report["by_currency"]["USD"]["net_minor"] == -1_250

        state["rub_account_id"] = by_name["Cards RUB"]["account"]["id"]
        state["usd_account_id"] = by_name["Cash USD"]["account"]["id"]
        cat_by_name = {c["name"]: c for c in snap["categories"]}
        state["groceries_cat_id"] = cat_by_name["Groceries"]["id"]
        state["salary_cat_id"] = cat_by_name["Main"]["id"]
        state["initial_snap"] = snap

    _run_step("1_track_c_offline_snapshot_bootstrap", journey_1)

    # -------------------------------------------------------------------------
    # Journey 2: Offline Local Operations
    # -------------------------------------------------------------------------
    def journey_2() -> None:
        exp = h.sync_cli(
            "create-tx",
            "--account",
            state["rub_account_id"],
            "--category",
            state["groceries_cat_id"],
            "--type",
            "expense",
            "--amount-minor",
            "35000",
            "--note",
            "Offline coffee",
            "--tags",
            "coffee,offline",
            "--occurred-at",
            "2026-12-19T08:00:00.000Z",
            "--updated-at",
            "2026-12-19T08:00:00.000Z",
            log_name="j2-expense.json",
        )
        inc = h.sync_cli(
            "create-tx",
            "--account",
            state["rub_account_id"],
            "--category",
            state["salary_cat_id"],
            "--type",
            "income",
            "--amount-minor",
            "200000",
            "--note",
            "Offline bonus",
            "--occurred-at",
            "2026-12-19T08:10:00.000Z",
            "--updated-at",
            "2026-12-19T08:10:00.000Z",
            log_name="j2-income.json",
        )
        xfer = h.sync_cli(
            "create-transfer",
            "--from-account",
            state["rub_account_id"],
            "--to-account",
            state["usd_account_id"],
            "--from-amount-minor",
            "95000",
            "--to-amount-minor",
            "1000",
            "--note",
            "Offline FX transfer",
            "--tags",
            "fx",
            "--occurred-at",
            "2026-12-19T08:20:00.000Z",
            "--updated-at",
            "2026-12-19T08:20:00.000Z",
            log_name="j2-transfer.json",
        )
        draft = h.sync_cli(
            "create-tx",
            "--account",
            state["rub_account_id"],
            "--category",
            state["groceries_cat_id"],
            "--type",
            "expense",
            "--amount-minor",
            "45000",
            "--status",
            "draft",
            "--note",
            "Offline draft receipt",
            "--occurred-at",
            "2026-12-19T08:30:00.000Z",
            "--updated-at",
            "2026-12-19T08:30:00.000Z",
            log_name="j2-draft.json",
        )

        balances = h.sync_cli("balances", log_name="j2-balances.json")
        by_id = {b["account"]["id"]: b for b in balances}
        assert by_id[state["rub_account_id"]]["confirmed_balance_minor"] == 1_305_000, by_id
        assert by_id[state["rub_account_id"]]["draft_delta_minor"] == -45_000, by_id
        assert by_id[state["rub_account_id"]]["draft_count"] == 1, by_id
        assert by_id[state["usd_account_id"]]["confirmed_balance_minor"] == 20_750, by_id

        state["offline_expense_tx"] = exp
        state["offline_income_tx"] = inc
        state["offline_transfer"] = xfer
        state["offline_draft_tx"] = draft

    _run_step("2_offline_local_operations", journey_2)

    # -------------------------------------------------------------------------
    # Journey 3: First Online Bootstrap Sync (through Caddy Reverse Proxy)
    # -------------------------------------------------------------------------
    def journey_3() -> None:
        with httpx.Client(base_url=PROXY_URL, timeout=15.0) as proxy:
            h_resp = proxy.get("/api/v1/health")
            assert h_resp.status_code == 200, h_resp.text
            assert h_resp.json()["status"] == "ok"
            assert h_resp.json()["protocol_version"] == 1

            for method, path in (
                ("GET", "/api/v1/accounts"),
                ("GET", "/api/v1/categories"),
                ("POST", "/api/v1/transactions"),
                ("GET", "/api/v1/analytics/summary"),
            ):
                blocked = proxy.request(
                    method,
                    path,
                    headers={"Authorization": f"Bearer {HERMES_API_TOKEN}"},
                )
                assert blocked.status_code == 403, f"{method} {path} -> {blocked.status_code}"
                assert blocked.json()["error"]["code"] == "route_not_exposed", blocked.text

        first_sync = h.sync_cli(
            "sync-now",
            "--url",
            PROXY_URL,
            "--token",
            MOBILE_TOKEN,
            "--device-id",
            DEVICE_ID,
            "--bootstrap",
            log_name="j3-sync-first.json",
        )
        expected_accounts = 2
        expected_categories = len(state["initial_snap"]["categories"])
        expected_txs = 6 + 5  # 6 snapshot + 1 exp + 1 inc + 2 transfer legs + 1 draft
        total_entities = expected_accounts + expected_categories + expected_txs

        assert first_sync["push"]["applied"] == total_entities, first_sync
        assert first_sync["push"]["rejected"] == 0, first_sync
        assert first_sync["clock_skew_warning"] is False, first_sync

        assert int(h.psql_scalar("SELECT COUNT(*) FROM accounts")) == expected_accounts
        assert int(h.psql_scalar("SELECT COUNT(*) FROM categories")) == expected_categories
        assert int(h.psql_scalar("SELECT COUNT(*) FROM transactions")) == expected_txs
        transfer_groups = int(
            h.psql_scalar(
                "SELECT COUNT(DISTINCT transfer_group_id) FROM transactions "
                "WHERE transfer_group_id IS NOT NULL"
            )
        )
        assert transfer_groups == 2

        # Second sync with --bootstrap must be 100% idempotent noop with zero duplicates
        second_sync = h.sync_cli(
            "sync-now",
            "--bootstrap",
            log_name="j3-sync-second-noop.json",
        )
        assert second_sync["push"]["applied"] == 0, second_sync
        assert second_sync["push"]["noop"] == total_entities, second_sync
        assert second_sync["push"]["rejected"] == 0, second_sync
        assert int(h.psql_scalar("SELECT COUNT(*) FROM transactions")) == expected_txs

    _run_step("3_first_online_bootstrap_sync_via_caddy", journey_3)

    # -------------------------------------------------------------------------
    # Journey 4: MCP Agent Reports & Parity (read_only + read_write Hermes)
    # -------------------------------------------------------------------------
    async def journey_4() -> None:
        ro_accounts, ro_summary = await _mcp_call_ro(verify_tools=True)
        mob_balances = h.sync_cli("balances", log_name="j4-mobile-balances.json")
        mob_reports = h.sync_cli("reports", log_name="j4-mobile-reports.json")
        _assert_balance_parity(mob_balances, ro_accounts["accounts"])
        _assert_report_parity(mob_reports, ro_summary)

        async with (
            httpx.AsyncClient(
                headers={"Authorization": f"Bearer {HERMES_MCP_TOKEN}"},
                timeout=15.0,
            ) as http_client,
            streamable_http_client(MCP_RW_URL, http_client=http_client) as (read_s, write_s, _),
            ClientSession(read_s, write_s) as rw_session,
        ):
            await rw_session.initialize()
            rw_tools = await rw_session.list_tools()
            tools_by_name = {t.name: t for t in rw_tools.tools}
            write_tools = {
                "add_transaction",
                "add_transfer",
                "update_transaction",
                "delete_transaction",
            }
            assert write_tools.issubset(tools_by_name.keys()), tools_by_name.keys()
            for wname in write_tools:
                props = set(tools_by_name[wname].inputSchema.get("properties", {}).keys())
                assert "origin" not in props and "actor" not in props, (wname, props)

            # 4a. Default add_transaction -> status=confirmed, origin=agent:hermes
            confirmed_idem = "019b3500-0000-7000-8000-00000000e201"
            confirmed_args = {
                "idempotency_key": confirmed_idem,
                "account_id": state["rub_account_id"],
                "category_id": state["groceries_cat_id"],
                "type": "expense",
                "amount_minor": 30_000,
                "occurred_at": "2026-12-19T09:00:00.000Z",
                "note": "Hermes confirmed lunch",
                "tags": ["lunch"],
            }
            res_conf = _extract_mcp_json(await rw_session.call_tool("add_transaction", confirmed_args))
            assert res_conf["transaction"]["status"] == "confirmed", res_conf
            assert res_conf["transaction"]["origin"] == "agent:hermes", res_conf
            state["hermes_confirmed_tx"] = res_conf["transaction"]

            # 4b. Idempotency replay with same idempotency_key -> zero duplicate rows
            before_count = int(h.psql_scalar("SELECT COUNT(*) FROM transactions"))
            res_replay = _extract_mcp_json(await rw_session.call_tool("add_transaction", confirmed_args))
            assert res_replay["transaction"]["id"] == confirmed_idem
            assert int(h.psql_scalar("SELECT COUNT(*) FROM transactions")) == before_count

            # 4c. Explicit draft add_transaction
            draft_idem = "019b3500-0000-7000-8000-00000000e202"
            res_draft = _extract_mcp_json(
                await rw_session.call_tool(
                    "add_transaction",
                    {
                        "idempotency_key": draft_idem,
                        "account_id": state["rub_account_id"],
                        "category_id": state["groceries_cat_id"],
                        "type": "expense",
                        "amount_minor": 25_000,
                        "occurred_at": "2026-12-19T09:05:00.000Z",
                        "note": "Hermes draft taxi",
                        "status": "draft",
                    },
                )
            )
            assert res_draft["transaction"]["status"] == "draft", res_draft
            assert res_draft["transaction"]["origin"] == "agent:hermes", res_draft

            # 4d. Cross-currency add_transfer via Hermes
            xfer_idem = "019b3500-0000-7000-8000-00000000e203"
            res_xfer = _extract_mcp_json(
                await rw_session.call_tool(
                    "add_transfer",
                    {
                        "idempotency_key": xfer_idem,
                        "from_account_id": state["rub_account_id"],
                        "to_account_id": state["usd_account_id"],
                        "from_amount_minor": 47_500,
                        "to_amount_minor": 500,
                        "occurred_at": "2026-12-19T09:10:00.000Z",
                        "note": "Hermes FX transfer",
                        "tags": ["fx"],
                    },
                )
            )
            assert res_xfer["transfer_out"]["origin"] == "agent:hermes", res_xfer
            assert res_xfer["transfer_in"]["origin"] == "agent:hermes", res_xfer
            assert res_xfer["transfer_out"]["category_id"] is None
            assert res_xfer["transfer_in"]["category_id"] is None

    await _run_async_step("4_mcp_agent_reports_and_writes", journey_4)

    # -------------------------------------------------------------------------
    # Journey 5: Server -> Mobile Pull + Headless Rune UI Proof
    # -------------------------------------------------------------------------
    async def journey_5() -> None:
        pull_sync = h.sync_cli("sync-now", log_name="j5-sync-pull.json")
        assert pull_sync["pull"]["applied"] >= 4, pull_sync

        ro_accounts, ro_summary = await _mcp_call_ro(verify_tools=False)
        mob_balances = h.sync_cli("balances", log_name="j5-mobile-balances.json")
        mob_reports = h.sync_cli("reports", log_name="j5-mobile-reports.json")
        _assert_balance_parity(mob_balances, ro_accounts["accounts"])
        _assert_report_parity(mob_reports, ro_summary)

        by_id = {b["account"]["id"]: b for b in mob_balances}
        assert by_id[state["rub_account_id"]]["confirmed_balance_minor"] == 1_227_500, by_id
        assert by_id[state["rub_account_id"]]["draft_delta_minor"] == -70_000, by_id
        assert by_id[state["rub_account_id"]]["draft_count"] == 2, by_id
        assert by_id[state["usd_account_id"]]["confirmed_balance_minor"] == 21_250, by_id

        # Headless Rune UI proof on synced SQLite DB
        history_tree = h.run_headless_tree("history", "j5-history-tree.json")
        assert "badge-origin-hermes" in history_tree, (
            "missing compact hermes origin badge in Rune History tree"
        )
        assert "badge-origin-mobile" not in history_tree, "mobile origin badge MUST remain hidden"
        assert "badge-draft-" in history_tree, "missing draft badge in Rune History tree"
        assert "Hermes confirmed lunch" in history_tree, "synced Hermes tx missing in Rune History tree"

        accounts_tree = h.run_headless_tree("accounts", "j5-accounts-tree.json")
        assert "12 275 ₽" in accounts_tree, "expected RUB confirmed balance 12 275 ₽ in Rune Accounts tree"
        assert "212.50 $" in accounts_tree, "expected USD confirmed balance 212.50 $ in Rune Accounts tree"
        assert "−700 ₽" in accounts_tree, "expected pending RUB draft delta −700 ₽ in Rune Accounts tree"

        reports_tree = h.run_headless_tree("reports", "j5-reports-tree.json")
        assert "report-currency-RUB" in reports_tree, "RUB report section missing in Rune Reports tree"
        assert "report-currency-USD" in reports_tree, "USD report section missing in Rune Reports tree"
        assert "+7 000 ₽" in reports_tree, "expected RUB income +7 000 ₽ in Rune Reports tree"
        assert "−2 350 ₽" in reports_tree, "expected RUB expense −2 350 ₽ in Rune Reports tree"
        assert "−12.50 $" in reports_tree, "expected USD expense −12.50 $ in Rune Reports tree"
        assert "Combined Total" not in reports_tree and "All Currencies" not in reports_tree

    await _run_async_step("5_server_to_mobile_pull_and_headless_rune_ui", journey_5)

    # -------------------------------------------------------------------------
    # Journey 6: LWW Conflict Resolution & audit_log (conflict_superseded)
    # -------------------------------------------------------------------------
    async def journey_6() -> None:
        # 6a. Client-wins conflict: edit synced mobile tx with newer updated_at
        target_client_win_id = state["offline_expense_tx"]["id"]
        newer_ts = _fmt_utc_ms(datetime.now(UTC) + timedelta(seconds=2))
        h.sync_cli(
            "update-tx",
            "--id",
            target_client_win_id,
            "--amount-minor",
            "36000",
            "--note",
            "Mobile client-wins edit",
            "--updated-at",
            newer_ts,
            log_name="j6a-mobile-edit.json",
        )
        cw_sync = h.sync_cli("sync-now", log_name="j6a-sync.json")
        assert cw_sync["push"]["applied"] == 1, cw_sync
        assert cw_sync["push"]["superseded"] == 0, cw_sync

        cw_audits = h.fetch_audit_rows(target_client_win_id)
        cw_conflicts = [a for a in cw_audits if a["action"] == "conflict_superseded"]
        assert len(cw_conflicts) == 1, cw_audits
        assert cw_conflicts[0]["metadata"]["winner"] == "client", cw_conflicts[0]
        assert cw_conflicts[0]["before"]["note"] == "Offline coffee", cw_conflicts[0]
        assert cw_conflicts[0]["before"]["amount_minor"] == 35_000, cw_conflicts[0]
        assert cw_conflicts[0]["after"]["note"] == "Mobile client-wins edit", cw_conflicts[0]
        assert cw_conflicts[0]["after"]["amount_minor"] == 36_000, cw_conflicts[0]

        # 6b. Server-wins (superseded) + repair-pull convergence:
        # Edit synced Hermes tx on server via Hermes MCP (assigning newer server updated_at & server_seq)
        target_srv_win_id = state["hermes_confirmed_tx"]["id"]
        async with (
            httpx.AsyncClient(
                headers={"Authorization": f"Bearer {HERMES_MCP_TOKEN}"},
                timeout=15.0,
            ) as http_client,
            streamable_http_client(MCP_RW_URL, http_client=http_client) as (read_s, write_s, _),
            ClientSession(read_s, write_s) as rw_session,
        ):
            await rw_session.initialize()
            upd = _extract_mcp_json(
                await rw_session.call_tool(
                    "update_transaction",
                    {
                        "transaction_id": target_srv_win_id,
                        "amount_minor": 31_000,
                        "note": "Hermes server-wins edit",
                    },
                )
            )
        server_win_ts = upd["transaction"]["updated_at"]

        # First pull so mobile's last_synced_seq >= server_seq of Hermes's winning update;
        # then write an OLDER local edit so push returns superseded with server_seq <= last_synced_seq,
        # exercising BOTH server-wins LWW audit logging AND repair-pull convergence!
        h.sync_cli("sync-now", log_name="j6b-sync-advance-cursor.json")
        older_ts = _fmt_utc_ms(_parse_utc_ms(server_win_ts) - timedelta(seconds=10))
        h.sync_cli(
            "update-tx",
            "--id",
            target_srv_win_id,
            "--amount-minor",
            "29000",
            "--note",
            "Stale mobile losing edit",
            "--updated-at",
            older_ts,
            log_name="j6b-stale-mobile-edit.json",
        )
        sw_sync = h.sync_cli("sync-now", log_name="j6b-sync-superseded-repair.json")
        assert sw_sync["push"]["superseded"] == 1, sw_sync
        assert sw_sync["push"]["min_superseded_seq"] is not None, sw_sync
        assert sw_sync["pull"]["applied"] >= 1, sw_sync

        # Verify audit_log preserved the full losing client version
        sw_audits = h.fetch_audit_rows(target_srv_win_id)
        sw_conflicts = [a for a in sw_audits if a["action"] == "conflict_superseded"]
        assert len(sw_conflicts) == 1, sw_audits
        assert sw_conflicts[0]["metadata"]["winner"] == "server", sw_conflicts[0]
        assert sw_conflicts[0]["before"]["note"] == "Stale mobile losing edit", sw_conflicts[0]
        assert sw_conflicts[0]["before"]["amount_minor"] == 29_000, sw_conflicts[0]
        assert sw_conflicts[0]["after"]["note"] == "Hermes server-wins edit", sw_conflicts[0]
        assert sw_conflicts[0]["after"]["amount_minor"] == 31_000, sw_conflicts[0]

        # Verify mobile SQLite converged cleanly to the winning server version
        with sqlite3.connect(h.mobile_db) as con:
            row = con.execute(
                "SELECT amount_minor, note, updated_at FROM transactions WHERE id = ?",
                (target_srv_win_id,),
            ).fetchone()
        assert row == (31_000, "Hermes server-wins edit", server_win_ts), f"repair-pull failed: {row}"

    await _run_async_step("6_lww_conflict_resolution_and_audit_log", journey_6)

    # -------------------------------------------------------------------------
    # Journey 7: Category Tombstone Cross-Half Compatibility (L-1 / D-016)
    #   Direction A: Server -> Mobile Pull onto an ALREADY-POPULATED mobile DB
    #                (soft-deleted child + reparented/narrowed root) + snapshot round-trip
    #   Direction B: Mobile -> Server Push on an ALREADY-SYNCED DB
    #                (soft-deleted child + reparented/narrowed root co-batched without deadlock)
    # -------------------------------------------------------------------------
    def journey_7() -> None:
        headers = {"Authorization": f"Bearer {HERMES_API_TOKEN}"}
        dest_root_id = "019b3500-0000-7000-8000-00000000e700"
        root_id = "019b3500-0000-7000-8000-00000000e701"
        child_id = "019b3500-0000-7000-8000-00000000e702"
        push_dest_id = "019b3500-0000-7000-8000-00000000e710"
        push_root_id = "019b3500-0000-7000-8000-00000000e711"
        push_child_id = "019b3500-0000-7000-8000-00000000e712"

        with httpx.Client(base_url=API_URL, timeout=15.0) as api:
            for cid, pid, name, kind in (
                (dest_root_id, None, "Dest Root L1", "expense"),
                (root_id, None, "Mixed Root L1", "both"),
                (child_id, root_id, "Old Bonus L1", "income"),
                (push_dest_id, None, "Mobile Push Dest", "expense"),
                (push_root_id, None, "Mobile Push Root", "both"),
                (push_child_id, push_root_id, "Mobile Push Child", "income"),
            ):
                resp = api.post(
                    "/api/v1/categories",
                    headers=headers,
                    json={"id": cid, "parent_id": pid, "name": name, "kind": kind},
                )
                assert resp.status_code == 201, resp.text

        # Sync first so mobile SQLite is ALREADY POPULATED with active trees for both directions.
        seed_sync = h.sync_cli("sync-now", log_name="j7-sync-seed-active.json")
        assert seed_sync["pull"]["applied"] >= 6, seed_sync

        # Direction A: Server soft-deletes child_id, then narrows + reparents root_id under dest_root_id
        with httpx.Client(base_url=API_URL, timeout=15.0) as api:
            r3 = api.delete(f"/api/v1/categories/{child_id}", headers=headers)
            assert r3.status_code == 200, r3.text
            r4 = api.patch(
                f"/api/v1/categories/{root_id}",
                headers=headers,
                json={"kind": "expense", "parent_id": dest_root_id},
            )
            assert r4.status_code == 200, r4.text

        # Mobile pull onto already-populated DB must succeed cleanly with zero errors (F-1)
        l1_sync = h.sync_cli("sync-now", log_name="j7-sync-l1-pull.json")
        assert l1_sync["pull"]["applied"] >= 2, l1_sync

        with sqlite3.connect(h.mobile_db) as con:
            r_row = con.execute(
                "SELECT parent_id, kind, deleted_at FROM categories WHERE id = ?", (root_id,)
            ).fetchone()
            c_row = con.execute(
                "SELECT parent_id, kind, deleted_at FROM categories WHERE id = ?", (child_id,)
            ).fetchone()
        assert r_row == (dest_root_id, "expense", None), r_row
        assert c_row is not None and c_row[0] == root_id and c_row[1] == "income" and c_row[2] is not None

        # Direction B: On mobile, soft-delete push_child_id AND narrow+reparent push_root_id
        # under push_dest_id via snapshot import, then sync-now must co-batch and apply BOTH
        # on the server with zero deadlock (F-2 / BUG_0003)!
        now_del = _fmt_utc_ms(datetime.now(UTC) + timedelta(seconds=3))
        now_rep = _fmt_utc_ms(datetime.now(UTC) + timedelta(seconds=4))
        mob_snap_path = h.work_dir / "j7_mobile_push_delta.json"
        mob_snap_path.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "exported_at": now_rep,
                    "source": "runecash_e2e",
                    "accounts": [],
                    "categories": [
                        {
                            "id": push_root_id,
                            "parent_id": push_dest_id,
                            "name": "Mobile Push Root",
                            "kind": "expense",
                            "color": None,
                            "icon": None,
                            "updated_at": now_rep,
                            "deleted_at": None,
                        },
                        {
                            "id": push_child_id,
                            "parent_id": push_root_id,
                            "name": "Mobile Push Child",
                            "kind": "income",
                            "color": None,
                            "icon": None,
                            "updated_at": now_del,
                            "deleted_at": now_del,
                        },
                    ],
                    "transactions": [],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        imp_delta = h.sync_cli("import-snapshot", str(mob_snap_path), log_name="j7-mobile-import-delta.json")
        assert imp_delta["applied"] == 2, imp_delta

        push_sync = h.sync_cli("sync-now", log_name="j7-sync-l1-push.json")
        assert push_sync["push"]["applied"] == 2, push_sync
        assert push_sync["push"]["rejected"] == 0, push_sync

        pg_cats = h.psql_json(
            "SELECT COALESCE(json_agg(row_to_json(t)), '[]'::json) "
            "FROM (SELECT id::text, parent_id::text, kind, deleted_at FROM categories "
            f"WHERE id IN ('{push_root_id}', '{push_child_id}')) t;"
        )
        pg_map = {row["id"]: row for row in pg_cats}
        assert pg_map[push_root_id]["parent_id"] == push_dest_id, pg_map
        assert pg_map[push_root_id]["kind"] == "expense", pg_map
        assert pg_map[push_child_id]["deleted_at"] is not None, pg_map

        # Full snapshot export + fresh DB import round-trip must succeed cleanly
        rt_snap = h.work_dir / "l1_roundtrip_snapshot.json"
        rt_db = h.work_dir / "l1_fresh.db"
        h.sync_cli("export-snapshot", str(rt_snap), log_name="j7-export.json")
        h.sync_cli("init-db", db=rt_db, log_name="j7-fresh-init.json")
        imp = h.sync_cli("import-snapshot", str(rt_snap), db=rt_db, log_name="j7-fresh-import.json")
        assert imp["applied"] > 0, imp

        with sqlite3.connect(rt_db) as con:
            c_fresh = con.execute(
                "SELECT parent_id, kind, deleted_at FROM categories WHERE id = ?", (child_id,)
            ).fetchone()
        assert (
            c_fresh is not None
            and c_fresh[0] == root_id
            and c_fresh[1] == "income"
            and c_fresh[2] is not None
        )

    _run_step("7_category_tombstone_l1_cross_half_compat", journey_7)

    # -------------------------------------------------------------------------
    # Journey 8: Docker Container Restart & Resilience
    # -------------------------------------------------------------------------
    async def journey_8() -> None:
        h.run_cmd(
            h.compose_cmd("restart", "runecash-api", "runecash-db"),
            log_name="j8-docker-restart.log",
        )

        # Wait until /api/v1/health is healthy again through Caddy
        deadline = time.monotonic() + 45.0
        healthy = False
        with httpx.Client(base_url=PROXY_URL, timeout=5.0) as proxy:
            while time.monotonic() < deadline:
                try:
                    resp = proxy.get("/api/v1/health")
                    if resp.status_code == 200 and resp.json().get("status") == "ok":
                        healthy = True
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(0.5)
        assert healthy, "runecash-api did not return healthy after container restart"

        # Add another offline expense on mobile, sync, and verify full persistence via MCP
        post_tx = h.sync_cli(
            "create-tx",
            "--account",
            state["rub_account_id"],
            "--category",
            state["groceries_cat_id"],
            "--type",
            "expense",
            "--amount-minor",
            "15000",
            "--note",
            "Post-restart expense",
            "--occurred-at",
            "2026-12-19T12:00:00.000Z",
            log_name="j8-post-restart-tx.json",
        )
        res_sync = h.sync_cli("sync-now", log_name="j8-sync-after-restart.json")
        assert res_sync["push"]["applied"] == 1, res_sync
        assert res_sync["push"]["rejected"] == 0, res_sync

        ro_accounts, ro_summary = await _mcp_call_ro(verify_tools=False)
        mob_balances = h.sync_cli("balances", log_name="j8-mobile-balances.json")
        mob_reports = h.sync_cli("reports", log_name="j8-mobile-reports.json")
        _assert_balance_parity(mob_balances, ro_accounts["accounts"])
        _assert_report_parity(mob_reports, ro_summary)

        # Confirm exact post-restart RUB confirmed balance:
        # 1_227_500 - 1_000 (client-wins 35k->36k) - 1_000 (server-wins 30k->31k) - 15_000 = 1_210_500
        by_id = {b["account"]["id"]: b for b in mob_balances}
        assert by_id[state["rub_account_id"]]["confirmed_balance_minor"] == 1_210_500, by_id
        assert by_id[state["usd_account_id"]]["confirmed_balance_minor"] == 21_250, by_id
        assert int(h.psql_scalar(f"SELECT COUNT(*) FROM transactions WHERE id = '{post_tx['id']}'")) == 1

    await _run_async_step("8_docker_restart_and_resilience", journey_8)
    print("PASS sync-e2e/all_8_journeys", flush=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="RuneCash two-halves Sync E2E suite")
    parser.add_argument("--repo-root", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    parser.add_argument("--log-dir", type=Path, required=True)
    parser.add_argument("--project-name", required=True)
    parser.add_argument("--cli-bin", type=Path, required=True)
    parser.add_argument("--app-bin", type=Path, required=True)
    args = parser.parse_args()

    harness = Harness(
        repo_root=args.repo_root,
        work_dir=args.work_dir,
        log_dir=args.log_dir,
        project_name=args.project_name,
        cli_bin=args.cli_bin,
        app_bin=args.app_bin,
    )
    asyncio.run(run_all_journeys(harness))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
