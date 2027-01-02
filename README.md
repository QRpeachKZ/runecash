# RuneCash

Local-First personal finance tracker with an offline-autonomous Android client (Rust + SQLite WAL + [`anomalyco/rune`](https://github.com/anomalyco/rune)), a self-hosted synchronization backend (FastAPI + PostgreSQL + Caddy), and multi-agent MCP integration (`runecash_mcp`).

## Core Invariants

- **Local-First:** The mobile app works 100% offline (accounts, 2-level categories, transactions, paired transfers, per-currency reports, `SnapshotV1` import/export, and transactional `sync_outbox`). Network sync is optional.
- **Integer minor units only:** `amount_minor > 0` (no floating-point money anywhere); cross-currency transfers are linked `transfer_out` + `transfer_in` pairs sharing `transfer_group_id`.
- **Strict 2-level categories:** Root (`parent_id = null`) -> subcategory, enforced by domain validation and DB triggers (PostgreSQL and SQLite).
- **Per-currency reporting:** Every account belongs to one ISO-4217 currency; balances and summaries are always grouped by currency and never summed across currencies (`RUB + USD` is forbidden).
- **Token-bound `origin` & deterministic SQL reports:** Every MCP instance binds its `origin` (`agent:<name>`) and `permissions` (`read_only` | `read_write`) to its API token (fail-fast on mismatch). Agent writes default to `confirmed` (`draft` only when explicitly requested), never expose an `origin` tool parameter, and log every action to append-only `audit_log`.

## Repository Layout

| Path | Description |
|---|---|
| `contracts/` | Frozen v1 contracts (`domain-rules.md`, `sync-protocol.md`, `snapshot-v1.md`) and executable JSON reference scenarios (`contracts/scenarios/`) |
| `mobile/` | Rust workspace: `runecash-domain`, `runecash-store` (SQLite WAL), `runecash-sync` (`runecash-sync-cli`), `runecash-app` (Rune Android/headless UI) |
| `server/` | FastAPI backend (`runecash_api`), multi-agent MCP server (`runecash_mcp`), and Docker Compose deployment (`server/deploy/`) |
| `tools/mk_to_runecash/` | One-time CLI converter from MISA Money Keeper `.xlsx` exports to canonical `runecash_snapshot.json` |
| `scripts/` | Contract validator (`validate_contracts.py`), compact E2E reporter (`e2e_summary.py`), and zero-mock two-halves sync E2E runner (`run-sync-e2e.sh`, `sync_e2e.py`) |
| `justfile` | Unified local task runner (`just gate` and auxiliary targets) |

---

## 1. Run the Self-Hosted Backend & MCP Stack (Docker Compose)

```bash
cd server/deploy
cp .env.example .env
chmod 600 .env
# Edit .env with your RUNECASH_DOMAIN and strong random secrets (`openssl rand -hex 32`)
docker compose up -d --build
```

Verify health:

```bash
curl -fsS https://<your-domain>/api/v1/health
curl -fsS http://127.0.0.1:8090/health
```

Caddy (`reverse-proxy`) exposes **only** `/api/v1/health`, `/api/v1/sync/push`, and `/api/v1/sync/pull` publicly; all agent routes return `403 route_not_exposed`. See `server/deploy/README.md` for snapshot CLI commands and rotating PostgreSQL backups (`server/deploy/backup.sh`: 14 daily + 4 weekly).

---

## 2. Connect an MCP Agent (`hermes` / `read_only`) & Query Reports

Each `runecash_mcp` container listens strictly on loopback (`127.0.0.1:<port>/mcp`) and requires `Authorization: Bearer <RUNECASH_MCP_AUTH_TOKEN>` on Streamable HTTP requests:

- **Read/Write Hermes (`agent:hermes`, default port `8090`):** registers 4 read tools (`get_accounts`, `list_categories`, `list_transactions`, `get_summary`) and 4 write tools (`add_transaction`, `add_transfer`, `update_transaction`, `delete_transaction`).
- **Read-Only Analyst (`RUNECASH_MCP_PERMISSIONS=read_only`):** registers **only** the 4 read tools; write tools are omitted from `tools/list` and blocked at the API layer (`403 insufficient_permissions`).

Example Streamable HTTP endpoint:

```text
URL:     http://127.0.0.1:8090/mcp
Header:  Authorization: Bearer <RUNECASH_MCP_HERMES_AUTH_TOKEN>
```

Or connect via `stdio` inside the container (no HTTP bearer token needed):

```bash
docker exec -i <compose-project>-runecash-mcp-hermes-1 \
  python -m runecash_mcp --transport stdio
```

See `server/runecash_mcp/SKILL.md` for the agent behavioral rules (confirmed-by-default writes, UUIDv7 `idempotency_key` retries, and SQL-only per-currency reporting).

---

## 3. Build & Install the Android APK (`arm64-v8a`)

Rune builds Gradle-free Android APKs (`minSdk 26`, `targetSdk 35`, 16 KiB page aligned via `zipalign -P 16`).

```bash
# Compact release APK (~26 MiB) -> mobile/dist/runecash-release.apk
bash mobile/scripts/build-android-apk.sh --release

# Debug APK -> mobile/dist/runecash-debug.apk
just android-apk
```

To sign the release APK with your own keystore instead of an ephemeral self-signed keystore:

```bash
RUNECASH_KEYSTORE=/path/to/release.keystore \
RUNECASH_KEYSTORE_PASS='<keystore-password>' \
RUNECASH_KEY_ALIAS='runecash' \
bash mobile/scripts/build-android-apk.sh --release
```

Install on an `arm64-v8a` Android device over ADB:

```bash
adb install -r mobile/dist/runecash-release.apk
```

---

## 4. Run Verification Gates & E2E Suites

`just` in the repository root is the single verification entry point:

```bash
# Full unified gate (contracts + mobile + server Compose E2E + two-halves sync E2E + migration E2E)
just gate

# Individual suites
just contracts-test   # Validate frozen contracts & JSON reference scenarios
just mobile-gate      # cargo fmt --check, clippy -D warnings, cargo test --workspace
just server-gate      # ruff check + real Docker Compose PostgreSQL/API/MCP pytest E2E
just sync-e2e         # Zero-mock two-halves sync E2E across Track C, Track A, and Track B
just migration-e2e    # Money Keeper .xlsx -> SnapshotV1 CLI E2E suite

# Headless Rune UI suites (intentionally outside `just gate`)
just mobile-e2e       # Headless Rune element-tree interaction scenarios
just mobile-visual    # Headless Rune PNG visual captures (/tmp/runecash-e2e/visual/)
```

Full logs, Rune element trees, and PNG captures are written under `/tmp/runecash-e2e/`.
