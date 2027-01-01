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

def test_transfer_pair_invariants_sync_patch_and_db_trigger(
    proxy_client: httpx.Client,
    api_client: httpx.Client,
) -> None:
    """Verify transfer pair invariants across /sync/push, PATCH /transactions, and DB trigger."""
    acc_a = "019b3500-0000-7000-8000-000000008001"
    acc_b = "019b3500-0000-7000-8000-000000008002"
    for acc_id, name, cur in ((acc_a, "Acc A", "RUB"), (acc_b, "Acc B", "USD")):
        r = api_client.post(
            "/api/v1/accounts",
            headers=auth_headers("hermes_rw"),
            json={
                "id": acc_id,
                "name": name,
                "currency": cur,
                "opening_balance_minor": 100000,
                "opening_balance_at": "2026-12-01T00:00:00.000Z",
            },
        )
        assert r.status_code == 201

    # 1. /sync/push with same-account transfer pair -> BOTH legs rejected, balance unchanged
    g_same = "019b3500-0000-7000-8000-000000008100"
    r_same = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-transfer"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008101",
                        "account_id": acc_a,
                        "category_id": None,
                        "type": "transfer_out",
                        "amount_minor": 50000,
                        "occurred_at": "2026-12-19T10:00:00.000Z",
                        "note": "Bad same-account out",
                        "tags": [],
                        "transfer_group_id": g_same,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T10:00:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008102",
                        "account_id": acc_a,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 100000,
                        "occurred_at": "2026-12-19T10:00:00.000Z",
                        "note": "Bad same-account in",
                        "tags": [],
                        "transfer_group_id": g_same,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T10:00:00.000Z",
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert r_same.status_code == 200
    same_results = r_same.json()["results"]
    assert [x["status"] for x in same_results] == ["rejected", "rejected"]
    assert [x["reason_code"] for x in same_results] == ["invalid_transfer", "invalid_transfer"]

    accs = {
        a["id"]: a
        for a in api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro")).json()[
            "accounts"
        ]
    }
    assert accs[acc_a]["confirmed_balance_minor"] == 100000

    # 2. /sync/push with two transfer_in legs sharing a group -> BOTH rejected
    g_dup = "019b3500-0000-7000-8000-000000008200"
    r_dup = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-transfer"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008201",
                        "account_id": acc_a,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 1000,
                        "occurred_at": "2026-12-19T10:01:00.000Z",
                        "note": None,
                        "tags": [],
                        "transfer_group_id": g_dup,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T10:01:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008202",
                        "account_id": acc_b,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 1000,
                        "occurred_at": "2026-12-19T10:01:00.000Z",
                        "note": None,
                        "tags": [],
                        "transfer_group_id": g_dup,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T10:01:00.000Z",
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert r_dup.status_code == 200
    dup_results = r_dup.json()["results"]
    assert [x["status"] for x in dup_results] == ["rejected", "rejected"]
    assert [x["reason_code"] for x in dup_results] == ["invalid_transfer", "invalid_transfer"]

    # 3. Valid transfer pair A -> B, then PATCH attempts that break pair integrity
    g_valid = "019b3500-0000-7000-8000-000000008300"
    tr = api_client.post(
        "/api/v1/transfers",
        headers=auth_headers("hermes_rw"),
        json={
            "idempotency_key": g_valid,
            "from_account_id": acc_a,
            "to_account_id": acc_b,
            "from_amount_minor": 9500,
            "to_amount_minor": 100,
            "occurred_at": "2026-12-19T10:05:00.000Z",
            "note": "Valid FX",
        },
    )
    assert tr.status_code == 201
    out_id = tr.json()["transfer_out"]["id"]

    # PATCH moving transfer_out onto acc_b (same as sibling transfer_in) -> 400 invalid_transfer
    p_same = api_client.patch(
        f"/api/v1/transactions/{out_id}",
        headers=auth_headers("hermes_rw"),
        json={"account_id": acc_b},
    )
    assert p_same.status_code == 400
    assert p_same.json()["error"]["code"] == "invalid_transfer"

    # PATCH flipping transfer_out type to transfer_in (duplicate type in group) -> 400 invalid_transfer
    p_type = api_client.patch(
        f"/api/v1/transactions/{out_id}",
        headers=auth_headers("hermes_rw"),
        json={"type": "transfer_in"},
    )
    assert p_type.status_code == 400
    assert p_type.json()["error"]["code"] == "invalid_transfer"

    # Cross-batch /sync/push adding a second transfer_in to g_valid -> rejected invalid_transfer
    r_third = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-transfer"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008399",
                        "account_id": acc_a,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 500,
                        "occurred_at": "2026-12-19T10:06:00.000Z",
                        "note": None,
                        "tags": [],
                        "transfer_group_id": g_valid,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T10:06:00.000Z",
                        "deleted_at": None,
                    },
                }
            ],
        },
    )
    assert r_third.status_code == 200
    assert r_third.json()["results"][0]["status"] == "rejected"
    assert r_third.json()["results"][0]["reason_code"] == "invalid_transfer"

    # 4. Direct PostgreSQL trigger enforcement bypassing API
    db_same = psql_exec(
        f"UPDATE transactions SET account_id = '{acc_b}' WHERE id = '{out_id}';",
        check=False,
    )
    assert db_same.returncode != 0
    assert "invalid_transfer" in db_same.stderr

    db_dup = psql_exec(
        "INSERT INTO transactions (id, account_id, category_id, type, amount_minor, "
        "occurred_at, tags, transfer_group_id, status, origin, updated_at, server_seq) "
        f"VALUES ('019b3500-0000-7000-8000-000000008398', '{acc_a}', NULL, 'transfer_in', 100, "
        f"'2026-12-19T10:06:00.000Z', '{{}}', '{g_valid}', 'confirmed', 'mobile', "
        "'2026-12-19T10:06:00.000Z', nextval('runecash_server_seq'));",
        check=False,
    )
    assert db_dup.returncode != 0
    assert "invalid_transfer" in db_dup.stderr
    # 5. BUG_0002: Swapping transfer direction A -> B to B -> A in a single /sync/push
    # batch and via CLI snapshot import succeeds cleanly under deferred constraint trigger.
    in_id = tr.json()["transfer_in"]["id"]
    swap_ts = "2099-01-01T00:00:00.000Z"
    r_swap = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-transfer"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": out_id,
                        "account_id": acc_b,
                        "category_id": None,
                        "type": "transfer_out",
                        "amount_minor": 100,
                        "occurred_at": "2026-12-19T10:05:00.000Z",
                        "note": "Swapped B -> A",
                        "tags": [],
                        "transfer_group_id": g_valid,
                        "status": "confirmed",
                        "origin": "agent:hermes",
                        "updated_at": swap_ts,
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": in_id,
                        "account_id": acc_a,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 9500,
                        "occurred_at": "2026-12-19T10:05:00.000Z",
                        "note": "Swapped B -> A",
                        "tags": [],
                        "transfer_group_id": g_valid,
                        "status": "confirmed",
                        "origin": "agent:hermes",
                        "updated_at": swap_ts,
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert r_swap.status_code == 200
    assert [x["status"] for x in r_swap.json()["results"]] == ["applied", "applied"]
    txs_after = {
        t["id"]: t
        for t in api_client.get("/api/v1/transactions", headers=auth_headers("analyst_ro")).json()[
            "transactions"
        ]
    }
    assert txs_after[out_id]["account_id"] == acc_b
    assert txs_after[in_id]["account_id"] == acc_a
    # 6. Independent valid leg note update still commits when sibling leg has missing FK account
    missing_acc = "019b3500-0000-7000-8000-000000008999"
    r_partial = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-transfer"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": out_id,
                        "account_id": acc_b,
                        "category_id": None,
                        "type": "transfer_out",
                        "amount_minor": 100,
                        "occurred_at": "2026-12-19T10:05:00.000Z",
                        "note": "Independent note update kept",
                        "tags": [],
                        "transfer_group_id": g_valid,
                        "status": "confirmed",
                        "origin": "agent:hermes",
                        "updated_at": "2099-01-02T00:00:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": in_id,
                        "account_id": missing_acc,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 9500,
                        "occurred_at": "2026-12-19T10:05:00.000Z",
                        "note": "Bad missing account",
                        "tags": [],
                        "transfer_group_id": g_valid,
                        "status": "confirmed",
                        "origin": "agent:hermes",
                        "updated_at": "2099-01-02T00:00:00.000Z",
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert r_partial.status_code == 200
    part_res = r_partial.json()["results"]
    assert part_res[0]["status"] == "applied"
    assert part_res[1]["status"] == "rejected"
    assert part_res[1]["reason_code"] == "foreign_key_missing"
    # 7. Brand-new transfer pair arriving together with one missing destination account rolls
    # back BOTH legs so no one-sided debit alters the source account's balance.
    bal_before = {
        a["id"]: a["confirmed_balance_minor"]
        for a in api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro")).json()[
            "accounts"
        ]
    }
    g_new_bad = "019b3500-0000-7000-8000-000000008400"
    r_new_bad = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-transfer"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008401",
                        "account_id": acc_a,
                        "category_id": None,
                        "type": "transfer_out",
                        "amount_minor": 10000,
                        "occurred_at": "2026-12-19T12:00:00.000Z",
                        "note": "New transfer missing dest",
                        "tags": [],
                        "transfer_group_id": g_new_bad,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T12:00:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008402",
                        "account_id": missing_acc,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 10000,
                        "occurred_at": "2026-12-19T12:00:00.000Z",
                        "note": "New transfer missing dest",
                        "tags": [],
                        "transfer_group_id": g_new_bad,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T12:00:00.000Z",
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert r_new_bad.status_code == 200
    nb_res = r_new_bad.json()["results"]
    assert nb_res[0]["status"] == "rejected"
    assert nb_res[0]["reason_code"] == "invalid_transfer"
    assert nb_res[1]["status"] == "rejected"
    assert nb_res[1]["reason_code"] == "foreign_key_missing"

    bal_after = {
        a["id"]: a["confirmed_balance_minor"]
        for a in api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro")).json()[
            "accounts"
        ]
    }
    assert bal_after == bal_before
    # 8. Malformed transfer_group_id with trailing newline rejects both legs as invalid_uuidv7
    # without rolling back unrelated valid entities in the same batch.
    good_sibling_acc = "019b3500-0000-7000-8000-000000008599"
    bad_tg_nl = "019b3500-0000-7000-8000-000000008500\n"
    r_nl = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-transfer"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "account",
                    "entity": {
                        "id": good_sibling_acc,
                        "name": "Surviving Sibling Acc",
                        "currency": "EUR",
                        "opening_balance_minor": 0,
                        "opening_balance_at": "2026-12-01T00:00:00.000Z",
                        "archived_at": None,
                        "updated_at": "2026-12-19T12:05:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008501",
                        "account_id": acc_a,
                        "category_id": None,
                        "type": "transfer_out",
                        "amount_minor": 500,
                        "occurred_at": "2026-12-19T12:05:00.000Z",
                        "note": None,
                        "tags": [],
                        "transfer_group_id": bad_tg_nl,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T12:05:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": "019b3500-0000-7000-8000-000000008502",
                        "account_id": acc_b,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 500,
                        "occurred_at": "2026-12-19T12:05:00.000Z",
                        "note": None,
                        "tags": [],
                        "transfer_group_id": bad_tg_nl,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T12:05:00.000Z",
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert r_nl.status_code == 200
    nl_res = r_nl.json()["results"]
    assert nl_res[0]["status"] == "applied"
    assert nl_res[1]["status"] == "rejected"
    assert nl_res[1]["reason_code"] == "invalid_uuidv7"
    assert nl_res[2]["status"] == "rejected"
    assert nl_res[2]["reason_code"] == "invalid_uuidv7"
    accs_nl = {
        a["id"]
        for a in api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro")).json()[
            "accounts"
        ]
    }
    assert good_sibling_acc in accs_nl
