use std::path::PathBuf;

use runecash_domain::*;
use runecash_store::*;
use serde_json::Value;

fn contracts_scenario_path(name: &str) -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../../contracts/scenarios")
        .join(name)
}

#[test]
fn store_enforces_per_currency_aggregation_and_category_triggers() {
    let raw = std::fs::read_to_string(contracts_scenario_path("domain_invariants.json"))
        .expect("read domain_invariants.json");
    let doc: Value = serde_json::from_str(&raw).unwrap();

    let store = Store::open_in_memory().unwrap();
    assert_eq!(store.schema_version().unwrap(), CURRENT_SCHEMA_VERSION);

    // Seed valid category tree and verify invalid mutations rejected by store & SQLite triggers.
    for val in doc["categories"]["valid_tree"].as_array().unwrap() {
        let cat: Category = serde_json::from_value(val.clone()).unwrap();
        store.upsert_category(&cat).unwrap();
    }
    for item in doc["categories"]["invalid_mutations"].as_array().unwrap() {
        let expected = item["expected_error_code"].as_str().unwrap();
        let cat: Category = serde_json::from_value(item["entity"].clone()).unwrap();
        let err = store.upsert_category(&cat).unwrap_err();
        assert_eq!(err.domain_code(), Some(expected), "case {}", item["case"]);
    }

    // Per-currency aggregation fixture
    let agg = &doc["per_currency_aggregation"];
    for val in agg["accounts"].as_array().unwrap() {
        let acc: Account = serde_json::from_value(val.clone()).unwrap();
        store.upsert_account(&acc).unwrap();
    }
    for val in agg["transactions"].as_array().unwrap() {
        let tx: Transaction = serde_json::from_value(val.clone()).unwrap();
        store.upsert_transaction(&tx).unwrap();
    }

    let balances = store.account_balances(true).unwrap();
    let expected_bal = agg["expected_account_balances"].as_object().unwrap();
    assert_eq!(balances.len(), expected_bal.len());
    for bal in &balances {
        let exp = &expected_bal[&bal.account.id];
        assert_eq!(bal.account.currency, exp["currency"].as_str().unwrap());
        assert_eq!(
            bal.confirmed_balance_minor,
            exp["confirmed_balance_minor"].as_i64().unwrap()
        );
        assert_eq!(
            bal.draft_delta_minor,
            exp["draft_delta_minor"].as_i64().unwrap()
        );
    }

    let report = store.period_report(None, None, None).unwrap();
    let expected_cur = agg["expected_currency_summary"]["by_currency"]
        .as_object()
        .unwrap();
    assert_eq!(report.by_currency.len(), expected_cur.len());
    for (cur, exp) in expected_cur {
        let got = &report.by_currency[cur];
        assert_eq!(got.income_minor, exp["income_minor"].as_i64().unwrap());
        assert_eq!(got.expense_minor, exp["expense_minor"].as_i64().unwrap());
        assert_eq!(got.net_minor, exp["net_minor"].as_i64().unwrap());
    }

    // Origin filter: "agent:" prefix matches all agent transactions
    let agent_txs = store
        .list_transactions(&TransactionFilter {
            origin: Some("agent:".to_string()),
            ..Default::default()
        })
        .unwrap();
    assert_eq!(agent_txs.len(), 2);
    assert!(agent_txs.iter().all(|t| t.origin == "agent:hermes"));

    // Origin immutability check on existing transaction
    let mut tampered = agent_txs[0].clone();
    tampered.origin = "mobile".to_string();
    tampered.updated_at = "2026-12-19T12:00:00.000Z".to_string();
    let err = store.upsert_transaction(&tampered).unwrap_err();
    assert_eq!(err.domain_code(), Some("origin_immutable"));
}

#[test]
fn store_snapshot_v1_roundtrip_and_idempotency() {
    let raw = std::fs::read_to_string(contracts_scenario_path("snapshot_v1.json")).unwrap();
    let doc: Value = serde_json::from_str(&raw).unwrap();

    let store = Store::open_in_memory().unwrap();
    let snap = SnapshotV1::from_json_value(&doc["valid_roundtrip"]["snapshot"]).unwrap();

    let first = store.import_snapshot_v1(&snap).unwrap();
    assert_eq!(first.applied, 9);
    assert_eq!(first.noop, 0);

    // Re-importing the exact same snapshot is 100% idempotent (0 applied, 9 noop)
    let second = store.import_snapshot_v1(&snap).unwrap();
    assert_eq!(
        second.applied,
        doc["valid_roundtrip"]["reimport_idempotency"]["expected_applied"]
            .as_u64()
            .unwrap() as usize
    );
    assert_eq!(
        second.noop,
        doc["valid_roundtrip"]["reimport_idempotency"]["expected_noop"]
            .as_u64()
            .unwrap() as usize
    );

    let balances = store.account_balances(true).unwrap();
    let exp_bal = doc["valid_roundtrip"]["expected_balances_after_import"]
        .as_object()
        .unwrap();
    for bal in balances {
        assert_eq!(
            bal.confirmed_balance_minor,
            exp_bal[&bal.account.id]["confirmed_balance_minor"]
                .as_i64()
                .unwrap()
        );
    }

    // Export and import into fresh store produces identical balances & deterministic JSON
    let exported = store.export_snapshot_v1(true).unwrap();
    let json_a = exported.to_canonical_json_pretty().unwrap();
    let fresh = Store::open_in_memory().unwrap();
    fresh.import_snapshot_v1(&exported).unwrap();
    let mut exported_b = fresh.export_snapshot_v1(true).unwrap();
    exported_b.exported_at = exported.exported_at.clone();
    assert_eq!(json_a, exported_b.to_canonical_json_pretty().unwrap());

    // Invalid snapshots abort atomically without modifying store
    let before_count = fresh.list_accounts(true).unwrap().len();
    for item in doc["invalid_snapshots"].as_array().unwrap() {
        let expected = item["expected_error_code"].as_str().unwrap();
        let res = SnapshotV1::from_json_value(&item["snapshot"])
            .map_err(StoreError::from)
            .and_then(|s| fresh.import_snapshot_v1(&s));
        let err = res.unwrap_err();
        assert_eq!(err.domain_code(), Some(expected), "case {}", item["case"]);
    }
    assert_eq!(fresh.list_accounts(true).unwrap().len(), before_count);
}

#[test]
fn store_outbox_local_rev_guards_inflight_modifications() {
    let store = Store::open_in_memory().unwrap();
    let acc = Account {
        id: "019b3500-0000-7000-8000-000000002701".to_string(),
        name: "Cards RUB".to_string(),
        currency: "RUB".to_string(),
        opening_balance_minor: 1000,
        opening_balance_at: "2026-12-01T00:00:00.000Z".to_string(),
        archived_at: None,
        updated_at: "2026-12-19T10:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_account(&acc).unwrap();
    let batch = store.pending_outbox_batch(500).unwrap();
    assert_eq!(batch.len(), 1);
    assert_eq!(batch[0].local_rev, 1);

    // Concurrent local edit happens while Push is in flight -> local_rev becomes 2.
    let mut edited = acc.clone();
    edited.name = "Cards RUB Updated".to_string();
    edited.updated_at = "2026-12-19T10:01:00.000Z".to_string();
    store.upsert_account(&edited).unwrap();

    // Push response for local_rev=1 arrives: MUST NOT delete outbox entry!
    let removed = store
        .finish_push_batch(&[(SyncEntityType::Account, acc.id.clone(), 1)], &[])
        .unwrap();
    assert_eq!(removed, 0);
    assert_eq!(store.outbox_count().unwrap(), 1);

    let batch2 = store.pending_outbox_batch(500).unwrap();
    assert_eq!(batch2[0].local_rev, 2);
    let removed2 = store
        .finish_push_batch(&[(SyncEntityType::Account, acc.id, 2)], &[])
        .unwrap();
    assert_eq!(removed2, 1);
    assert_eq!(store.outbox_count().unwrap(), 0);
}
