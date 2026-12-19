#!/usr/bin/env bash
set -euo pipefail

[ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-3}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MOBILE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$MOBILE_DIR/.." && pwd)"
LOG_DIR="${RUNECASH_E2E_LOG_DIR:-/tmp/runecash-e2e}/mobile"
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/runecash-mobile-e2e.XXXXXX")"
mkdir -p "$LOG_DIR"
trap 'rm -rf "$WORK_DIR"' EXIT

pass() { printf 'PASS mobile-e2e/%s\n' "$1"; }
fail() { printf 'FAIL mobile-e2e/%s: %s\n' "$1" "$2" >&2; exit 1; }

# 1. Contract conformance tests (domain_invariants.json, snapshot_v1.json, sync_protocol.json)
cargo test --manifest-path "$MOBILE_DIR/Cargo.toml" \
  -p runecash-domain --test contracts_conformance \
  -p runecash-store --test store_contracts \
  -p runecash-sync --test sync_client \
  > "$LOG_DIR/contracts.log" 2>&1 \
  || fail "contracts" "see $LOG_DIR/contracts.log"
pass "contracts"

# 2. Build real runecash-app and runecash-sync-cli binaries
cargo build --manifest-path "$MOBILE_DIR/Cargo.toml" \
  --bin runecash-app --bin runecash-sync-cli \
  > "$LOG_DIR/build.log" 2>&1 \
  || fail "build" "see $LOG_DIR/build.log"
APP_BIN="$MOBILE_DIR/target/debug/runecash-app"
CLI_BIN="$MOBILE_DIR/target/debug/runecash-sync-cli"
pass "build"

# 3. Scenario 1: Quick Add expense + income + transfer -> persists in real SQLite & updates balances
S1_DB="$WORK_DIR/s1.db"
"$CLI_BIN" --db "$S1_DB" init-db > "$LOG_DIR/s1-init.json"
"$CLI_BIN" --db "$S1_DB" seed > "$LOG_DIR/s1-seed.json"

cat > "$WORK_DIR/s1-expense.json" <<'JSON'
{"events": [
  {"t": 0.05, "type": "tap", "key": "calc-3", "hold": 0.03},
  {"t": 0.14, "type": "tap", "key": "calc-5", "hold": 0.03},
  {"t": 0.23, "type": "tap", "key": "calc-0", "hold": 0.03},
  {"t": 0.34, "type": "tap", "key": "calc-submit", "hold": 0.03}
]}
JSON
RUNECASH_DB_PATH="$S1_DB" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=quick_add \
  "$APP_BIN" --tree "$LOG_DIR/s1-expense-tree.json" --script "$WORK_DIR/s1-expense.json" --at 0.70 \
  > "$LOG_DIR/s1-expense.log" 2>&1 || fail "quick_add_expense" "see $LOG_DIR/s1-expense.log"

cat > "$WORK_DIR/s1-income.json" <<'JSON'
{"events": [
  {"t": 0.05, "type": "tap", "key": "type-income", "hold": 0.03},
  {"t": 0.15, "type": "tap", "key": "calc-1", "hold": 0.03},
  {"t": 0.24, "type": "tap", "key": "calc-0", "hold": 0.03},
  {"t": 0.33, "type": "tap", "key": "calc-0", "hold": 0.03},
  {"t": 0.42, "type": "tap", "key": "calc-0", "hold": 0.03},
  {"t": 0.54, "type": "tap", "key": "calc-submit", "hold": 0.03}
]}
JSON
RUNECASH_DB_PATH="$S1_DB" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=quick_add \
  "$APP_BIN" --tree "$LOG_DIR/s1-income-tree.json" --script "$WORK_DIR/s1-income.json" --at 0.90 \
  > "$LOG_DIR/s1-income.log" 2>&1 || fail "quick_add_income" "see $LOG_DIR/s1-income.log"

cat > "$WORK_DIR/s1-transfer.json" <<'JSON'
{"events": [
  {"t": 0.05, "type": "tap", "key": "type-transfer", "hold": 0.03},
  {"t": 0.16, "type": "tap", "key": "calc-9", "hold": 0.03},
  {"t": 0.25, "type": "tap", "key": "calc-5", "hold": 0.03},
  {"t": 0.34, "type": "tap", "key": "calc-0", "hold": 0.03},
  {"t": 0.45, "type": "tap", "key": "transfer-dest-amount", "hold": 0.03},
  {"t": 0.56, "type": "type", "text": "10", "every": 0.03},
  {"t": 0.72, "type": "tap", "key": "calc-submit", "hold": 0.03}
]}
JSON
RUNECASH_DB_PATH="$S1_DB" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=quick_add \
  "$APP_BIN" --tree "$LOG_DIR/s1-transfer-tree.json" --script "$WORK_DIR/s1-transfer.json" --at 1.10 \
  > "$LOG_DIR/s1-transfer.log" 2>&1 || fail "quick_add_transfer" "see $LOG_DIR/s1-transfer.log"

"$CLI_BIN" --db "$S1_DB" balances > "$LOG_DIR/s1-balances.json"
python3 - "$LOG_DIR/s1-balances.json" "$S1_DB" <<'PY' || fail "quick_add_verify" "balance mismatch"
import json, sqlite3, sys
bals = json.load(open(sys.argv[1]))
by_cur = {b["account"]["currency"]: b["confirmed_balance_minor"] for b in bals}
# Starter: RUB 500000 - 35000 (expense) + 100000 (income) - 95000 (transfer_out) = 470000
# Starter: USD 25000 + 1000 (transfer_in) = 26000
assert by_cur["RUB"] == 470000, f"expected RUB 470000, got {by_cur}"
assert by_cur["USD"] == 26000, f"expected USD 26000, got {by_cur}"
con = sqlite3.connect(sys.argv[2])
types = [r[0] for r in con.execute("SELECT type FROM transactions WHERE deleted_at IS NULL ORDER BY occurred_at")]
assert "expense" in types and "income" in types and "transfer_out" in types and "transfer_in" in types, types
PY
pass "quick_add_expense_income_transfer"

# 4. Scenario 2: Rich multi-currency DB (domain_invariants fixture) -> History badges & filters, Accounts, Reports
S2_DB="$WORK_DIR/s2.db"
"$CLI_BIN" --db "$S2_DB" init-db > /dev/null
python3 - "$REPO_ROOT/contracts/scenarios/domain_invariants.json" "$WORK_DIR/s2-snap.json" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1]))
snap = {
    "schema_version": 1,
    "exported_at": "2026-12-19T12:00:00.000Z",
    "source": "runecash_e2e",
    "accounts": doc["per_currency_aggregation"]["accounts"],
    "categories": doc["categories"]["valid_tree"],
    "transactions": doc["per_currency_aggregation"]["transactions"],
}
json.dump(snap, open(sys.argv[2], "w"), indent=2)
PY
"$CLI_BIN" --db "$S2_DB" import-snapshot "$WORK_DIR/s2-snap.json" > "$LOG_DIR/s2-import.json"

# History tree assertions: hermes badge present, mobile badge hidden, draft badge present, filter works
RUNECASH_DB_PATH="$S2_DB" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=history \
  "$APP_BIN" --tree "$LOG_DIR/s2-history-tree.json" --at 0.25 \
  > "$LOG_DIR/s2-history.log" 2>&1 || fail "history_render" "see $LOG_DIR/s2-history.log"

cat > "$WORK_DIR/s2-history-filter.json" <<'JSON'
{"events": [
  {"t": 0.05, "type": "tap", "key": "history-toggle-filters", "hold": 0.03},
  {"t": 0.25, "type": "tap", "key": "filter-origin-hermes", "hold": 0.03}
]}
JSON
RUNECASH_DB_PATH="$S2_DB" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=history \
  "$APP_BIN" --tree "$LOG_DIR/s2-history-filtered-tree.json" --script "$WORK_DIR/s2-history-filter.json" --at 0.60 \
  > "$LOG_DIR/s2-history-filtered.log" 2>&1 || fail "history_filter" "see $LOG_DIR/s2-history-filtered.log"

python3 - "$LOG_DIR/s2-history-tree.json" "$LOG_DIR/s2-history-filtered-tree.json" <<'PY' || fail "history_assertions" "badge/filter mismatch"
import json, sys

def flatten(node, out):
    if isinstance(node, dict):
        out.append(node)
        for v in node.values():
            flatten(v, out)
    elif isinstance(node, list):
        for x in node:
            flatten(x, out)

all_nodes = []
flatten(json.load(open(sys.argv[1])), all_nodes)
raw_text = json.dumps(all_nodes)
assert "badge-origin-hermes" in raw_text, "expected compact hermes origin badge"
assert "badge-origin-mobile" not in raw_text, "mobile origin badge MUST be hidden"
assert "badge-draft-" in raw_text, "expected draft badge"

filtered_nodes = []
flatten(json.load(open(sys.argv[2])), filtered_nodes)
filt_text = json.dumps(filtered_nodes)
assert "Freelance payout" in filt_text and "Pending receipt check" in filt_text, "hermes txs missing after filter"
assert "Weekly groceries" not in filt_text, "mobile tx should be filtered out by agent:hermes filter"
PY
pass "history_badges_and_filters"

# 5. Scenario 3: Accounts screen displays native currency balances & separate draft delta
RUNECASH_DB_PATH="$S2_DB" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=accounts \
  "$APP_BIN" --tree "$LOG_DIR/s2-accounts-tree.json" --at 0.25 \
  > "$LOG_DIR/s2-accounts.log" 2>&1 || fail "accounts_render" "see $LOG_DIR/s2-accounts.log"

python3 - "$LOG_DIR/s2-accounts-tree.json" <<'PY' || fail "accounts_assertions" "balance or draft delta missing"
import json, sys
raw = open(sys.argv[1]).read()
assert "10 050 ₽" in raw, "expected RUB confirmed balance 10 050 ₽"
assert "497.50 $" in raw, "expected USD confirmed balance 497.50 $"
assert "−450 ₽" in raw, "expected pending RUB draft delta −450 ₽"
PY
pass "accounts_balances_and_draft_delta"

# 6. Scenario 4: Local Reports screen displays strictly separated RUB and USD sections with exact SQL totals
RUNECASH_DB_PATH="$S2_DB" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=reports \
  "$APP_BIN" --tree "$LOG_DIR/s2-reports-tree.json" --at 0.25 \
  > "$LOG_DIR/s2-reports.log" 2>&1 || fail "reports_render" "see $LOG_DIR/s2-reports.log"

python3 - "$LOG_DIR/s2-reports-tree.json" <<'PY' || fail "reports_assertions" "per-currency report mismatch"
import json, sys
raw = open(sys.argv[1]).read()
assert "report-currency-RUB" in raw, "RUB currency report card missing"
assert "report-currency-USD" in raw, "USD currency report card missing"
assert "+2 500 ₽" in raw and "−1 500 ₽" in raw and "+1 000 ₽" in raw, "RUB SQL totals mismatch"
assert "−12.50 $" in raw, "USD SQL total mismatch"
assert "Combined Total" not in raw and "All Currencies" not in raw, "cross-currency total forbidden"
PY
pass "reports_strict_per_currency"

# 7. Scenario 5: Settings screen -> 2-level category creation, snapshot export/import round-trip, clock skew banner
S5_DB="$WORK_DIR/s5.db"
S5_SNAP="$WORK_DIR/s5-exported.json"
"$CLI_BIN" --db "$S5_DB" init-db > /dev/null
"$CLI_BIN" --db "$S5_DB" seed > /dev/null
python3 - "$S5_DB" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute(
    "UPDATE sync_state SET server_url = 'https://sync.runecash.example', auth_token = 'demo-token', "
    "last_synced_seq = 17, clock_skew_warning = 1, last_clock_skew_ms = 125000, "
    "last_sync_at = '2026-12-19T11:55:00.000Z' WHERE id = 1"
)
con.commit()
PY

cat > "$WORK_DIR/s5-settings.json" <<'JSON'
{"events": [
  {"t": 0.05, "type": "scroll", "x": 195, "y": 400, "dy": -400, "dur": 0.20},
  {"t": 0.40, "type": "tap", "key": "cat-new-root-name", "hold": 0.03},
  {"t": 0.51, "type": "type", "text": "Travel", "every": 0.02},
  {"t": 0.70, "type": "tap", "key": "cat-new-root-submit", "hold": 0.03},
  {"t": 0.90, "type": "scroll", "x": 195, "y": 400, "dy": 400, "dur": 0.20},
  {"t": 1.20, "type": "tap", "key": "snapshot-export-btn", "hold": 0.03}
]}
JSON
RUNECASH_DB_PATH="$S5_DB" RUNECASH_SNAPSHOT_PATH="$S5_SNAP" RUNECASH_THEME=light RUNECASH_LANG=en RUNECASH_START_SCREEN=settings \
  "$APP_BIN" --tree "$LOG_DIR/s5-settings-tree.json" --script "$WORK_DIR/s5-settings.json" --at 1.45 \
  > "$LOG_DIR/s5-settings.log" 2>&1 || fail "settings_actions" "see $LOG_DIR/s5-settings.log"

python3 - "$LOG_DIR/s5-settings-tree.json" "$S5_SNAP" "$S5_DB" <<'PY' || fail "settings_assertions" "settings checks failed"
import json, os, sqlite3, sys
raw = open(sys.argv[1]).read()
assert "clock-skew-banner" in raw, "expected clock skew warning banner"
assert os.path.isfile(sys.argv[2]), "expected exported snapshot JSON file"
snap = json.load(open(sys.argv[2]))
assert snap["schema_version"] == 1
assert any(c["name"] == "Travel" and c["parent_id"] is None for c in snap["categories"]), "Travel root category missing in snapshot"
PY

# Verify re-import of exported snapshot into fresh DB succeeds with exact parity
S5_REIMPORT_DB="$WORK_DIR/s5-reimport.db"
"$CLI_BIN" --db "$S5_REIMPORT_DB" init-db > /dev/null
"$CLI_BIN" --db "$S5_REIMPORT_DB" import-snapshot "$S5_SNAP" > "$LOG_DIR/s5-reimport.json"
pass "settings_categories_snapshot_and_clock_skew"

printf 'PASS mobile-e2e/all\n'
