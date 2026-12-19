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
