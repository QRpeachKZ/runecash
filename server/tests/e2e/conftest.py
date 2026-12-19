"""Session-scoped Docker Compose E2E harness and DB reset helpers."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest

SERVER_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = SERVER_DIR.parent
DEPLOY_DIR = SERVER_DIR / "deploy"
SCENARIOS_DIR = REPO_ROOT / "contracts" / "scenarios"

PROJECT_NAME = os.environ.get("RUNECASH_E2E_PROJECT", "runecash-e2e-server")
PROXY_URL = os.environ.get("RUNECASH_PROXY_URL", "http://127.0.0.1:18080")
API_URL = os.environ.get("RUNECASH_API_URL", "http://127.0.0.1:18000")
MCP_RW_URL = os.environ.get("RUNECASH_MCP_RW_URL", "http://127.0.0.1:18090/mcp")
MCP_RO_URL = os.environ.get("RUNECASH_MCP_RO_URL", "http://127.0.0.1:18091/mcp")

TOKENS = {
    "mobile_sync": "e2e-mobile-sync-token",
    "hermes_rw": "e2e-hermes-rw-token",
    "analyst_ro": "e2e-analyst-ro-token",
}

MCP_AUTH_TOKENS = {
    "hermes_rw": "e2e-hermes-mcp-auth-token",
    "analyst_ro": "e2e-analyst-mcp-auth-token",
}


def compose_cmd(*args: str) -> list[str]:
    return [
        "docker",
        "compose",
        "-p",
        PROJECT_NAME,
        "-f",
        str(DEPLOY_DIR / "docker-compose.yml"),
        "-f",
        str(DEPLOY_DIR / "docker-compose.e2e.yml"),
        *args,
    ]


def load_scenario(filename: str) -> dict[str, Any]:
    return json.loads((SCENARIOS_DIR / filename).read_text(encoding="utf-8"))


def psql_exec(sql: str, *, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        compose_cmd(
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
        ),
        capture_output=True,
        text=True,
        check=check,
    )


def reset_db() -> None:
    psql_exec(
        "TRUNCATE TABLE audit_log, transactions, categories, accounts; "
        "ALTER SEQUENCE runecash_server_seq RESTART WITH 1;"
    )


def fetch_audit_rows(entity_id: str | None = None) -> list[dict[str, Any]]:
    where = f"WHERE entity_id = '{entity_id}'" if entity_id else ""
    sql = (
        "SELECT COALESCE(json_agg(row_to_json(t) ORDER BY created_at ASC, id ASC), '[]'::json) "
        f"FROM (SELECT id, entity_type, entity_id, action, actor, before, after, metadata, created_at "
        f"FROM audit_log {where}) t;"
    )
    proc = psql_exec(sql)
    raw = proc.stdout.strip() or "[]"
    return json.loads(raw)


def auth_headers(token_alias: str, *, device_id: str | None = None) -> dict[str, str]:
    headers = {"Authorization": f"Bearer {TOKENS[token_alias]}"}
    if device_id is not None:
        headers["X-Device-Id"] = device_id
    return headers


def mcp_http_client(token_alias: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        headers={"Authorization": f"Bearer {MCP_AUTH_TOKENS[token_alias]}"},
        timeout=15.0,
    )


@pytest.fixture(scope="session", autouse=True)
def e2e_stack() -> Iterator[None]:
    """Ensure the isolated E2E Docker Compose stack is running and always torn down."""
    managed_externally = os.environ.get("RUNECASH_E2E_MANAGED") == "1"
    if not managed_externally:
        subprocess.run(compose_cmd("down", "-v", "--remove-orphans"), check=False)
        subprocess.run(compose_cmd("up", "-d", "--build", "--wait"), check=True)
    try:
        yield
    finally:
        if not managed_externally:
            subprocess.run(compose_cmd("down", "-v", "--remove-orphans"), check=False)


@pytest.fixture(autouse=True)
def clean_database(e2e_stack: None) -> None:
    _ = e2e_stack
    reset_db()


@pytest.fixture()
def api_client() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=API_URL, timeout=15.0) as client:
        yield client


@pytest.fixture()
def proxy_client() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=PROXY_URL, timeout=15.0) as client:
        yield client
