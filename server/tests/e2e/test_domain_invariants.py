"""E2E conformance tests for contracts/scenarios/domain_invariants.json and DB triggers."""

from __future__ import annotations

import httpx

from tests.e2e.conftest import auth_headers, load_scenario, psql_exec


def test_accounts_valid_and_invalid_invariants(proxy_client: httpx.Client) -> None:
    fixture = load_scenario("domain_invariants.json")

    valid_items = [
        {"entity_type": "account", "entity": case["entity"]}
        for case in fixture["accounts"]["valid"]
    ]
    resp = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
        json={"protocol_version": 1, "items": valid_items},
    )
    assert resp.status_code == 200
    assert [r["status"] for r in resp.json()["results"]] == ["applied", "applied"]

    for case in fixture["accounts"]["invalid"]:
        bad = proxy_client.post(
            "/api/v1/sync/push",
            headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
            json={
                "protocol_version": 1,
                "items": [{"entity_type": "account", "entity": case["entity"]}],
            },
        )
        assert bad.status_code == 200
        res = bad.json()["results"][0]
        assert res["status"] == "rejected", case["case"]
        assert res["reason_code"] == case["expected_error_code"], case["case"]


def test_categories_strict_two_level_invariants_api_and_db_triggers(
    proxy_client: httpx.Client,
) -> None:
    fixture = load_scenario("domain_invariants.json")

    valid_items = [
        {"entity_type": "category", "entity": cat}
        for cat in fixture["categories"]["valid_tree"]
    ]
    resp = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
        json={"protocol_version": 1, "items": valid_items},
    )
    assert resp.status_code == 200
    assert all(r["status"] == "applied" for r in resp.json()["results"])

    for case in fixture["categories"]["invalid_mutations"]:
        bad = proxy_client.post(
            "/api/v1/sync/push",
            headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
            json={
                "protocol_version": 1,
                "items": [{"entity_type": "category", "entity": case["entity"]}],
            },
        )
        assert bad.status_code == 200
        res = bad.json()["results"][0]
        assert res["status"] == "rejected", case["case"]
        assert res["reason_code"] == case["expected_error_code"], case["case"]

    # Prove PostgreSQL triggers enforce the same 2-level invariants directly at the DB layer
    l3_proc = psql_exec(
        "INSERT INTO categories (id, parent_id, name, kind, updated_at, server_seq) "
        "VALUES ('019b3500-0000-7000-8000-000000000199', '019b3500-0000-7000-8000-000000000102', "
        "'DB L3', 'expense', '2026-12-19T08:05:00.000Z', nextval('runecash_server_seq'));",
        check=False,
    )
    assert l3_proc.returncode != 0
    assert "category_depth_exceeded" in l3_proc.stderr

    reparent_proc = psql_exec(
        "UPDATE categories SET parent_id = '019b3500-0000-7000-8000-000000000103' "
        "WHERE id = '019b3500-0000-7000-8000-000000000101';",
        check=False,
    )
    assert reparent_proc.returncode != 0
    assert "category_has_active_children" in reparent_proc.stderr

    kind_proc = psql_exec(
        "INSERT INTO categories (id, parent_id, name, kind, updated_at, server_seq) "
        "VALUES ('019b3500-0000-7000-8000-000000000197', '019b3500-0000-7000-8000-000000000101', "
        "'DB Bad Kind', 'income', '2026-12-19T08:05:00.000Z', nextval('runecash_server_seq'));",
        check=False,
    )
    assert kind_proc.returncode != 0
    assert "category_kind_mismatch" in kind_proc.stderr


def test_origin_regex_and_transaction_invariants_and_immutability_trigger(
    proxy_client: httpx.Client,
) -> None:
    fixture = load_scenario("domain_invariants.json")

    seed = [
        {"entity_type": "account", "entity": fixture["accounts"]["valid"][0]["entity"]},
        *[
            {"entity_type": "category", "entity": cat}
            for cat in fixture["categories"]["valid_tree"]
        ],
    ]
    seed_resp = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
        json={"protocol_version": 1, "items": seed},
    )
    assert seed_resp.status_code == 200
    assert all(r["status"] == "applied" for r in seed_resp.json()["results"])

    # Validate all invalid transaction fixtures
    for case in fixture["transactions"]["invalid"]:
        resp = proxy_client.post(
            "/api/v1/sync/push",
            headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
            json={
                "protocol_version": 1,
                "items": [{"entity_type": "transaction", "entity": case["entity"]}],
            },
        )
        assert resp.status_code == 200
        res = resp.json()["results"][0]
        assert res["status"] == "rejected", case["case"]
        assert res["reason_code"] == case["expected_error_code"], case["case"]

    # Validate all valid & invalid origins
    for idx, origin in enumerate(fixture["origin_validation"]["valid"], start=1):
        tx_id = f"019b3500-0000-7000-8000-0000000040{idx:02d}"
        resp = proxy_client.post(
            "/api/v1/sync/push",
            headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
            json={
                "protocol_version": 1,
                "items": [
                    {
                        "entity_type": "transaction",
                        "entity": {
                            "id": tx_id,
                            "account_id": "019b3500-0000-7000-8000-000000000001",
                            "category_id": "019b3500-0000-7000-8000-000000000102",
                            "type": "expense",
                            "amount_minor": 100,
                            "occurred_at": "2026-12-19T09:00:00.000Z",
                            "note": None,
                            "tags": [],
                            "transfer_group_id": None,
                            "status": "confirmed",
                            "origin": origin,
                            "updated_at": "2026-12-19T09:00:00.000Z",
                            "deleted_at": None,
                        },
                    }
                ],
            },
        )
        assert resp.json()["results"][0]["status"] == "applied", origin

    for idx, bad_origin in enumerate(fixture["origin_validation"]["invalid"], start=1):
        tx_id = f"019b3500-0000-7000-8000-0000000041{idx:02d}"
        resp = proxy_client.post(
            "/api/v1/sync/push",
            headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
            json={
                "protocol_version": 1,
                "items": [
                    {
                        "entity_type": "transaction",
                        "entity": {
                            "id": tx_id,
                            "account_id": "019b3500-0000-7000-8000-000000000001",
                            "category_id": None,
                            "type": "expense",
                            "amount_minor": 100,
                            "occurred_at": "2026-12-19T09:00:00.000Z",
                            "note": None,
                            "tags": [],
                            "transfer_group_id": None,
                            "status": "confirmed",
                            "origin": bad_origin,
                            "updated_at": "2026-12-19T09:00:00.000Z",
                            "deleted_at": None,
                        },
                    }
                ],
            },
        )
        res = resp.json()["results"][0]
        assert res["status"] == "rejected", bad_origin
        assert res["reason_code"] == "invalid_origin", bad_origin

    # Prove PostgreSQL trigger blocks Transaction.origin mutation directly at DB layer
    imm_proc = psql_exec(
        "UPDATE transactions SET origin = 'migration' "
        "WHERE id = '019b3500-0000-7000-8000-000000004001';",
        check=False,
    )
    assert imm_proc.returncode != 0
    assert "origin_immutable" in imm_proc.stderr


def test_per_currency_balances_and_analytics_summary(
    proxy_client: httpx.Client,
    api_client: httpx.Client,
) -> None:
    fixture = load_scenario("domain_invariants.json")
    agg = fixture["per_currency_aggregation"]

    items = [
        *[{"entity_type": "account", "entity": a} for a in agg["accounts"]],
        *[{"entity_type": "category", "entity": c} for c in fixture["categories"]["valid_tree"]],
        *[{"entity_type": "transaction", "entity": t} for t in agg["transactions"]],
    ]
    push = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="e2e-dev-1"),
        json={"protocol_version": 1, "items": items},
    )
    assert push.status_code == 200
    assert all(r["status"] == "applied" for r in push.json()["results"])

    # Check exact SQL-computed balances per account
    acc_resp = api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro"))
    assert acc_resp.status_code == 200
    by_id = {a["id"]: a for a in acc_resp.json()["accounts"]}
    for acc_id, expected in agg["expected_account_balances"].items():
        got = by_id[acc_id]
        assert got["currency"] == expected["currency"]
        assert got["confirmed_balance_minor"] == expected["confirmed_balance_minor"]
        assert got["draft_delta_minor"] == expected["draft_delta_minor"]

    # Check exact per-currency summary (excludes drafts, tombstones, and transfers; never sums RUB+USD)
    sum_resp = api_client.get(
        "/api/v1/analytics/summary",
        headers=auth_headers("analyst_ro"),
        params={"group_by": "parent_category"},
    )
    assert sum_resp.status_code == 200
    summary = sum_resp.json()
    assert "total_minor" not in summary
    assert "grand_total" not in summary
    assert summary["by_currency"] == agg["expected_currency_summary"]["by_currency"]
