#!/usr/bin/env bash
# Zero-mock two-halves Sync E2E runner:
# Track C (mk-to-runecash) -> Track A (runecash-sync-cli + headless runecash-app)
# <-> Track B (Caddy reverse-proxy + FastAPI + PostgreSQL + read_write/read_only MCP)
set -euo pipefail

[ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-3}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
MOBILE_DIR="${REPO_ROOT}/mobile"
SERVER_DIR="${REPO_ROOT}/server"
DEPLOY_DIR="${SERVER_DIR}/deploy"

PROJECT_NAME="${RUNECASH_SYNC_E2E_PROJECT:-runecash-e2e-sync}"
LOG_DIR="${RUNECASH_E2E_LOG_DIR:-/tmp/runecash-e2e}/sync"
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/runecash-sync-e2e.XXXXXX")"
mkdir -p "${LOG_DIR}"

COMPOSE_CMD=(
  docker compose
  -p "${PROJECT_NAME}"
  -f "${DEPLOY_DIR}/docker-compose.yml"
  -f "${DEPLOY_DIR}/docker-compose.e2e.yml"
)

cleanup() {
  local rc=$?
  if [ "${rc}" -ne 0 ]; then
    "${COMPOSE_CMD[@]}" logs --tail=80 > "${LOG_DIR}/compose-failure.log" 2>&1 || true
    echo "--- docker compose logs (saved to ${LOG_DIR}/compose-failure.log) ---" >&2
    tail -n 40 "${LOG_DIR}/compose-failure.log" >&2 || true
  fi
  "${COMPOSE_CMD[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
  rm -rf "${WORK_DIR}"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# 1. Build real Rust mobile binaries (runecash-sync-cli + runecash-app)
if ! cargo build --manifest-path "${MOBILE_DIR}/Cargo.toml" \
  --bin runecash-sync-cli --bin runecash-app \
  > "${LOG_DIR}/cargo-build.log" 2>&1; then
  echo "--- cargo build failed (see ${LOG_DIR}/cargo-build.log) ---" >&2
  tail -n 30 "${LOG_DIR}/cargo-build.log" >&2 || true
  exit 1
fi

CLI_BIN="${MOBILE_DIR}/target/debug/runecash-sync-cli"
APP_BIN="${MOBILE_DIR}/target/debug/runecash-app"
[ -x "${CLI_BIN}" ] || { echo "Missing binary: ${CLI_BIN}" >&2; exit 1; }
[ -x "${APP_BIN}" ] || { echo "Missing binary: ${APP_BIN}" >&2; exit 1; }

# 2. Boot isolated real Docker Compose stack (PostgreSQL + FastAPI + Caddy + Hermes MCP + Readonly MCP)
"${COMPOSE_CMD[@]}" down -v --remove-orphans >/dev/null 2>&1 || true
if ! "${COMPOSE_CMD[@]}" up -d --build --wait > "${LOG_DIR}/compose-up.log" 2>&1; then
  echo "--- docker compose up failed (see ${LOG_DIR}/compose-up.log) ---" >&2
  tail -n 30 "${LOG_DIR}/compose-up.log" >&2 || true
  exit 1
fi

# 3. Execute all 8 real two-halves E2E journeys
uv run --directory "${SERVER_DIR}" python "${REPO_ROOT}/scripts/sync_e2e.py" \
  --repo-root "${REPO_ROOT}" \
  --work-dir "${WORK_DIR}" \
  --log-dir "${LOG_DIR}" \
  --project-name "${PROJECT_NAME}" \
  --cli-bin "${CLI_BIN}" \
  --app-bin "${APP_BIN}"
