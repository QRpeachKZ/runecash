#!/usr/bin/env bash
# Token-efficient Docker Compose E2E runner for RuneCash server + MCP
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SERVER_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DEPLOY_DIR="${SERVER_DIR}/deploy"
PROJECT_NAME="${RUNECASH_E2E_PROJECT:-runecash-e2e-server}"

COMPOSE_CMD=(
  docker compose
  -p "${PROJECT_NAME}"
  -f "${DEPLOY_DIR}/docker-compose.yml"
  -f "${DEPLOY_DIR}/docker-compose.e2e.yml"
)

cleanup() {
  local rc=$?
  if [ "${rc}" -ne 0 ]; then
    echo "--- docker compose logs (on failure) ---" >&2
    "${COMPOSE_CMD[@]}" logs --tail=50 >&2 || true
  fi
  "${COMPOSE_CMD[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

# Ensure clean start
"${COMPOSE_CMD[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
"${COMPOSE_CMD[@]}" up -d --build --wait

export RUNECASH_E2E_MANAGED=1
export RUNECASH_E2E_PROJECT="${PROJECT_NAME}"
export RUNECASH_PROXY_URL="http://127.0.0.1:18080"
export RUNECASH_API_URL="http://127.0.0.1:18000"
export RUNECASH_MCP_RW_URL="http://127.0.0.1:18090/mcp"
export RUNECASH_MCP_RO_URL="http://127.0.0.1:18091/mcp"

uv run --directory "${SERVER_DIR}" pytest -q tests/e2e
