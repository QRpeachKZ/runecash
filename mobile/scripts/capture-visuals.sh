#!/usr/bin/env bash
set -euo pipefail

[ -r /etc/profile.d/runecash-toolchain.sh ] && . /etc/profile.d/runecash-toolchain.sh
export CARGO_BUILD_JOBS="${CARGO_BUILD_JOBS:-3}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MOBILE_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
REPO_ROOT="$(cd "$MOBILE_DIR/.." && pwd)"
OUT_DIR="${RUNECASH_E2E_LOG_DIR:-/tmp/runecash-e2e}/visual"
WORK_DIR="$(mktemp -d "${TMPDIR:-/tmp}/runecash-visual.XXXXXX")"
mkdir -p "$OUT_DIR"
trap 'rm -rf "$WORK_DIR"' EXIT

cargo build --manifest-path "$MOBILE_DIR/Cargo.toml" \
  --bin runecash-app --bin runecash-sync-cli \
  > "$OUT_DIR/build.log" 2>&1

APP_BIN="$MOBILE_DIR/target/debug/runecash-app"
CLI_BIN="$MOBILE_DIR/target/debug/runecash-sync-cli"

# Build rich, realistic fixture DB (RUB + USD, 2-level categories, agent:hermes, mobile, draft, clock skew)
VIS_DB="$WORK_DIR/visual.db"
"$CLI_BIN" --db "$VIS_DB" init-db > /dev/null

python3 - "$REPO_ROOT/contracts/scenarios/domain_invariants.json" "$WORK_DIR/vis-snap.json" <<'PY'
import json, sys
doc = json.load(open(sys.argv[1]))
cats = list(doc["categories"]["valid_tree"])
cats.extend([
    {
        "id": "019b3500-0000-7000-8000-000000000104",
        "parent_id": "019b3500-0000-7000-8000-000000000101",
        "name": "Coffee",
        "kind": "expense",
        "color": None,
        "icon": "coffee",
        "updated_at": "2026-12-19T08:00:03.000Z",
        "deleted_at": None,
    },
    {
        "id": "019b3500-0000-7000-8000-000000000105",
        "parent_id": None,
        "name": "Transport",
        "kind": "expense",
        "color": "#3d7eaa",
        "icon": "car",
        "updated_at": "2026-12-19T08:00:04.000Z",
        "deleted_at": None,
    },
    {
        "id": "019b3500-0000-7000-8000-000000000106",
        "parent_id": "019b3500-0000-7000-8000-000000000105",
        "name": "Taxi",
        "kind": "expense",
        "color": None,
        "icon": "car",
        "updated_at": "2026-12-19T08:00:05.000Z",
        "deleted_at": None,
    },
])
txs = list(doc["per_currency_aggregation"]["transactions"])
txs.extend([
    {
        "id": "019b3500-0000-7000-8000-000000000308",
        "account_id": "019b3500-0000-7000-8000-000000000001",
        "category_id": "019b3500-0000-7000-8000-000000000104",
        "type": "expense",
        "amount_minor": 32000,
        "occurred_at": "2026-12-19T08:30:00.000Z",
        "note": "Flat white",
        "tags": ["coffee"],
        "transfer_group_id": None,
        "status": "confirmed",
        "origin": "agent:hermes",
        "updated_at": "2026-12-19T08:30:00.000Z",
        "deleted_at": None,
    },
    {
        "id": "019b3500-0000-7000-8000-000000000309",
        "account_id": "019b3500-0000-7000-8000-000000000001",
        "category_id": "019b3500-0000-7000-8000-000000000106",
        "type": "expense",
        "amount_minor": 68000,
        "occurred_at": "2026-12-18T19:10:00.000Z",
        "note": "Airport taxi",
        "tags": ["trip"],
        "transfer_group_id": None,
        "status": "confirmed",
        "origin": "mobile",
        "updated_at": "2026-12-18T19:10:00.000Z",
        "deleted_at": None,
    },
])
snap = {
    "schema_version": 1,
    "exported_at": "2026-12-19T12:00:00.000Z",
    "source": "runecash_visual",
    "accounts": doc["per_currency_aggregation"]["accounts"],
    "categories": cats,
    "transactions": txs,
}
json.dump(snap, open(sys.argv[2], "w"), indent=2)
PY

"$CLI_BIN" --db "$VIS_DB" import-snapshot "$WORK_DIR/vis-snap.json" > /dev/null

# Configure realistic masked demo sync state + clock skew banner for screenshot 06
python3 - "$VIS_DB" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
con.execute(
    "UPDATE sync_state SET server_url = 'https://sync.runecash.example', "
    "auth_token = 'rc_demo_token_redacted', device_id = 'pixel-9-pro', "
    "last_synced_seq = 42, clock_skew_warning = 1, last_clock_skew_ms = 125000, "
    "last_sync_at = '2026-12-19T11:55:00.000Z' WHERE id = 1"
)
con.commit()
PY

# Script for Quick Add showing active calculator expression + smart autofill
cat > "$WORK_DIR/quick-add-input.json" <<'JSON'
{"events": [
  {"t": 0.05, "type": "tap", "key": "calc-3", "hold": 0.03},
  {"t": 0.14, "type": "tap", "key": "calc-2", "hold": 0.03},
  {"t": 0.23, "type": "tap", "key": "calc-0", "hold": 0.03}
]}
JSON

# Script for Reports expanding first RUB parent category to show Level-2 subcategories
cat > "$WORK_DIR/reports-expand.json" <<'JSON'
{"events": [
  {"t": 0.05, "type": "tap", "key": "report-cat-RUB-0", "hold": 0.03}
]}
JSON

capture() {
  local name="$1" screen="$2" theme="$3" script_arg="$4" at_sec="$5"
  local extra=()
  if [ -n "$script_arg" ]; then
    extra=(--script "$script_arg")
  fi
  RUNECASH_DB_PATH="$VIS_DB" RUNECASH_THEME="$theme" RUNECASH_LANG=en RUNECASH_START_SCREEN="$screen" \
    "$APP_BIN" --snap "$OUT_DIR/$name" --tree "$OUT_DIR/${name%.png}.tree.json" --scale 2 "${extra[@]}" --at "$at_sec" \
    > "$OUT_DIR/${name%.png}.log" 2>&1
  [ -s "$OUT_DIR/$name" ] || { echo "Missing PNG: $OUT_DIR/$name" >&2; exit 1; }
  printf 'PASS visual/%s (%s bytes)\n' "$name" "$(wc -c < "$OUT_DIR/$name")"
}

capture "01-quick-add-light.png" "quick_add" "light" "$WORK_DIR/quick-add-input.json" "0.55"
capture "02-quick-add-dark.png" "quick_add" "dark" "$WORK_DIR/quick-add-input.json" "0.55"
capture "03-history-badges.png" "history" "light" "" "0.25"
capture "04-accounts.png" "accounts" "light" "" "0.25"
capture "05-reports-multicurrency.png" "reports" "light" "$WORK_DIR/reports-expand.json" "0.35"
capture "06-settings-sync.png" "settings" "light" "" "0.25"
