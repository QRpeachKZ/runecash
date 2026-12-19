"""E2E tests for contracts/scenarios/mcp_security.json and all 8 live MCP tools."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import httpx
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from tests.e2e.conftest import (
    MCP_RO_URL,
    MCP_RW_URL,
    TOKENS,
    auth_headers,
    compose_cmd,
    fetch_audit_rows,
    load_scenario,
)


def _extract_tool_json(result: Any) -> dict[str, Any]:
    assert not result.isError, f"MCP tool call failed: {result.content}"
    if result.structuredContent is not None:
        return result.structuredContent
    return json.loads(result.content[0].text)


def test_mcp_startup_fail_fast_invalid_and_mismatched_origin() -> None:
    fixture = load_scenario("mcp_security.json")
    s = next(x for x in fixture["scenarios"] if x["id"] == "mcp_startup_fail_fast_invalid_origin")

    for case in s["cases"]:
        token_alias = case.get("token_alias", "hermes_rw")
        proc = subprocess.run(
            compose_cmd(
                "exec",
                "-T",
                "-e",
                f"RUNECASH_MCP_ORIGIN={case['env_origin']}",
                "-e",
                f"RUNECASH_API_TOKEN={TOKENS[token_alias]}",
                "-e",
                "RUNECASH_MCP_PERMISSIONS=read_write",
                "runecash-mcp-hermes",
                "python",
                "-m",
                "runecash_mcp",
                "--check-only",
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        if case["expected_exit_nonzero"]:
            assert proc.returncode != 0, f"Expected fail-fast for case={case}"
        else:
            assert proc.returncode == 0, f"Expected startup OK for case={case}: {proc.stderr}"

    # Also verify mismatched permissions fails fast (read_write MCP with read_only token)
    perm_proc = subprocess.run(
        compose_cmd(
            "exec",
            "-T",
            "-e",
            "RUNECASH_MCP_ORIGIN=agent:analyst",
            "-e",
            f"RUNECASH_API_TOKEN={TOKENS['analyst_ro']}",
            "-e",
            "RUNECASH_MCP_PERMISSIONS=read_write",
            "runecash-mcp-readonly",
            "python",
            "-m",
            "runecash_mcp",
            "--check-only",
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert perm_proc.returncode != 0


@pytest.mark.asyncio
async def test_mcp_tool_schemas_read_only_omission_and_all_8_tools(
    api_client: httpx.Client,
) -> None:
    mcp_fixture = load_scenario("mcp_security.json")
    dom_fixture = load_scenario("domain_invariants.json")
    scenarios = {s["id"]: s for s in mcp_fixture["scenarios"]}

    # Seed two accounts (RUB & USD) and 2-level categories via API
    for acc in dom_fixture["per_currency_aggregation"]["accounts"]:
        r = api_client.post("/api/v1/accounts", headers=auth_headers("hermes_rw"), json=acc)
        assert r.status_code == 201
    for cat in dom_fixture["categories"]["valid_tree"]:
        r = api_client.post("/api/v1/categories", headers=auth_headers("hermes_rw"), json=cat)
        assert r.status_code == 201

    # 1. Verify read_only MCP instance omits write tools completely
    s_ro = scenarios["read_only_mcp_omits_write_tools"]
    async with (
        streamable_http_client(MCP_RO_URL) as (read_s, write_s, _),
        ClientSession(read_s, write_s) as ro_session,
    ):
        await ro_session.initialize()
        ro_tools = await ro_session.list_tools()
        ro_names = {t.name for t in ro_tools.tools}
        assert ro_names == set(s_ro["expected_registered_tools"])
        assert ro_names.isdisjoint(set(s_ro["expected_omitted_tools"]))

    # Direct API write with read_only token -> 403 insufficient_permissions
    ro_write = api_client.post(
        "/api/v1/transactions",
        headers=auth_headers("analyst_ro"),
        json={
            "idempotency_key": "019b3500-0000-7000-8000-000000003999",
            "account_id": "019b3500-0000-7000-8000-000000000001",
            "type": "expense",
            "amount_minor": 1000,
            "occurred_at": "2026-12-19T12:00:00.000Z",
        },
    )
    assert ro_write.status_code == s_ro["direct_api_write_expected_http"]
    assert ro_write.json()["error"]["code"] == s_ro["direct_api_write_expected_error_code"]

    # 2. API rejects origin spoofing (403 origin_mismatch)
    s_spoof = scenarios["api_rejects_origin_spoofing"]
    spoof_resp = api_client.post(
        "/api/v1/transactions",
        headers=auth_headers(s_spoof["token_alias"]),
        json=s_spoof["request_payload"],
    )
    assert spoof_resp.status_code == s_spoof["expected_http_status"]
    assert spoof_resp.json()["error"]["code"] == s_spoof["expected_error_code"]

    # 3. Verify read_write MCP instance: tool schemas omit origin/actor, execute all 8 tools
    s_schema = scenarios["mcp_write_tool_schemas_omit_origin_parameter"]
    s_writes = scenarios["agent_write_confirmed_default_and_explicit_draft"]
    s_idem = scenarios["idempotency_key_replay_and_conflict"]

    async with (
        streamable_http_client(MCP_RW_URL) as (read_s, write_s, _),
        ClientSession(read_s, write_s) as rw_session,
    ):
        await rw_session.initialize()
        rw_tools = await rw_session.list_tools()
        tools_by_name = {t.name: t for t in rw_tools.tools}
        expected_all = set(s_ro["expected_registered_tools"]) | set(s_schema["write_tools"])
        assert set(tools_by_name.keys()) == expected_all

        for wname in s_schema["write_tools"]:
            props = set(tools_by_name[wname].inputSchema.get("properties", {}).keys())
            for forbidden in s_schema["forbidden_parameters"]:
                assert forbidden not in props, f"{wname} must not expose {forbidden}"

        # Default write -> confirmed
        dw = s_writes["default_write"]
        res_dw = _extract_tool_json(
            await rw_session.call_tool(
                "add_transaction",
                {
                    "idempotency_key": dw["idempotency_key"],
                    "account_id": dw["account_id"],
                    "category_id": dw["category_id"],
                    "type": dw["type"],
                    "amount_minor": dw["amount_minor"],
                    "occurred_at": dw["occurred_at"],
                    "note": dw["note"],
                },
            )
        )
        assert res_dw["transaction"]["status"] == dw["expected_status"]
        assert res_dw["transaction"]["origin"] == dw["expected_origin"]
        dw_audits = fetch_audit_rows(dw["idempotency_key"])
        assert len(dw_audits) == 1
        assert dw_audits[0]["actor"] == dw["expected_audit_actor"]

        # Explicit draft write -> draft
        ew = s_writes["explicit_draft_write"]
        res_ew = _extract_tool_json(
            await rw_session.call_tool(
                "add_transaction",
                {
                    "idempotency_key": ew["idempotency_key"],
                    "account_id": ew["account_id"],
                    "category_id": ew["category_id"],
                    "type": ew["type"],
                    "amount_minor": ew["amount_minor"],
                    "occurred_at": ew["occurred_at"],
                    "note": ew["note"],
                    "status": ew["status"],
                },
            )
        )
        assert res_ew["transaction"]["status"] == ew["expected_status"]
        assert res_ew["transaction"]["origin"] == ew["expected_origin"]

        # Add a USD confirmed expense to test multi-currency get_summary via MCP
        _extract_tool_json(
            await rw_session.call_tool(
                "add_transaction",
                {
                    "idempotency_key": "019b3500-0000-7000-8000-000000003150",
                    "account_id": "019b3500-0000-7000-8000-000000000002",
                    "category_id": "019b3500-0000-7000-8000-000000000101",
                    "type": "expense",
                    "amount_minor": 1250,
                    "occurred_at": "2026-12-19T12:07:00.000Z",
                    "note": "USD lunch",
                    "tags": ["travel"],
                },
            )
        )

        # Cross-currency add_transfer (RUB -> USD)
        tr_res = _extract_tool_json(
            await rw_session.call_tool(
                "add_transfer",
                {
                    "idempotency_key": "019b3500-0000-7000-8000-000000003190",
                    "from_account_id": "019b3500-0000-7000-8000-000000000001",
                    "to_account_id": "019b3500-0000-7000-8000-000000000002",
                    "from_amount_minor": 95000,
                    "to_amount_minor": 1000,
                    "occurred_at": "2026-12-19T12:08:00.000Z",
                    "note": "FX RUB->USD",
                    "tags": ["fx"],
                },
            )
        )
        assert tr_res["transfer_out"]["category_id"] is None
        assert tr_res["transfer_in"]["category_id"] is None
        assert tr_res["transfer_out"]["origin"] == "agent:hermes"

        # Verify get_accounts reflects confirmed balances & separate draft_delta
        accs = _extract_tool_json(await rw_session.call_tool("get_accounts", {}))["accounts"]
        acc_map = {a["id"]: a for a in accs}
        # RUB: 1000000 - 30000 - 95000 = 875000; draft_delta = -45000
        assert acc_map["019b3500-0000-7000-8000-000000000001"]["confirmed_balance_minor"] == 875000
        assert acc_map["019b3500-0000-7000-8000-000000000001"]["draft_delta_minor"] == -45000
        assert acc_map["019b3500-0000-7000-8000-000000000001"]["draft_count"] == 1
        # USD: 50000 + 1000 - 1250 = 49750
        assert acc_map["019b3500-0000-7000-8000-000000000002"]["confirmed_balance_minor"] == 49750

        # Verify list_categories returns 2-level tree
        cats = _extract_tool_json(await rw_session.call_tool("list_categories", {}))
        assert len(cats["tree"]) == 2
        assert cats["tree"][0]["children"][0]["name"] == "Groceries"

        # Verify get_summary separates RUB and USD strictly and supports origin="agent:" prefix
        summary = _extract_tool_json(
            await rw_session.call_tool(
                "get_summary", {"group_by": "parent_category", "origin": "agent:"}
            )
        )
        assert summary["by_currency"] == {
            "RUB": {"income_minor": 0, "expense_minor": 30000, "net_minor": -30000},
            "USD": {"income_minor": 0, "expense_minor": 1250, "net_minor": -1250},
        }

        # Verify update_transaction promotes draft -> confirmed
        upd = _extract_tool_json(
            await rw_session.call_tool(
                "update_transaction",
                {"transaction_id": ew["idempotency_key"], "status": "confirmed"},
            )
        )
        assert upd["transaction"]["status"] == "confirmed"

        # Verify list_transactions supports origin="agent:" prefix filter
        listed = _extract_tool_json(
            await rw_session.call_tool("list_transactions", {"origin": "agent:", "limit": 50})
        )
        assert listed["total"] == 5

        # Verify delete_transaction soft-deletes
        deleted = _extract_tool_json(
            await rw_session.call_tool("delete_transaction", {"transaction_id": ew["idempotency_key"]})
        )
        assert deleted["transaction"]["deleted_at"] is not None

    # 4. Idempotency replay (201 -> 200 single row -> 409 conflict)
    def _strip_expected(d: dict[str, Any]) -> dict[str, Any]:
        return {
            "idempotency_key": s_idem["idempotency_key"],
            **{k: v for k, v in d.items() if not k.startswith("expected_")},
        }

    fc = s_idem["first_call"]
    r_first = api_client.post(
        "/api/v1/transactions",
        headers=auth_headers(s_idem["token_alias"]),
        json=_strip_expected(fc),
    )
    assert r_first.status_code == fc["expected_http_status"]

    rep = s_idem["identical_replay"]
    r_rep = api_client.post(
        "/api/v1/transactions",
        headers=auth_headers(s_idem["token_alias"]),
        json=_strip_expected(rep),
    )
    assert r_rep.status_code == rep["expected_http_status"]

    conf = s_idem["conflicting_replay"]
    r_conf = api_client.post(
        "/api/v1/transactions",
        headers=auth_headers(s_idem["token_alias"]),
        json=_strip_expected(conf),
    )
    assert r_conf.status_code == conf["expected_http_status"]
    assert r_conf.json()["error"]["code"] == conf["expected_error_code"]


@pytest.mark.asyncio
async def test_mcp_stdio_transport_handshake() -> None:
    """Verify runecash_mcp supports --transport stdio via docker compose exec."""
    cmd = compose_cmd(
        "exec",
        "-T",
        "runecash-mcp-readonly",
        "python",
        "-m",
        "runecash_mcp",
        "--transport",
        "stdio",
    )
    params = StdioServerParameters(command=cmd[0], args=cmd[1:])
    async with (
        stdio_client(params) as (read_s, write_s),
        ClientSession(read_s, write_s) as session,
    ):
        await session.initialize()
        tools_res = await session.list_tools()
        tool_names = {t.name for t in tools_res.tools}
        assert tool_names == {
            "get_accounts",
            "list_categories",
            "list_transactions",
            "get_summary",
        }
