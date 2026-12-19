"""E2E conformance tests for contracts/scenarios/sync_protocol.json."""

from __future__ import annotations

import httpx

from tests.e2e.conftest import (
    auth_headers,
    fetch_audit_rows,
    load_scenario,
    reset_db,
)


def _seed_server_state(proxy_client: httpx.Client, state: dict) -> dict[str, int]:
    items = [
        *[{"entity_type": "account", "entity": a} for a in state.get("accounts", [])],
        *[{"entity_type": "category", "entity": c} for c in state.get("categories", [])],
        *[{"entity_type": "transaction", "entity": t} for t in state.get("transactions", [])],
    ]
    if not items:
        return {}
    # Strip optional scenario annotation fields like server_seq before seeding
    cleaned_items = []
    for item in items:
        ent = {k: v for k, v in item["entity"].items() if k != "server_seq"}
        cleaned_items.append({"entity_type": item["entity_type"], "entity": ent})
    resp = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="seed-device"),
        json={"protocol_version": 1, "items": cleaned_items},
    )
    assert resp.status_code == 200
    return {r["entity_id"]: r["server_seq"] for r in resp.json()["results"]}


def test_sync_protocol_reference_scenarios(
    proxy_client: httpx.Client,
    api_client: httpx.Client,
) -> None:
    fixture = load_scenario("sync_protocol.json")
    scenarios = {s["id"]: s for s in fixture["scenarios"]}

    # 1. topological_push_unordered_batch
    s1 = scenarios["topological_push_unordered_batch"]
    r1 = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id=s1["device_id"]),
        json=s1["push_request"],
    )
    assert r1.status_code == 200
    res1 = r1.json()["results"]
    assert [(r["entity_id"], r["status"]) for r in res1] == [
        (e["entity_id"], e["status"]) for e in s1["expected_results"]
    ]
    # Verify server_seq assigned in topological apply order!
    seq_by_id = {r["entity_id"]: r["server_seq"] for r in res1}
    ordered_seqs = [seq_by_id[eid] for eid in s1["expected_apply_order"]]
    assert ordered_seqs == sorted(ordered_seqs)

    # 2. idempotent_noop_push
    reset_db()
    s2 = scenarios["idempotent_noop_push"]
    initial_seqs = _seed_server_state(proxy_client, s2["initial_server_state"])
    before_audits = fetch_audit_rows()
    r2 = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id=s2["device_id"]),
        json=s2["push_request"],
    )
    assert r2.status_code == 200
    res2 = r2.json()["results"][0]
    assert res2["status"] == "noop"
    assert res2["server_seq"] == initial_seqs[res2["entity_id"]]
    assert len(fetch_audit_rows()) == len(before_audits)

    # 3. lww_server_wins_superseded_with_audit
    reset_db()
    s3 = scenarios["lww_server_wins_superseded_with_audit"]
    _seed_server_state(proxy_client, s3["initial_server_state"])
    r3 = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id=s3["device_id"]),
        json=s3["push_request"],
    )
    assert r3.status_code == 200
    res3 = r3.json()["results"][0]
    assert res3["status"] == "superseded"
    assert res3["reason_code"] == "server_newer"
    audits3 = [
        a for a in fetch_audit_rows(res3["entity_id"]) if a["action"] == "conflict_superseded"
    ]
    assert len(audits3) == 1
    assert audits3[0]["actor"] == "mobile:pixel-9-a"
    assert audits3[0]["before"]["note"] == "Stale mobile edit"
    assert audits3[0]["after"]["note"] == s3["expected_winning_note"]

    # 4. lww_client_wins_applied_with_audit
    reset_db()
    s4 = scenarios["lww_client_wins_applied_with_audit"]
    seqs4 = _seed_server_state(proxy_client, s4["initial_server_state"])
    r4 = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id=s4["device_id"]),
        json=s4["push_request"],
    )
    assert r4.status_code == 200
    res4 = r4.json()["results"][0]
    assert res4["status"] == "applied"
    assert res4["server_seq"] > seqs4[res4["entity_id"]]
    audits4 = [
        a for a in fetch_audit_rows(res4["entity_id"]) if a["action"] == "conflict_superseded"
    ]
    assert len(audits4) == 1
    assert audits4[0]["actor"] == "mobile:pixel-9-a"
    assert audits4[0]["before"]["note"] == "Older server version"
    assert audits4[0]["after"]["note"] == s4["expected_winning_note"]

    # 5. lww_equal_timestamp_tie_breaker_server_wins
    reset_db()
    s5 = scenarios["lww_equal_timestamp_tie_breaker_server_wins"]
    _seed_server_state(proxy_client, s5["initial_server_state"])
    r5 = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id=s5["device_id"]),
        json=s5["push_request"],
    )
    assert r5.status_code == 200
    res5 = r5.json()["results"][0]
    assert res5["status"] == "superseded"
    assert res5["reason_code"] == "equal_timestamp_server_wins"
    audits5 = [
        a for a in fetch_audit_rows(res5["entity_id"]) if a["action"] == "conflict_superseded"
    ]
    assert len(audits5) == 1
    assert audits5[0]["before"]["name"] == "Client Name"
    assert audits5[0]["after"]["name"] == "Server Name"

    # 6. offline_bootstrap_snapshot_dedupe
    reset_db()
    s6 = scenarios["offline_bootstrap_snapshot_dedupe"]
    shared_acc = {
        "id": s6["shared_snapshot_account_id"],
        "name": "Shared RUB",
        "currency": "RUB",
        "opening_balance_minor": 100000,
        "opening_balance_at": "2026-12-01T00:00:00.000Z",
        "archived_at": None,
        "updated_at": "2026-12-19T08:00:00.000Z",
        "deleted_at": None,
    }
    _seed_server_state(proxy_client, {"accounts": [shared_acc]})
    # Agent creates server-only tx
    agent_create = api_client.post(
        "/api/v1/transactions",
        headers=auth_headers("hermes_rw"),
        json={
            "idempotency_key": s6["server_agent_tx_id"],
            "account_id": s6["shared_snapshot_account_id"],
            "category_id": None,
            "type": "expense",
            "amount_minor": 5000,
            "occurred_at": "2026-12-19T09:00:00.000Z",
            "note": "Agent tx",
            "tags": [],
        },
    )
    assert agent_create.status_code == 201
    # Mobile pushes shared account + offline tx
    r6 = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id=s6["device_id"]),
        json={
            "protocol_version": 1,
            "items": [
                {"entity_type": "account", "entity": shared_acc},
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": s6["offline_mobile_tx_id"],
                        "account_id": s6["shared_snapshot_account_id"],
                        "category_id": None,
                        "type": "expense",
                        "amount_minor": 7000,
                        "occurred_at": "2026-12-19T09:05:00.000Z",
                        "note": "Offline mobile tx",
                        "tags": [],
                        "transfer_group_id": None,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T09:05:00.000Z",
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert r6.status_code == 200
    outcomes = {r["entity_id"]: r["status"] for r in r6.json()["results"]}
    assert outcomes == s6["expected_push_outcomes"]

    pull = proxy_client.get(
        "/api/v1/sync/pull",
        headers=auth_headers("mobile_sync", device_id=s6["device_id"]),
        params={"since_seq": 0, "limit": 2},
    )
    assert pull.status_code == 200
    p1 = pull.json()
    assert p1["has_more"] is True
    assert len(p1["changes"]) == 2
    pull2 = proxy_client.get(
        "/api/v1/sync/pull",
        headers=auth_headers("mobile_sync", device_id=s6["device_id"]),
        params={"since_seq": p1["next_seq"], "limit": 500},
    )
    assert pull2.status_code == 200
    p2 = pull2.json()
    assert p2["has_more"] is False
    all_txs = [
        c for c in (p1["changes"] + p2["changes"]) if c["entity_type"] == "transaction"
    ]
    assert len(all_txs) == s6["expected_final_total_transactions"]

    # 7. rejected_invalid_entity_in_mixed_batch
    reset_db()
    s7 = scenarios["rejected_invalid_entity_in_mixed_batch"]
    _seed_server_state(proxy_client, s7["initial_server_state"])
    r7 = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id=s7["device_id"]),
        json=s7["push_request"],
    )
    assert r7.status_code == 200
    got7 = r7.json()["results"]
    assert len(got7) == len(s7["expected_results"])
    for got, exp in zip(got7, s7["expected_results"], strict=True):
        assert got["entity_id"] == exp["entity_id"]
        assert got["status"] == exp["status"]
        if "reason_code" in exp:
            assert got["reason_code"] == exp["reason_code"]


def test_sync_auth_headers_and_limits(proxy_client: httpx.Client) -> None:
    # Missing token -> 401
    r_no_auth = proxy_client.get("/api/v1/sync/pull")
    assert r_no_auth.status_code == 401
    assert r_no_auth.json()["error"]["code"] == "unauthorized"

    # Agent token on sync endpoint -> 403
    r_agent = proxy_client.get(
        "/api/v1/sync/pull", headers=auth_headers("hermes_rw", device_id="dev-1")
    )
    assert r_agent.status_code == 403

    # Missing X-Device-Id -> 400 invalid_device_id
    r_no_dev = proxy_client.get("/api/v1/sync/pull", headers=auth_headers("mobile_sync"))
    assert r_no_dev.status_code == 400
    assert r_no_dev.json()["error"]["code"] == "invalid_device_id"

    # Batch > 500 -> 400 batch_limit_exceeded
    r_big = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-1"),
        json={"protocol_version": 1, "items": [{}] * 501},
    )
    assert r_big.status_code == 400
    assert r_big.json()["error"]["code"] == "batch_limit_exceeded"

    # Invalid pull limit -> 400 invalid_limit
    r_lim = proxy_client.get(
        "/api/v1/sync/pull",
        headers=auth_headers("mobile_sync", device_id="dev-1"),
        params={"limit": 501},
    )
    assert r_lim.status_code == 400
    assert r_lim.json()["error"]["code"] == "invalid_limit"
