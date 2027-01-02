"""E2E tests for Caddy reverse-proxy route allowlist, audit_log immutability, and backup.sh."""

from __future__ import annotations

import gzip
import os
import subprocess
from pathlib import Path

import httpx

from tests.e2e.conftest import DEPLOY_DIR, PROJECT_NAME, auth_headers, psql_exec


def test_reverse_proxy_allowlist_blocks_agent_routes(proxy_client: httpx.Client) -> None:
    # Public health allowed
    health = proxy_client.get("/api/v1/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["protocol_version"] == 1
    assert body["schema_version"] == "0002_deferrable_triggers"
    assert body["server_time"].endswith("Z")

    # Sync routes allowed
    pull = proxy_client.get(
        "/api/v1/sync/pull",
        headers=auth_headers("mobile_sync", device_id="proxy-test-dev"),
    )
    assert pull.status_code == 200

    push = proxy_client.post(
        "/api/v1/sync/push",
        headers=auth_headers("mobile_sync", device_id="proxy-test-dev"),
        json={"protocol_version": 1, "items": []},
    )
    assert push.status_code == 200

    # Agent & internal routes MUST be blocked by reverse-proxy even with valid agent tokens
    blocked_paths = [
        ("GET", "/api/v1/whoami"),
        ("GET", "/api/v1/accounts"),
        ("POST", "/api/v1/accounts"),
        ("GET", "/api/v1/categories"),
        ("GET", "/api/v1/transactions"),
        ("POST", "/api/v1/transactions"),
        ("POST", "/api/v1/transfers"),
        ("GET", "/api/v1/analytics/summary"),
        ("GET", "/docs"),
        ("GET", "/openapi.json"),
        ("GET", "/api/v1/sync/../accounts"),
    ]
    for method, path in blocked_paths:
        resp = proxy_client.request(method, path, headers=auth_headers("hermes_rw"))
        assert resp.status_code == 403, f"Proxy failed to block {method} {path}: {resp.status_code}"
        assert resp.json()["error"]["code"] == "route_not_exposed", path


def test_audit_log_is_append_only_at_db_layer(api_client: httpx.Client) -> None:
    acc_resp = api_client.post(
        "/api/v1/accounts",
        headers=auth_headers("hermes_rw"),
        json={
            "id": "019b3500-0000-7000-8000-000000007001",
            "name": "Audit Guard",
            "currency": "EUR",
            "opening_balance_minor": 0,
        },
    )
    assert acc_resp.status_code == 201

    upd_proc = psql_exec("UPDATE audit_log SET actor = 'tampered';", check=False)
    assert upd_proc.returncode != 0
    assert "append-only" in upd_proc.stderr

    del_proc = psql_exec("DELETE FROM audit_log;", check=False)
    assert del_proc.returncode != 0
    assert "append-only" in del_proc.stderr


def test_backup_script_creates_valid_gzipped_dump(tmp_path: Path) -> None:
    env = {
        **os.environ,
        "COMPOSE_PROJECT_NAME": PROJECT_NAME,
        "COMPOSE_FILE": f"{DEPLOY_DIR / 'docker-compose.yml'}:{DEPLOY_DIR / 'docker-compose.e2e.yml'}",
        "BACKUP_DIR": str(tmp_path / "backups"),
        "POSTGRES_USER": "runecash_e2e",
        "POSTGRES_DB": "runecash_e2e",
    }
    proc = subprocess.run(
        ["bash", str(DEPLOY_DIR / "backup.sh")],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    dumps = list((tmp_path / "backups" / "daily").glob("runecash-*.sql.gz"))
    assert len(dumps) == 1
    with gzip.open(dumps[0], "rt", encoding="utf-8") as fh:
        sql_text = fh.read()
    assert "CREATE TABLE public.transactions" in sql_text
    assert "CREATE SEQUENCE public.runecash_server_seq" in sql_text
