#!/usr/bin/env python3
"""Validate RuneCash frozen M0 contracts and executable JSON scenarios.

Outputs compact token-efficient lines (`PASS/FAIL contracts/<name> <ms>ms`) and
writes full validation trace logs to /tmp/runecash-e2e/contracts/.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from e2e_summary import ensure_suite_log_dir, open_log_nofollow

REPO_ROOT = Path(__file__).resolve().parent.parent
SCENARIOS_DIR = REPO_ROOT / "contracts" / "scenarios"
LOG_ROOT = Path(os.environ.get("RUNECASH_E2E_LOG_DIR", "/tmp/runecash-e2e"))

UUIDV7_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
TIMESTAMP_RE = re.compile(
    r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{3}Z$"
)
ORIGIN_RE = re.compile(r"^(mobile|migration|agent:[a-z0-9][a-z0-9_-]{0,47})$")
AGENT_ORIGIN_RE = re.compile(r"^agent:[a-z0-9][a-z0-9_-]{0,47}$")

VALID_CATEGORY_KINDS = {"expense", "income", "both"}
VALID_TX_TYPES = {"expense", "income", "transfer_out", "transfer_in"}
VALID_TX_STATUS = {"confirmed", "draft"}


def is_exact_int(val: Any) -> bool:
    return isinstance(val, int) and not isinstance(val, bool)


def is_valid_ts(val: Any) -> bool:
    if not isinstance(val, str) or not TIMESTAMP_RE.match(val):
        return False
    try:
        datetime.strptime(val, "%Y-%m-%dT%H:%M:%S.%fZ")
        return True
    except ValueError:
        return False


def parse_ts_ms(val: str) -> int:
    dt = datetime.strptime(val, "%Y-%m-%dT%H:%M:%S.%fZ")
    return int(dt.timestamp() * 1000)


def validate_account(acc: dict[str, Any]) -> str | None:
    if not isinstance(acc.get("id"), str) or not UUIDV7_RE.match(acc["id"]):
        return "invalid_uuidv7"
    name = acc.get("name")
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= 120):
        return "invalid_field"
    if not isinstance(acc.get("currency"), str) or not CURRENCY_RE.match(acc["currency"]):
        return "invalid_currency"
    if not is_exact_int(acc.get("opening_balance_minor")):
        return "invalid_amount"
    for ts_key in ("opening_balance_at", "updated_at"):
        if not is_valid_ts(acc.get(ts_key)):
            return "invalid_timestamp"
    for opt_ts in ("archived_at", "deleted_at"):
        if acc.get(opt_ts) is not None and not is_valid_ts(acc.get(opt_ts)):
            return "invalid_timestamp"
    return None


def validate_category(cat: dict[str, Any], existing_by_id: dict[str, dict[str, Any]]) -> str | None:
    cid = cat.get("id")
    if not isinstance(cid, str) or not UUIDV7_RE.match(cid):
        return "invalid_uuidv7"
    name = cat.get("name")
    if not isinstance(name, str) or not (1 <= len(name.strip()) <= 120):
        return "invalid_field"
    kind = cat.get("kind")
    if kind not in VALID_CATEGORY_KINDS:
        return "invalid_field"
    if not is_valid_ts(cat.get("updated_at")):
        return "invalid_timestamp"
    if cat.get("deleted_at") is not None and not is_valid_ts(cat.get("deleted_at")):
        return "invalid_timestamp"
    parent_id = cat.get("parent_id")
    if parent_id is not None:
        if not isinstance(parent_id, str) or not UUIDV7_RE.match(parent_id):
            return "invalid_uuidv7"
        if parent_id == cid:
            return "category_self_parent"
        # Check if existing root has active children before moving to level 2
        has_active_children = any(
            other.get("parent_id") == cid and other.get("deleted_at") is None
            for other in existing_by_id.values()
        )
        if has_active_children:
            return "category_has_active_children"
        parent = existing_by_id.get(parent_id)
        if parent is None:
            return "foreign_key_missing"
        if parent.get("parent_id") is not None:
            return "category_depth_exceeded"
        p_kind = parent.get("kind")
        if p_kind != "both" and kind != p_kind:
            return "category_kind_mismatch"
    return None


def validate_transaction(
    tx: dict[str, Any],
    accounts_by_id: dict[str, dict[str, Any]] | None = None,
    categories_by_id: dict[str, dict[str, Any]] | None = None,
    existing_tx: dict[str, Any] | None = None,
) -> str | None:
    if not isinstance(tx.get("id"), str) or not UUIDV7_RE.match(tx["id"]):
        return "invalid_uuidv7"
    if not isinstance(tx.get("account_id"), str) or not UUIDV7_RE.match(tx["account_id"]):
        return "invalid_uuidv7"
    if accounts_by_id is not None and tx["account_id"] not in accounts_by_id:
        return "foreign_key_missing"
    tx_type = tx.get("type")
    if tx_type not in VALID_TX_TYPES:
        return "invalid_field"
    amt = tx.get("amount_minor")
    if not is_exact_int(amt) or amt <= 0:
        return "invalid_amount"
    for ts_key in ("occurred_at", "updated_at"):
        if not is_valid_ts(tx.get(ts_key)):
            return "invalid_timestamp"
    if tx.get("deleted_at") is not None and not is_valid_ts(tx.get("deleted_at")):
        return "invalid_timestamp"
    status = tx.get("status")
    if status not in VALID_TX_STATUS:
        return "invalid_field"
    origin = tx.get("origin")
    if not isinstance(origin, str) or not ORIGIN_RE.match(origin):
        return "invalid_origin"
    if existing_tx is not None and existing_tx["origin"] != origin:
        return "origin_immutable"
    tags = tx.get("tags")
    if not isinstance(tags, list) or any(not isinstance(t, str) or not t.strip() for t in tags):
        return "invalid_field"
    cat_id = tx.get("category_id")
    tg_id = tx.get("transfer_group_id")
    if tx_type in ("transfer_out", "transfer_in"):
        if tg_id is None or not isinstance(tg_id, str) or not UUIDV7_RE.match(tg_id):
            return "invalid_transfer"
        if cat_id is not None:
            return "invalid_transfer"
    else:
        if tg_id is not None:
            return "invalid_transfer"
        if cat_id is not None:
            if not isinstance(cat_id, str) or not UUIDV7_RE.match(cat_id):
                return "invalid_uuidv7"
            if categories_by_id is not None and cat_id not in categories_by_id:
                return "foreign_key_missing"
    return None


def validate_snapshot(snap: dict[str, Any]) -> str | None:
    if snap.get("schema_version") != 1:
        return "unsupported_schema_version"
    if not is_valid_ts(snap.get("exported_at")):
        return "invalid_timestamp"

    accounts: dict[str, dict[str, Any]] = {}
    for acc in snap.get("accounts", []):
        err = validate_account(acc)
        if err:
            return err
        if acc["id"] in accounts:
            return "duplicate_entity_id"
        accounts[acc["id"]] = acc

    raw_cats = snap.get("categories", [])
    seen_cats: set[str] = set()
    for c in raw_cats:
        if c["id"] in seen_cats:
            return "duplicate_entity_id"
        seen_cats.add(c["id"])

    categories: dict[str, dict[str, Any]] = {}
    # Apply roots first, then children (topological)
    for tier in (
        [c for c in raw_cats if c.get("parent_id") is None],
        [c for c in raw_cats if c.get("parent_id") is not None],
    ):
        for cat in tier:
            err = validate_category(cat, categories)
            if err:
                return err
            categories[cat["id"]] = cat

    txs: dict[str, dict[str, Any]] = {}
    transfer_groups: dict[str, list[dict[str, Any]]] = {}
    for tx in snap.get("transactions", []):
        if tx["id"] in txs:
            return "duplicate_entity_id"
        err = validate_transaction(tx, accounts, categories)
        if err:
            return err
        txs[tx["id"]] = tx
        tg = tx.get("transfer_group_id")
        if tg is not None:
            transfer_groups.setdefault(tg, []).append(tx)

    for legs in transfer_groups.values():
        types = {leg["type"] for leg in legs}
        if snap.get("source") == "mk_to_runecash" and types != {"transfer_out", "transfer_in"}:
            return "invalid_transfer"
        if len(legs) > 2:
            return "invalid_transfer"
        if len(legs) == 2:
            if types != {"transfer_out", "transfer_in"}:
                return "invalid_transfer"
            if legs[0]["account_id"] == legs[1]["account_id"]:
                return "invalid_transfer"
    return None


def compute_balances(accounts: list[dict[str, Any]], transactions: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for acc in accounts:
        if acc.get("deleted_at") is not None:
            continue
        result[acc["id"]] = {
            "currency": acc["currency"],
            "confirmed_balance_minor": acc["opening_balance_minor"],
            "draft_delta_minor": 0,
        }
    for tx in transactions:
        if tx.get("deleted_at") is not None:
            continue
        entry = result[tx["account_id"]]
        sign = 1 if tx["type"] in ("income", "transfer_in") else -1
        delta = sign * tx["amount_minor"]
        if tx["status"] == "confirmed":
            entry["confirmed_balance_minor"] += delta
        else:
            entry["draft_delta_minor"] += delta
    return result


def check_domain_invariants(log: list[str]) -> None:
    data = json.loads((SCENARIOS_DIR / "domain_invariants.json").read_text(encoding="utf-8"))
    for item in data["accounts"]["valid"]:
        err = validate_account(item["entity"])
        assert err is None, f"valid account {item['case']} failed: {err}"
    for item in data["accounts"]["invalid"]:
        err = validate_account(item["entity"])
        assert err == item["expected_error_code"], (
            f"invalid account {item['case']}: expected {item['expected_error_code']}, got {err}"
        )

    cats: dict[str, dict[str, Any]] = {}
    for cat in data["categories"]["valid_tree"]:
        err = validate_category(cat, cats)
        assert err is None, f"valid category {cat['name']} failed: {err}"
        cats[cat["id"]] = cat
    for item in data["categories"]["invalid_mutations"]:
        err = validate_category(item["entity"], cats)
        assert err == item["expected_error_code"], (
            f"invalid category {item['case']}: expected {item['expected_error_code']}, got {err}"
        )

    regex = re.compile(data["origin_validation"]["regex"])
    for val in data["origin_validation"]["valid"]:
        assert regex.match(val), f"valid origin rejected: {val!r}"
    for val in data["origin_validation"]["invalid"]:
        assert not regex.match(val), f"invalid origin accepted: {val!r}"

    valid_accs = {a["entity"]["id"]: a["entity"] for a in data["accounts"]["valid"]}
    for item in data["transactions"]["invalid"]:
        err = validate_transaction(item["entity"], valid_accs, cats)
        assert err == item["expected_error_code"], (
            f"invalid tx {item['case']}: expected {item['expected_error_code']}, got {err}"
        )

    agg = data["per_currency_aggregation"]
    computed = compute_balances(agg["accounts"], agg["transactions"])
    assert computed == agg["expected_account_balances"], f"balance mismatch: {computed}"

    by_cur: dict[str, dict[str, int]] = {}
    acc_currency = {a["id"]: a["currency"] for a in agg["accounts"]}
    for tx in agg["transactions"]:
        if tx["deleted_at"] is not None or tx["status"] != "confirmed":
            continue
        if tx["type"] not in ("income", "expense"):
            continue
        cur = acc_currency[tx["account_id"]]
        bucket = by_cur.setdefault(cur, {"income_minor": 0, "expense_minor": 0, "net_minor": 0})
        if tx["type"] == "income":
            bucket["income_minor"] += tx["amount_minor"]
            bucket["net_minor"] += tx["amount_minor"]
        else:
            bucket["expense_minor"] += tx["amount_minor"]
            bucket["net_minor"] -= tx["amount_minor"]
    assert by_cur == agg["expected_currency_summary"]["by_currency"], f"currency summary mismatch: {by_cur}"
    log.append("domain_invariants: all accounts, 2-level categories, origins, transactions, balances, and per-currency summaries verified")


def check_snapshot_v1(log: list[str]) -> None:
    data = json.loads((SCENARIOS_DIR / "snapshot_v1.json").read_text(encoding="utf-8"))
    rt = data["valid_roundtrip"]
    err = validate_snapshot(rt["snapshot"])
    assert err is None, f"valid snapshot failed validation: {err}"
    balances = compute_balances(rt["snapshot"]["accounts"], rt["snapshot"]["transactions"])
    for acc_id, exp in rt["expected_balances_after_import"].items():
        assert balances[acc_id]["currency"] == exp["currency"]
        assert balances[acc_id]["confirmed_balance_minor"] == exp["confirmed_balance_minor"], (
            f"snapshot balance mismatch for {acc_id}: {balances[acc_id]} vs {exp}"
        )
    total_entities = (
        len(rt["snapshot"]["accounts"])
        + len(rt["snapshot"]["categories"])
        + len(rt["snapshot"]["transactions"])
    )
    assert rt["reimport_idempotency"]["expected_noop"] == total_entities

    for item in data["invalid_snapshots"]:
        err = validate_snapshot(item["snapshot"])
        assert err == item["expected_error_code"], (
            f"invalid snapshot {item['case']}: expected {item['expected_error_code']}, got {err}"
        )
    log.append("snapshot_v1: round-trip snapshot, balances, idempotency count, and 5 invalid rejection cases verified")


def canonical_entity(entity: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entity.items() if k != "server_seq"}


def simulate_push(state: dict[str, Any], push_req: dict[str, Any], device_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    accounts = {a["id"]: dict(a) for a in state.get("accounts", [])}
    categories = {c["id"]: dict(c) for c in state.get("categories", [])}
    transactions = {t["id"]: dict(t) for t in state.get("transactions", [])}
    audits: list[dict[str, Any]] = []
    apply_order: list[str] = []
    results_by_idx: dict[int, dict[str, Any]] = {}

    def tier(item: dict[str, Any]) -> int:
        et = item["entity_type"]
        if et == "account":
            return 0
        if et == "category":
            return 1 if item["entity"].get("parent_id") is None else 2
        return 3

    indexed = list(enumerate(push_req["items"]))
    indexed.sort(key=lambda pair: (tier(pair[1]), pair[0]))

    for idx, item in indexed:
        et = item["entity_type"]
        ent = item["entity"]
        eid = ent["id"]
        apply_order.append(eid)

        store = accounts if et == "account" else categories if et == "category" else transactions
        existing = store.get(eid)

        if existing is not None and canonical_entity(existing) == canonical_entity(ent):
            results_by_idx[idx] = {"entity_id": eid, "status": "noop"}
            continue

        if et == "account":
            err = validate_account(ent)
        elif et == "category":
            err = validate_category(ent, categories)
        else:
            err = validate_transaction(ent, accounts, categories, existing)

        if err is not None:
            results_by_idx[idx] = {"entity_id": eid, "status": "rejected", "reason_code": err}
            continue

        if existing is None:
            store[eid] = dict(ent)
            results_by_idx[idx] = {"entity_id": eid, "status": "applied"}
            continue

        inc_ts = ent["updated_at"]
        cur_ts = existing["updated_at"]
        if inc_ts > cur_ts:
            audits.append(
                {
                    "entity_type": et,
                    "entity_id": eid,
                    "action": "conflict_superseded",
                    "actor": f"mobile:{device_id}",
                    "losing_note": existing.get("note"),
                    "winning_note": ent.get("note"),
                }
            )
            store[eid] = dict(ent)
            results_by_idx[idx] = {"entity_id": eid, "status": "applied"}
        else:
            reason = "server_newer" if inc_ts < cur_ts else "equal_timestamp_server_wins"
            audits.append(
                {
                    "entity_type": et,
                    "entity_id": eid,
                    "action": "conflict_superseded",
                    "actor": f"mobile:{device_id}",
                    "losing_note": ent.get("note"),
                    "winning_note": existing.get("note"),
                }
            )
            results_by_idx[idx] = {"entity_id": eid, "status": "superseded", "reason_code": reason}

    ordered_results = [results_by_idx[i] for i in range(len(push_req["items"]))]
    return ordered_results, audits, apply_order


def check_sync_protocol(log: list[str]) -> None:
    data = json.loads((SCENARIOS_DIR / "sync_protocol.json").read_text(encoding="utf-8"))
    for sc in data["scenarios"]:
        sid = sc["id"]
        if "push_request" in sc:
            results, audits, order = simulate_push(sc["initial_server_state"], sc["push_request"], sc["device_id"])
            if "expected_apply_order" in sc:
                assert order == sc["expected_apply_order"], f"{sid}: order {order} != {sc['expected_apply_order']}"
            for got, exp in zip(results, sc["expected_results"], strict=True):
                assert got["entity_id"] == exp["entity_id"], f"{sid}: id mismatch"
                assert got["status"] == exp["status"], f"{sid}: status {got} != {exp}"
                if "reason_code" in exp:
                    assert got.get("reason_code") == exp["reason_code"], f"{sid}: reason {got} != {exp}"
            if "expected_audit_events" in sc:
                assert len(audits) == len(sc["expected_audit_events"]), f"{sid}: audit count mismatch"
                for got_a, exp_a in zip(audits, sc["expected_audit_events"], strict=True):
                    for k, v in exp_a.items():
                        assert got_a.get(k) == v, f"{sid}: audit mismatch on {k}: {got_a} vs {exp_a}"
        elif sid == "clock_skew_warning_threshold":
            threshold = sc["threshold_ms"]
            for c in sc["cases"]:
                skew = abs(parse_ts_ms(c["client_utc"]) - parse_ts_ms(c["server_time"]))
                assert skew == c["expected_skew_ms"], f"{sid}: skew {skew} != {c['expected_skew_ms']}"
                assert (skew > threshold) == c["expected_warning"], f"{sid}: warning mismatch for {c}"
        elif sid == "outbox_inflight_modification_preserved":
            deleted = (
                sc["push_status"] in ("applied", "noop", "superseded")
                and sc["pushed_local_rev"] == sc["current_local_rev_on_ack"]
            )
            assert deleted == sc["expected_outbox_deleted"]
        elif sid == "offline_bootstrap_snapshot_dedupe":
            for key in ("shared_snapshot_account_id", "offline_mobile_tx_id", "server_agent_tx_id"):
                assert UUIDV7_RE.match(sc[key]), f"{sid}: invalid UUIDv7 in {key}"
    log.append(f"sync_protocol: all {len(data['scenarios'])} sync scenarios verified")


def check_mcp_security(log: list[str]) -> None:
    data = json.loads((SCENARIOS_DIR / "mcp_security.json").read_text(encoding="utf-8"))
    registry = {t["token_alias"]: t for t in data["token_registry_fixtures"]}
    for t in registry.values():
        assert ORIGIN_RE.match(t["origin"]), f"invalid registry origin {t['origin']}"
        assert t["permissions"] in ("read_only", "read_write")
        assert t["scope"] in ("sync", "agent")

    for sc in data["scenarios"]:
        sid = sc["id"]
        if sid == "mcp_startup_fail_fast_invalid_origin":
            for c in sc["cases"]:
                env_origin = c["env_origin"]
                valid_fmt = bool(AGENT_ORIGIN_RE.match(env_origin))
                token_match = True
                if "token_alias" in c:
                    token_match = registry[c["token_alias"]]["origin"] == env_origin
                should_fail = not (valid_fmt and token_match)
                assert should_fail == c["expected_exit_nonzero"], f"{sid}: failed for {c}"
        elif sid == "api_rejects_origin_spoofing":
            tok = registry[sc["token_alias"]]
            assert sc["request_payload"]["origin"] != tok["origin"]
            assert sc["expected_http_status"] == 403
            assert sc["expected_error_code"] == "origin_mismatch"
        elif sid == "read_only_mcp_omits_write_tools":
            assert registry[sc["token_alias"]]["permissions"] == "read_only"
            assert not (set(sc["expected_registered_tools"]) & set(sc["expected_omitted_tools"]))
        elif sid == "agent_write_confirmed_default_and_explicit_draft":
            assert UUIDV7_RE.match(sc["default_write"]["idempotency_key"])
            assert UUIDV7_RE.match(sc["explicit_draft_write"]["idempotency_key"])
            assert sc["default_write"]["expected_status"] == "confirmed"
            assert sc["explicit_draft_write"]["expected_status"] == "draft"
        elif sid == "idempotency_key_replay_and_conflict":
            assert UUIDV7_RE.match(sc["idempotency_key"])
            assert sc["first_call"]["amount_minor"] == sc["identical_replay"]["amount_minor"]
            assert sc["first_call"]["amount_minor"] != sc["conflicting_replay"]["amount_minor"]
    log.append(f"mcp_security: all {len(data['scenarios'])} MCP security scenarios verified")


def check_contract_docs_present(log: list[str]) -> None:
    required = [
        REPO_ROOT / "contracts" / "domain-rules.md",
        REPO_ROOT / "contracts" / "sync-protocol.md",
        REPO_ROOT / "contracts" / "snapshot-v1.md",
    ]
    for path in required:
        assert path.is_file() and path.stat().st_size > 200, f"missing or empty contract doc: {path}"
    log.append("contract_docs: all 3 frozen contract specs present")


def write_log_safe(log_path: Path, content: str) -> None:
    with open_log_nofollow(log_path) as fh:
        fh.write(content.encode("utf-8"))


def main() -> int:
    log_dir = ensure_suite_log_dir("contracts", root=LOG_ROOT)
    checks = [
        ("contract_docs", check_contract_docs_present),
        ("domain_invariants", check_domain_invariants),
        ("snapshot_v1", check_snapshot_v1),
        ("sync_protocol", check_sync_protocol),
        ("mcp_security", check_mcp_security),
    ]
    failed = 0
    for name, fn in checks:
        t0 = time.monotonic()
        trace: list[str] = []
        log_path = log_dir / f"{name}.log"
        try:
            fn(trace)
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            write_log_safe(log_path, "\n".join(trace) + "\n")
            print(f"PASS contracts/{name} {elapsed_ms}ms")
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - t0) * 1000)
            write_log_safe(log_path, "\n".join(trace + [f"ERROR: {exc!r}"]) + "\n")
            print(f"FAIL contracts/{name} {elapsed_ms}ms (log={log_path})")
            print(f"  | {exc}")
            failed += 1
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
