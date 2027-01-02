"""E2E conformance tests for CLI runecash_snapshot.json v1 export/import."""

from __future__ import annotations

import json
import subprocess

import httpx

from tests.e2e.conftest import auth_headers, compose_cmd, load_scenario, reset_db


def _cli_import(snapshot_dict: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        compose_cmd(
            "exec",
            "-T",
            "runecash-api",
            "python",
            "-m",
            "runecash_api.cli",
            "snapshot",
            "import",
            "--input",
            "-",
        ),
        input=json.dumps(snapshot_dict, ensure_ascii=False),
        capture_output=True,
        text=True,
        check=False,
    )


def _cli_export() -> dict:
    proc = subprocess.run(
        compose_cmd(
            "exec",
            "-T",
            "runecash-api",
            "python",
            "-m",
            "runecash_api.cli",
            "snapshot",
            "export",
            "--output",
            "-",
        ),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def test_snapshot_v1_valid_roundtrip_and_idempotency(api_client: httpx.Client) -> None:
    fixture = load_scenario("snapshot_v1.json")
    valid = fixture["valid_roundtrip"]

    # First import applies all 9 entities
    p1 = _cli_import(valid["snapshot"])
    assert p1.returncode == 0, p1.stderr
    summary1 = json.loads(p1.stdout)
    assert summary1["applied"] == 9
    assert summary1["noop"] == 0

    # Verify exact balances after import
    acc_resp = api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro"))
    assert acc_resp.status_code == 200
    by_id = {a["id"]: a for a in acc_resp.json()["accounts"]}
    for acc_id, exp in valid["expected_balances_after_import"].items():
        assert by_id[acc_id]["currency"] == exp["currency"]
        assert by_id[acc_id]["confirmed_balance_minor"] == exp["confirmed_balance_minor"]

    # Second import of exact same snapshot is 100% idempotent (0 applied, 9 noop)
    p2 = _cli_import(valid["snapshot"])
    assert p2.returncode == 0, p2.stderr
    summary2 = json.loads(p2.stdout)
    assert summary2["applied"] == valid["reimport_idempotency"]["expected_applied"]
    assert summary2["noop"] == valid["reimport_idempotency"]["expected_noop"]

    # Deterministic export matches canonical ordering and preserves UTF-8 emoji
    exported = _cli_export()
    assert exported["schema_version"] == 1
    assert [a["id"] for a in exported["accounts"]] == [
        a["id"] for a in valid["snapshot"]["accounts"]
    ]
    assert [c["id"] for c in exported["categories"]] == [
        c["id"] for c in valid["snapshot"]["categories"]
    ]
    assert [t["id"] for t in exported["transactions"]] == [
        t["id"] for t in valid["snapshot"]["transactions"]
    ]
    assert exported["transactions"][1]["note"] == "Flat white ☕"
    assert exported["transactions"][1]["tags"] == ["cafe", "morning"]


def test_snapshot_v1_strict_invalid_rejections_atomic_rollback(
    api_client: httpx.Client,
) -> None:
    fixture = load_scenario("snapshot_v1.json")

    for case in fixture["invalid_snapshots"]:
        reset_db()
        proc = _cli_import(case["snapshot"])
        assert proc.returncode != 0, case["case"]
        err = json.loads(proc.stderr)["error"]
        assert err["code"] == case["expected_error_code"], case["case"]

        # Verify atomic rollback left zero accounts/transactions behind
        acc_resp = api_client.get("/api/v1/accounts", headers=auth_headers("analyst_ro"))
        assert acc_resp.json()["accounts"] == [], case["case"]

def test_snapshot_exclude_deleted_rejects_dangling_dependencies(
    api_client: httpx.Client,
) -> None:
    """BUG_0006: --exclude-deleted refuses to write an un-importable snapshot with dangling FKs."""
    acc_id = "019b3500-0000-7000-8000-000000006001"
    tx_id = "019b3500-0000-7000-8000-000000006002"
    assert (
        api_client.post(
            "/api/v1/accounts",
            headers=auth_headers("hermes_rw"),
            json={"id": acc_id, "name": "Temp Acc", "currency": "RUB"},
        ).status_code
        == 201
    )
    assert (
        api_client.post(
            "/api/v1/transactions",
            headers=auth_headers("hermes_rw"),
            json={
                "idempotency_key": tx_id,
                "account_id": acc_id,
                "type": "expense",
                "amount_minor": 500,
                "occurred_at": "2026-12-19T11:00:00.000Z",
            },
        ).status_code
        == 201
    )
    assert (
        api_client.delete(f"/api/v1/accounts/{acc_id}", headers=auth_headers("hermes_rw")).status_code
        == 200
    )

    proc = subprocess.run(
        compose_cmd(
            "exec",
            "-T",
            "runecash-api",
            "python",
            "-m",
            "runecash_api.cli",
            "snapshot",
            "export",
            "--exclude-deleted",
            "--output",
            "-",
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode != 0
    assert json.loads(proc.stderr)["error"]["code"] == "deleted_dependency_referenced"

    # Full export (default, preserving tombstones) succeeds and re-imports cleanly into empty DB
    full_snap = _cli_export()
    reset_db()
    reimp = _cli_import(full_snap)
    assert reimp.returncode == 0, reimp.stderr


def test_snapshot_import_category_reparent_and_parent_kind_narrowing(
    api_client: httpx.Client,
) -> None:
    """BUG_0008: newer snapshot can narrow parent A's kind while moving its child to parent B."""
    root_a = "019b3500-0000-7000-8000-000000006101"
    root_b = "019b3500-0000-7000-8000-000000006102"
    child_c = "019b3500-0000-7000-8000-000000006103"

    initial = {
        "schema_version": 1,
        "exported_at": "2026-12-19T10:00:00.000Z",
        "accounts": [],
        "categories": [
            {
                "id": root_a,
                "parent_id": None,
                "name": "Root A",
                "kind": "both",
                "color": None,
                "icon": None,
                "updated_at": "2026-12-19T10:00:00.000Z",
                "deleted_at": None,
            },
            {
                "id": root_b,
                "parent_id": None,
                "name": "Root B",
                "kind": "both",
                "color": None,
                "icon": None,
                "updated_at": "2026-12-19T10:00:00.000Z",
                "deleted_at": None,
            },
            {
                "id": child_c,
                "parent_id": root_a,
                "name": "Bonus Income",
                "kind": "income",
                "color": None,
                "icon": None,
                "updated_at": "2026-12-19T10:00:00.000Z",
                "deleted_at": None,
            },
        ],
        "transactions": [],
    }
    p1 = _cli_import(initial)
    assert p1.returncode == 0, p1.stderr

    newer = {
        "schema_version": 1,
        "exported_at": "2026-12-19T11:00:00.000Z",
        "accounts": [],
        "categories": [
            {
                "id": root_a,
                "parent_id": None,
                "name": "Root A",
                "kind": "expense",
                "color": None,
                "icon": None,
                "updated_at": "2026-12-19T11:00:00.000Z",
                "deleted_at": None,
            },
            {
                "id": root_b,
                "parent_id": None,
                "name": "Root B",
                "kind": "both",
                "color": None,
                "icon": None,
                "updated_at": "2026-12-19T11:00:00.000Z",
                "deleted_at": None,
            },
            {
                "id": child_c,
                "parent_id": root_b,
                "name": "Bonus Income",
                "kind": "income",
                "color": None,
                "icon": None,
                "updated_at": "2026-12-19T11:00:00.000Z",
                "deleted_at": None,
            },
        ],
        "transactions": [],
    }
    p2 = _cli_import(newer)
    assert p2.returncode == 0, p2.stderr

    cats = {
        c["id"]: c
        for c in api_client.get("/api/v1/categories", headers=auth_headers("analyst_ro")).json()[
            "categories"
        ]
    }
    assert cats[root_a]["kind"] == "expense"
    assert cats[child_c]["parent_id"] == root_b

def test_snapshot_roundtrip_with_soft_deleted_category_tombstones_and_parent_changes(
    api_client: httpx.Client,
    proxy_client: httpx.Client,
) -> None:
    """R2 Finding 2: soft-deleted children must not break full snapshot restore after parent edits."""
    root_a = "019b3500-0000-7000-8000-000000006201"
    root_b = "019b3500-0000-7000-8000-000000006202"
    child_c = "019b3500-0000-7000-8000-000000006203"

    # 1. Create root A (both), root B (both), and income child C under A
    for payload in (
        {"id": root_a, "parent_id": None, "name": "Root A", "kind": "both"},
        {"id": root_b, "parent_id": None, "name": "Root B", "kind": "both"},
        {"id": child_c, "parent_id": root_a, "name": "Deleted Income Child", "kind": "income"},
    ):
        r = api_client.post("/api/v1/categories", headers=auth_headers("hermes_rw"), json=payload)
        assert r.status_code == 201

    # 2. Soft-delete child C, then narrow A's kind to "expense" AND move A under B (Level 2)
    assert (
        api_client.delete(
            f"/api/v1/categories/{child_c}", headers=auth_headers("hermes_rw")
        ).status_code
        == 200
    )
    assert (
        api_client.patch(
            f"/api/v1/categories/{root_a}",
            headers=auth_headers("hermes_rw"),
            json={"kind": "expense", "parent_id": root_b},
        ).status_code
        == 200
    )

    # 3. Export full snapshot (including tombstones), wipe DB, and restore cleanly
    full_snap = _cli_export()
    reset_db()
    reimp = _cli_import(full_snap)
    assert reimp.returncode == 0, reimp.stderr

    cats = {
        c["id"]: c
        for c in api_client.get("/api/v1/categories", headers=auth_headers("analyst_ro")).json()[
            "categories"
        ]
    }
    assert set(cats.keys()) == {root_a, root_b}
    assert cats[root_a]["parent_id"] == root_b
    assert cats[root_a]["kind"] == "expense"

    # 4. Attempting to un-delete tombstone C under Level-2 A MUST still be rejected
    undelete = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-tombstone"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "category",
                    "entity": {
                        "id": child_c,
                        "parent_id": root_a,
                        "name": "Deleted Income Child",
                        "kind": "income",
                        "color": None,
                        "icon": None,
                        "updated_at": "2099-01-01T00:00:00.000Z",
                        "deleted_at": None,
                    },
                }
            ],
        },
    )
    assert undelete.status_code == 200
    res = undelete.json()["results"][0]
    assert res["status"] == "rejected"
    assert res["reason_code"] == "category_depth_exceeded"
    # 5. Tombstone cycle (A -> B -> A among soft-deleted categories) MUST be rejected
    # so exported snapshots always stay acyclic and restorable into an empty DB.
    cycle_push = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="dev-cycle"),
        json={
            "protocol_version": 1,
            "items": [
                {
                    "entity_type": "category",
                    "entity": {
                        "id": root_b,
                        "parent_id": root_a,
                        "name": "Root B",
                        "kind": "both",
                        "color": None,
                        "icon": None,
                        "updated_at": "2099-01-01T00:00:00.000Z",
                        "deleted_at": "2099-01-01T00:00:00.000Z",
                    },
                }
            ],
        },
    )
    assert cycle_push.status_code == 200
    c_res = cycle_push.json()["results"][0]
    assert c_res["status"] == "rejected"
    assert c_res["reason_code"] == "category_self_parent"


def test_alembic_upgrade_from_0001_initial_preserves_data_and_supports_transfer_swap(
    api_client: httpx.Client,
    proxy_client: httpx.Client,
) -> None:
    """Devin BUG_0001 & R2 Finding 3: upgrading from 0001_initial preserves data and transfer swap."""
    acc_a = "019b3500-0000-7000-8000-000000006301"
    acc_b = "019b3500-0000-7000-8000-000000006302"
    tg_id = "019b3500-0000-7000-8000-000000006300"

    for aid, name, cur in ((acc_a, "Mig A", "RUB"), (acc_b, "Mig B", "USD")):
        assert (
            api_client.post(
                "/api/v1/accounts",
                headers=auth_headers("hermes_rw"),
                json={"id": aid, "name": name, "currency": cur},
            ).status_code
            == 201
        )
    tr = api_client.post(
        "/api/v1/transfers",
        headers=auth_headers("hermes_rw"),
        json={
            "idempotency_key": tg_id,
            "from_account_id": acc_a,
            "to_account_id": acc_b,
            "from_amount_minor": 9500,
            "to_amount_minor": 100,
            "occurred_at": "2026-12-19T10:00:00.000Z",
            "note": "Initial A->B",
        },
    )
    assert tr.status_code == 201

    # Simulate an existing DB at 0001_initial upgrading to head (0002_deferrable_triggers)
    down = subprocess.run(
        compose_cmd(
            "exec",
            "-T",
            "runecash-api",
            "alembic",
            "-c",
            "alembic.ini",
            "downgrade",
            "0001_initial",
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert down.returncode == 0, down.stderr

    up = subprocess.run(
        compose_cmd(
            "exec",
            "-T",
            "runecash-api",
            "alembic",
            "-c",
            "alembic.ini",
            "upgrade",
            "head",
        ),
        capture_output=True,
        text=True,
        check=False,
    )
    assert up.returncode == 0, up.stderr

    health = proxy_client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.json()["schema_version"] == "0002_deferrable_triggers"

    # Verify data survived and CLI snapshot import supports swapping transfer direction A->B to B->A
    exported = _cli_export()
    assert len(exported["accounts"]) == 2
    swapped = json.loads(json.dumps(exported))
    for tx in swapped["transactions"]:
        tx["account_id"] = acc_b if tx["account_id"] == acc_a else acc_a
        tx["updated_at"] = "2099-01-01T00:00:00.000Z"
    p_swap = _cli_import(swapped)
    assert p_swap.returncode == 0, p_swap.stderr

def test_snapshot_roundtrip_long_deleted_category_chain_over_64_hops(
    api_client: httpx.Client,
) -> None:
    """Devin BUG_0002: acyclic tombstone chain > 64 hops restores cleanly without false depth error."""
    # Build an acyclic chain of 68 soft-deleted tombstones hanging off an active root, then
    # reparent that root under a new root, export full snapshot, wipe DB, and restore cleanly.
    chain_len = 70
    ids = [f"019b3500-0000-7000-8000-00000000a{idx:03d}" for idx in range(chain_len)]
    categories = []
    for idx, cid in enumerate(ids):
        is_deleted = idx >= 2
        categories.append(
            {
                "id": cid,
                "parent_id": None if idx == 0 else ids[idx - 1],
                "name": f"Cat {idx}",
                "kind": "expense",
                "color": None,
                "icon": None,
                "updated_at": "2026-12-19T10:00:00.000Z",
                "deleted_at": "2026-12-19T10:00:00.000Z" if is_deleted else None,
            }
        )

    snap = {
        "schema_version": 1,
        "exported_at": "2026-12-19T12:00:00.000Z",
        "accounts": [],
        "categories": categories,
        "transactions": [],
    }
    p1 = _cli_import(snap)
    assert p1.returncode == 0, p1.stderr

    exported = _cli_export()
    assert len(exported["categories"]) == chain_len

    reset_db()
    p2 = _cli_import(exported)
    assert p2.returncode == 0, p2.stderr

    active = api_client.get("/api/v1/categories", headers=auth_headers("analyst_ro")).json()[
        "categories"
    ]
    assert {c["id"] for c in active} == {ids[0], ids[1]}
