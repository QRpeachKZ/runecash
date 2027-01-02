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

def test_pull_dependency_closure_after_account_and_category_rename(
    proxy_client: httpx.Client,
    api_client: httpx.Client,
) -> None:
    """BUG_0002 & BUG_0003: paginated pull stays self-contained after account/category edits."""
    acc_id = "019b3500-0000-7000-8000-000000005001"
    root_cat_id = "019b3500-0000-7000-8000-000000005002"
    child_cat_id = "019b3500-0000-7000-8000-000000005003"
    tx_ids = [
        "019b3500-0000-7000-8000-000000005011",
        "019b3500-0000-7000-8000-000000005012",
        "019b3500-0000-7000-8000-000000005013",
    ]

    assert (
        api_client.post(
            "/api/v1/accounts",
            headers=auth_headers("hermes_rw"),
            json={"id": acc_id, "name": "Original Acc", "currency": "RUB"},
        ).status_code
        == 201
    )
    assert (
        api_client.post(
            "/api/v1/categories",
            headers=auth_headers("hermes_rw"),
            json={"id": root_cat_id, "parent_id": None, "name": "Food", "kind": "expense"},
        ).status_code
        == 201
    )
    assert (
        api_client.post(
            "/api/v1/categories",
            headers=auth_headers("hermes_rw"),
            json={
                "id": child_cat_id,
                "parent_id": root_cat_id,
                "name": "Coffee",
                "kind": "expense",
            },
        ).status_code
        == 201
    )
    for idx, tid in enumerate(tx_ids, start=1):
        assert (
            api_client.post(
                "/api/v1/transactions",
                headers=auth_headers("hermes_rw"),
                json={
                    "idempotency_key": tid,
                    "account_id": acc_id,
                    "category_id": child_cat_id,
                    "type": "expense",
                    "amount_minor": 1000 * idx,
                    "occurred_at": f"2026-12-19T10:0{idx}:00.000Z",
                    "note": f"Tx {idx}",
                },
            ).status_code
            == 201
        )

    # Rename account and root category so their server_seq moves AFTER all 3 transactions
    assert (
        api_client.patch(
            f"/api/v1/accounts/{acc_id}",
            headers=auth_headers("hermes_rw"),
            json={"name": "Renamed Acc"},
        ).status_code
        == 200
    )
    assert (
        api_client.patch(
            f"/api/v1/categories/{root_cat_id}",
            headers=auth_headers("hermes_rw"),
            json={"name": "Food & Drink"},
        ).status_code
        == 200
    )

    # Pull from since_seq=0 with small page limit=2 and verify every page is FK-complete
    # and advancing since_seq=next_seq delivers every single entity without gaps.
    seen_accounts: set[str] = set()
    seen_categories: set[str] = set()
    seen_transactions: set[str] = set()
    cursor = 0
    pages = 0
    while True:
        pages += 1
        assert pages <= 20, "Pull pagination did not terminate"
        resp = proxy_client.get(
            "/api/v1/sync/pull",
            headers=auth_headers("mobile_sync", device_id="fresh-phone"),
            params={"since_seq": cursor, "limit": 2},
        )
        assert resp.status_code == 200
        page = resp.json()
        changes = page["changes"]
        # Ordered by server_seq ASC
        seqs = [c["server_seq"] for c in changes]
        assert seqs == sorted(seqs)

        # Simulate client topological apply per page: accounts -> roots -> children -> transactions
        for c in changes:
            if c["entity_type"] == "account":
                seen_accounts.add(c["entity"]["id"])
        for c in changes:
            if c["entity_type"] == "category" and c["entity"]["parent_id"] is None:
                seen_categories.add(c["entity"]["id"])
        for c in changes:
            if c["entity_type"] == "category" and c["entity"]["parent_id"] is not None:
                assert c["entity"]["parent_id"] in seen_categories
                seen_categories.add(c["entity"]["id"])
        for c in changes:
            if c["entity_type"] == "transaction":
                assert c["entity"]["account_id"] in seen_accounts
                if c["entity"]["category_id"] is not None:
                    assert c["entity"]["category_id"] in seen_categories
                seen_transactions.add(c["entity"]["id"])

        assert len(changes) <= 2, f"Pull page exceeded limit=2: {len(changes)}"
        assert page["next_seq"] > cursor or not changes
        cursor = page["next_seq"]
        if not page["has_more"]:
            break

    assert seen_accounts == {acc_id}
    assert seen_categories == {root_cat_id, child_cat_id}
    assert seen_transactions == set(tx_ids)

    # Devin BUG_0004: verify strict len(changes) <= limit even when limit=1
    buffered_by_type: dict[str, set[str]] = {"account": set(), "category": set(), "transaction": set()}
    cursor = 0
    pages = 0
    while True:
        pages += 1
        assert pages <= 30, "Pull limit=1 pagination did not terminate"
        resp = proxy_client.get(
            "/api/v1/sync/pull",
            headers=auth_headers("mobile_sync", device_id="fresh-phone-lim1"),
            params={"since_seq": cursor, "limit": 1},
        )
        assert resp.status_code == 200
        page = resp.json()
        changes = page["changes"]
        assert len(changes) <= 1, f"Pull page exceeded limit=1: {len(changes)}"
        for c in changes:
            buffered_by_type[c["entity_type"]].add(c["entity"]["id"])
        assert page["next_seq"] > cursor or not changes
        cursor = page["next_seq"]
        if not page["has_more"]:
            break

    assert buffered_by_type["account"] == {acc_id}
    assert buffered_by_type["category"] == {root_cat_id, child_cat_id}
    assert buffered_by_type["transaction"] == set(tx_ids)


def test_sync_push_malformed_non_hashable_entity_id_returns_per_item_rejected(
    proxy_client: httpx.Client,
) -> None:
    """R2 Finding 4: non-string/unhashable entity.id in transfer group must not cause HTTP 500."""
    tg_id = "019b3500-0000-7000-8000-000000005900"
    valid_acc_id = "019b3500-0000-7000-8000-000000005901"
    resp = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-malformed"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": ["not", "hashable"],
                        "account_id": valid_acc_id,
                        "category_id": None,
                        "type": "transfer_out",
                        "amount_minor": 1000,
                        "occurred_at": "2026-12-19T10:00:00.000Z",
                        "note": None,
                        "tags": [],
                        "transfer_group_id": tg_id,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T10:00:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "transaction",
                    "entity": {
                        "id": {"bad": "dict"},
                        "account_id": valid_acc_id,
                        "category_id": None,
                        "type": "transfer_in",
                        "amount_minor": 1000,
                        "occurred_at": "2026-12-19T10:00:00.000Z",
                        "note": None,
                        "tags": [],
                        "transfer_group_id": tg_id,
                        "status": "confirmed",
                        "origin": "mobile",
                        "updated_at": "2026-12-19T10:00:00.000Z",
                        "deleted_at": None,
                    },
                },
                {
                    "entity_type": "account",
                    "entity": {
                        "id": valid_acc_id,
                        "name": "Sibling Valid Acc",
                        "currency": "RUB",
                        "opening_balance_minor": 0,
                        "opening_balance_at": "2026-12-01T00:00:00.000Z",
                        "archived_at": None,
                        "updated_at": "2026-12-19T10:00:00.000Z",
                        "deleted_at": None,
                    },
                },
            ],
        },
    )
    assert resp.status_code == 200
    results = resp.json()["results"]
    assert results[0]["status"] == "rejected"
    assert results[0]["reason_code"] == "invalid_uuidv7"
    assert results[1]["status"] == "rejected"
    assert results[1]["reason_code"] == "invalid_uuidv7"
    assert results[2]["status"] == "applied"


def test_concurrent_write_serialization_prevents_stale_lww_overwrite(
    proxy_client: httpx.Client,
    api_client: httpx.Client,
) -> None:
    """BUG_0001 & BUG_0004: advisory write lock + FOR UPDATE prevent stale LWW overwrites."""
    import subprocess
    import threading
    import time

    from tests.e2e.conftest import PROXY_URL, compose_cmd

    acc_id = "019b3500-0000-7000-8000-000000005101"
    tx_id = "019b3500-0000-7000-8000-000000005102"
    _seed_server_state(
        proxy_client,
        {
            "accounts": [
                {
                    "id": acc_id,
                    "name": "Race Acc",
                    "currency": "RUB",
                    "opening_balance_minor": 0,
                    "opening_balance_at": "2026-12-01T00:00:00.000Z",
                    "archived_at": None,
                    "updated_at": "2026-12-19T10:00:00.000Z",
                    "deleted_at": None,
                }
            ],
            "transactions": [
                {
                    "id": tx_id,
                    "account_id": acc_id,
                    "category_id": None,
                    "type": "expense",
                    "amount_minor": 1000,
                    "occurred_at": "2026-12-19T10:00:00.000Z",
                    "note": "Initial 10:00",
                    "tags": [],
                    "transfer_group_id": None,
                    "status": "confirmed",
                    "origin": "mobile",
                    "updated_at": "2026-12-19T10:00:00.000Z",
                    "deleted_at": None,
                }
            ],
        },
    )

    # Start an interactive psql session simulating an in-flight writer holding the
    # advisory write lock with an uncommitted newer 10:20 version of tx_id.
    bg_writer = subprocess.Popen(
        compose_cmd(
            "exec",
            "-T",
            "runecash-db",
            "psql",
            "-U",
            "runecash_e2e",
            "-d",
            "runecash_e2e",
            "-q",
            "-t",
            "-A",
            "-v",
            "ON_ERROR_STOP=1",
        ),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    assert bg_writer.stdin is not None and bg_writer.stdout is not None and bg_writer.stderr is not None

    push_outcome: dict[str, object] = {}

    def _run_stale_push() -> None:
        with httpx.Client(base_url=PROXY_URL, timeout=15.0) as thread_client:
            resp = thread_client.post(
                "/api/v1/sync/push",
                headers=auth_headers("mobile_sync", device_id="race-phone"),
                json={
                    "protocol_version": 1,
                    "items": [
                        {
                            "entity_type": "transaction",
                            "entity": {
                                "id": tx_id,
                                "account_id": acc_id,
                                "category_id": None,
                                "type": "expense",
                                "amount_minor": 1000,
                                "occurred_at": "2026-12-19T10:00:00.000Z",
                                "note": "Stale 10:15",
                                "tags": [],
                                "transfer_group_id": None,
                                "status": "confirmed",
                                "origin": "mobile",
                                "updated_at": "2026-12-19T10:15:00.000Z",
                                "deleted_at": None,
                            },
                        }
                    ],
                },
            )
            push_outcome["status_code"] = resp.status_code
            push_outcome["body"] = resp.json()

    t = threading.Thread(target=_run_stale_push)
    try:
        bg_writer.stdin.write(
            "BEGIN;\n"
            "SELECT pg_advisory_xact_lock(7283947123);\n"
            f"UPDATE transactions SET note = 'Newer 10:20', "
            f"updated_at = '2026-12-19T10:20:00.000Z', "
            f"server_seq = nextval('runecash_server_seq') WHERE id = '{tx_id}';\n"
            "SELECT 'LOCKED';\n"
        )
        bg_writer.stdin.flush()

        # Deterministically wait until psql confirms it holds the advisory lock + updated row
        line = ""
        while line != "LOCKED":
            raw = bg_writer.stdout.readline()
            assert raw != "", f"psql exited early: {bg_writer.stderr.read()}"
            line = raw.strip()

        t.start()
        # Let /sync/push enter PostgreSQL and block on pg_advisory_xact_lock
        time.sleep(0.3)
        assert t.is_alive(), "Expected /sync/push to block while advisory write lock is held"

        # BUG_0003: While /sync/push waits on the advisory write lock in a worker thread,
        # the FastAPI event loop must stay responsive for reads and healthchecks.
        h_resp = proxy_client.get("/api/v1/health", timeout=2.0)
        assert h_resp.status_code == 200
        a_resp = api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro"), timeout=2.0)
        assert a_resp.status_code == 200
        assert t.is_alive(), "Expected /sync/push to remain blocked until bg_writer commits"

        bg_writer.stdin.write("COMMIT;\n\\q\n")
        bg_writer.stdin.flush()
        bg_writer.stdin.close()
        rc = bg_writer.wait(timeout=15)
        err = bg_writer.stderr.read()
        assert rc == 0, err
    finally:
        if bg_writer.poll() is None:
            bg_writer.kill()
            bg_writer.wait(timeout=5)
        if t.is_alive():
            t.join(timeout=15)

    assert push_outcome["status_code"] == 200
    body = push_outcome["body"]
    assert isinstance(body, dict)
    res = body["results"][0]
    assert res["status"] == "superseded"
    assert res["reason_code"] == "server_newer"

    # Server retained 'Newer 10:20' and audit_log captured the true superseded conflict
    txs = api_client.get("/api/v1/transactions", headers=auth_headers("analyst_ro")).json()[
        "transactions"
    ]
    assert txs[0]["note"] == "Newer 10:20"
    conflicts = [a for a in fetch_audit_rows(tx_id) if a["action"] == "conflict_superseded"]
    assert len(conflicts) == 1
    assert conflicts[0]["before"]["note"] == "Stale 10:15"
    assert conflicts[0]["after"]["note"] == "Newer 10:20"

    # Pull from since_seq=0 observes the committed 'Newer 10:20' row with no missing seqs
    pull = proxy_client.get(
        "/api/v1/sync/pull",
        headers=auth_headers("mobile_sync", device_id="race-phone"),
        params={"since_seq": 0, "limit": 50},
    )
    assert pull.status_code == 200
    pulled_tx = next(c["entity"] for c in pull.json()["changes"] if c["entity"]["id"] == tx_id)
    assert pulled_tx["note"] == "Newer 10:20"


def test_sync_push_cobatched_category_transitions_and_component_isolation(
    proxy_client: httpx.Client,
    api_client: httpx.Client,
) -> None:
    """Verify co-batched category transitions and per-component savepoint isolation in Push.

    Covers:
      1. Root `both -> expense` + active child `income -> expense` in one push batch (`[R, C]`).
      2. Demoted + soft-deleted former root `R` + soft-deleted child `C` in one batch (`[R, C]`).
      3. Valid coordinated active flip `(R1, C1)` (`expense -> income`) alongside an unrelated
         invalid category `X` (`category_kind_mismatch`) in one batch: `(R1, C1)` apply while
         only `X` is rejected.
    """
    hdrs = auth_headers("mobile_sync", device_id="cat-retry-phone")

    # Case 1 IDs: root narrows both->expense while active child switches income->expense
    r_narrow = "019b3500-0000-7000-8000-000000006001"
    c_narrow = "019b3500-0000-7000-8000-000000006002"

    # Case 2 IDs: former root demoted under dest_root + soft-deleted alongside soft-deleted child
    dest_root = "019b3500-0000-7000-8000-000000006010"
    r_demote = "019b3500-0000-7000-8000-000000006011"
    c_demote = "019b3500-0000-7000-8000-000000006012"

    # Case 3 IDs: valid coordinated flip (r_flip, c_flip) + unrelated invalid child under r_fixed
    r_flip = "019b3500-0000-7000-8000-000000006020"
    c_flip = "019b3500-0000-7000-8000-000000006021"
    r_fixed = "019b3500-0000-7000-8000-000000006022"
    c_invalid = "019b3500-0000-7000-8000-000000006023"

    def _cat(
        cid: str,
        parent_id: str | None,
        name: str,
        kind: str,
        updated_at: str,
        deleted_at: str | None = None,
    ) -> dict[str, object]:
        return {
            "id": cid,
            "parent_id": parent_id,
            "name": name,
            "kind": kind,
            "color": None,
            "icon": None,
            "updated_at": updated_at,
            "deleted_at": deleted_at,
        }

    _seed_server_state(
        proxy_client,
        {
            "categories": [
                _cat(r_narrow, None, "Narrow Root", "both", "2026-12-19T08:00:00.000Z"),
                _cat(c_narrow, r_narrow, "Narrow Child", "income", "2026-12-19T08:00:00.000Z"),
                _cat(dest_root, None, "Dest Root", "expense", "2026-12-19T08:00:00.000Z"),
                _cat(r_demote, None, "Demote Root", "both", "2026-12-19T08:00:00.000Z"),
                _cat(c_demote, r_demote, "Demote Child", "income", "2026-12-19T08:00:00.000Z"),
                _cat(r_flip, None, "Flip Root", "expense", "2026-12-19T08:00:00.000Z"),
                _cat(c_flip, r_flip, "Flip Child", "expense", "2026-12-19T08:00:00.000Z"),
                _cat(r_fixed, None, "Fixed Expense Root", "expense", "2026-12-19T08:00:00.000Z"),
            ]
        },
    )

    # 1. Root both -> expense + active child income -> expense in one batch [R, C]
    resp1 = proxy_client.post(
        "/api/v1/sync/push",
        headers=hdrs,
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "category",
                    "entity": _cat(r_narrow, None, "Narrow Root", "expense", "2026-12-19T09:00:00.000Z"),
                },
                {
                    "entity_type": "category",
                    "entity": _cat(
                        c_narrow, r_narrow, "Narrow Child", "expense", "2026-12-19T09:00:00.000Z"
                    ),
                },
            ],
        },
    )
    assert resp1.status_code == 200, resp1.text
    res1 = resp1.json()["results"]
    assert [r["status"] for r in res1] == ["applied", "applied"], res1

    # 2. Demoted + soft-deleted former root R + soft-deleted child C in one batch [R, C]
    resp2 = proxy_client.post(
        "/api/v1/sync/push",
        headers=hdrs,
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "category",
                    "entity": _cat(
                        r_demote,
                        dest_root,
                        "Demote Root",
                        "expense",
                        "2026-12-19T09:10:00.000Z",
                        deleted_at="2026-12-19T09:10:00.000Z",
                    ),
                },
                {
                    "entity_type": "category",
                    "entity": _cat(
                        c_demote,
                        r_demote,
                        "Demote Child",
                        "income",
                        "2026-12-19T09:09:00.000Z",
                        deleted_at="2026-12-19T09:09:00.000Z",
                    ),
                },
            ],
        },
    )
    assert resp2.status_code == 200, resp2.text
    res2 = resp2.json()["results"]
    assert [r["status"] for r in res2] == ["applied", "applied"], res2

    # 3. Valid coordinated pair (r_flip, c_flip) expense->income alongside unrelated invalid X
    resp3 = proxy_client.post(
        "/api/v1/sync/push",
        headers=hdrs,
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "category",
                    "entity": _cat(r_flip, None, "Flip Root", "income", "2026-12-19T09:20:00.000Z"),
                },
                {
                    "entity_type": "category",
                    "entity": _cat(
                        c_flip, r_flip, "Flip Child", "income", "2026-12-19T09:20:00.000Z"
                    ),
                },
                {
                    "entity_type": "category",
                    "entity": _cat(
                        c_invalid,
                        r_fixed,
                        "Invalid Income Child",
                        "income",
                        "2026-12-19T09:20:00.000Z",
                    ),
                },
            ],
        },
    )
    assert resp3.status_code == 200, resp3.text
    res3 = resp3.json()["results"]
    assert res3[0]["status"] == "applied", res3
    assert res3[1]["status"] == "applied", res3
    assert res3[2]["status"] == "rejected", res3
    assert res3[2]["reason_code"] == "category_kind_mismatch", res3

    # Verify committed server state matches expectations
    cats = api_client.get("/api/v1/categories", headers=auth_headers("analyst_ro")).json()[
        "categories"
    ]
    by_id = {c["id"]: c for c in cats}
    assert by_id[r_narrow]["kind"] == "expense"
    assert by_id[c_narrow]["kind"] == "expense"
    assert r_demote not in by_id and c_demote not in by_id
    assert by_id[r_flip]["kind"] == "income"
    assert by_id[c_flip]["kind"] == "income"
    assert c_invalid not in by_id
