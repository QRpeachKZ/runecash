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

fn test_account(id: &str, name: &str, currency: &str, opening: i64) -> Account {
    Account {
        id: id.to_string(),
        name: name.to_string(),
        currency: currency.to_string(),
        opening_balance_minor: opening,
        opening_balance_at: "2026-12-01T00:00:00.000Z".to_string(),
        archived_at: None,
        updated_at: "2026-12-19T08:00:00.000Z".to_string(),
        deleted_at: None,
    }
}

fn test_category(
    id: &str,
    parent_id: Option<String>,
    kind: CategoryKind,
    updated_at: &str,
) -> Category {
    Category {
        id: id.to_string(),
        parent_id,
        name: format!("Category {id}"),
        kind,
        color: None,
        icon: None,
        updated_at: updated_at.to_string(),
        deleted_at: None,
    }
}

fn ack_all_outbox(store: &Store) {
    loop {
        let batch = store.pending_outbox_batch(500).unwrap();
        if batch.is_empty() {
            break;
        }
        let acked: Vec<_> = batch
            .iter()
            .map(|entry| (entry.entity_type, entry.entity_id.clone(), entry.local_rev))
            .collect();
        store.finish_push_batch(&acked, &[]).unwrap();
    }
}

fn transfer_leg(
    id: &str,
    account_id: &str,
    group: &str,
    tx_type: TransactionType,
    amount: i64,
) -> Transaction {
    Transaction {
        id: id.to_string(),
        account_id: account_id.to_string(),
        category_id: None,
        tx_type,
        amount_minor: amount,
        occurred_at: "2026-12-19T09:00:00.000Z".to_string(),
        note: None,
        tags: Vec::new(),
        transfer_group_id: Some(group.to_string()),
        status: TransactionStatus::Draft,
        origin: "mobile".to_string(),
        updated_at: "2026-12-19T09:00:00.000Z".to_string(),
        deleted_at: None,
    }
}

#[test]
fn store_transfer_group_status_and_delete_update_both_legs() {
    let store = Store::open_in_memory().unwrap();
    let acc_a = test_account("019b3500-0000-7000-8000-000000002801", "A", "RUB", 100_000);
    let acc_b = test_account("019b3500-0000-7000-8000-000000002802", "B", "RUB", 50_000);
    store.upsert_account(&acc_a).unwrap();
    store.upsert_account(&acc_b).unwrap();

    let group = "019b3500-0000-7000-8000-000000002803".to_string();
    let out_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000002804",
        &acc_a.id,
        &group,
        TransactionType::TransferOut,
        5_000,
    );
    let in_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000002805",
        &acc_b.id,
        &group,
        TransactionType::TransferIn,
        5_000,
    );
    store.create_transfer(&out_leg, &in_leg).unwrap();

    // Confirming one leg must confirm the sibling in the same transaction.
    let mut edited = out_leg.clone();
    edited.status = TransactionStatus::Confirmed;
    edited.updated_at = "2026-12-19T10:00:00.000Z".to_string();
    store.update_transfer_leg(&edited, true).unwrap();
    let sibling = store.get_transaction(&in_leg.id).unwrap().unwrap();
    assert_eq!(sibling.status, TransactionStatus::Confirmed);
    assert_eq!(sibling.updated_at, edited.updated_at);

    let balances = store.account_balances(true).unwrap();
    let bal_a = balances.iter().find(|b| b.account.id == acc_a.id).unwrap();
    let bal_b = balances.iter().find(|b| b.account.id == acc_b.id).unwrap();
    assert_eq!(bal_a.confirmed_balance_minor, 95_000);
    assert_eq!(bal_b.confirmed_balance_minor, 55_000);

    // Deleting the group tombstones BOTH legs and requeues both for sync.
    let deleted = store
        .soft_delete_transfer_group(&group, "2026-12-19T11:00:00.000Z".to_string())
        .unwrap();
    assert_eq!(deleted, 2);
    assert!(
        store
            .get_transaction(&out_leg.id)
            .unwrap()
            .unwrap()
            .deleted_at
            .is_some()
    );
    assert!(
        store
            .get_transaction(&in_leg.id)
            .unwrap()
            .unwrap()
            .deleted_at
            .is_some()
    );
    assert!(
        store
            .outbox_local_rev(SyncEntityType::Transaction, &out_leg.id)
            .unwrap()
            .is_some()
    );
    assert!(
        store
            .outbox_local_rev(SyncEntityType::Transaction, &in_leg.id)
            .unwrap()
            .is_some()
    );

    let balances = store.account_balances(true).unwrap();
    let bal_a = balances.iter().find(|b| b.account.id == acc_a.id).unwrap();
    let bal_b = balances.iter().find(|b| b.account.id == acc_b.id).unwrap();
    assert_eq!(bal_a.confirmed_balance_minor, 100_000);
    assert_eq!(bal_b.confirmed_balance_minor, 50_000);
}

#[test]
fn store_outbox_batch_defers_child_category_until_parent_acked() {
    let store = Store::open_in_memory().unwrap();
    // Root has a NEWER queued timestamp than its child (typical for imports that
    // preserve original updated_at values): naive ORDER BY ... LIMIT would pick the
    // child first and the server would reject it with no automatic retry.
    let root = Category {
        id: "019b3500-0000-7000-8000-000000002901".to_string(),
        parent_id: None,
        name: "Root".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: "2026-12-19T10:00:00.000Z".to_string(),
        deleted_at: None,
    };
    let child = Category {
        id: "019b3500-0000-7000-8000-000000002902".to_string(),
        parent_id: Some(root.id.clone()),
        name: "Child".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: "2026-12-19T09:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_category(&root).unwrap();
    store.upsert_category(&child).unwrap();

    let batch = store.pending_outbox_batch(1).unwrap();
    assert_eq!(batch.len(), 1);
    assert_eq!(batch[0].entity_id, root.id, "parent must be selected first");

    store
        .finish_push_batch(
            &[(
                SyncEntityType::Category,
                root.id.clone(),
                batch[0].local_rev,
            )],
            &[],
        )
        .unwrap();

    let batch2 = store.pending_outbox_batch(1).unwrap();
    assert_eq!(batch2.len(), 1);
    assert_eq!(
        batch2[0].entity_id, child.id,
        "child becomes eligible once the parent is acked"
    );
}

#[test]
fn store_sync_cursor_resets_when_server_url_changes() {
    let store = Store::open_in_memory().unwrap();
    let acc = test_account("019b3500-0000-7000-8000-000000002a01", "A", "RUB", 1000);
    store.upsert_account(&acc).unwrap();
    store
        .update_sync_config(
            Some("https://a.example.com"),
            Some("token-a"),
            Some("pixel-9-test"),
        )
        .unwrap();

    // Earn a cursor on server A and drain the outbox (fully synced state).
    store.apply_pulled_changes(&[], 42).unwrap();
    let batch = store.pending_outbox_batch(500).unwrap();
    let acked: Vec<(SyncEntityType, String, i64)> = batch
        .iter()
        .map(|e| (e.entity_type, e.entity_id.clone(), e.local_rev))
        .collect();
    store.finish_push_batch(&acked, &[]).unwrap();
    assert_eq!(store.outbox_count().unwrap(), 0);
    assert_eq!(store.get_sync_state().unwrap().last_synced_seq, 42);

    // Switching servers must reset the cursor and re-queue local state for bootstrap,
    // otherwise the new server's lower sequences would never be pulled.
    let st = store
        .update_sync_config(Some("https://b.example.com"), Some("token-b"), None)
        .unwrap();
    assert_eq!(st.last_synced_seq, 0);
    assert!(
        store.outbox_count().unwrap() > 0,
        "local entities must be re-queued for the new server"
    );

    // Re-saving the SAME url (e.g. token rotation) must not reset the cursor.
    store.apply_pulled_changes(&[], 7).unwrap();
    let st2 = store
        .update_sync_config(Some("https://b.example.com"), Some("token-b2"), None)
        .unwrap();
    assert_eq!(st2.last_synced_seq, 7);
}

#[test]
fn store_outbox_holds_transactions_until_account_and_child_category_acked() {
    let store = Store::open_in_memory().unwrap();
    let acc = test_account(
        "019b3500-0000-7000-8000-000000002b01",
        "Cards",
        "RUB",
        10_000,
    );
    let root = Category {
        id: "019b3500-0000-7000-8000-000000002b02".to_string(),
        parent_id: None,
        name: "Food".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: "2026-12-19T08:00:00.000Z".to_string(),
        deleted_at: None,
    };
    let child = Category {
        id: "019b3500-0000-7000-8000-000000002b03".to_string(),
        parent_id: Some(root.id.clone()),
        name: "Coffee".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: "2026-12-19T08:01:00.000Z".to_string(),
        deleted_at: None,
    };
    let tx = Transaction {
        id: "019b3500-0000-7000-8000-000000002b04".to_string(),
        account_id: acc.id.clone(),
        category_id: Some(child.id.clone()),
        tx_type: TransactionType::Expense,
        amount_minor: 35_000,
        occurred_at: "2026-12-19T08:02:00.000Z".to_string(),
        note: Some("Morning coffee".to_string()),
        tags: Vec::new(),
        transfer_group_id: None,
        status: TransactionStatus::Confirmed,
        origin: "mobile".to_string(),
        updated_at: "2026-12-19T08:02:00.000Z".to_string(),
        deleted_at: None,
    };

    store.upsert_account(&acc).unwrap();
    store.upsert_category(&root).unwrap();
    store.upsert_category(&child).unwrap();
    store.upsert_transaction(&tx).unwrap();

    // Small limit (2): account + root category fit; child is held back because it didn't fit
    // and tx waits for both account & child.
    let b_small = store.pending_outbox_batch(2).unwrap();
    let b_small_ids: Vec<&str> = b_small.iter().map(|e| e.entity_id.as_str()).collect();
    assert_eq!(b_small_ids, vec![acc.id.as_str(), root.id.as_str()]);

    // Full batch (500): account + root + child co-batch together in strict topological order,
    // while tx STILL waits until both its account and child category are acked.
    let b1 = store.pending_outbox_batch(500).unwrap();
    let b1_ids: Vec<&str> = b1.iter().map(|e| e.entity_id.as_str()).collect();
    assert_eq!(
        b1_ids,
        vec![acc.id.as_str(), root.id.as_str(), child.id.as_str()]
    );
    let ack1: Vec<_> = b1
        .iter()
        .map(|e| (e.entity_type, e.entity_id.clone(), e.local_rev))
        .collect();
    store.finish_push_batch(&ack1, &[]).unwrap();

    // Batch 2: transaction is now eligible once both its account and child category are acked.
    let b2 = store.pending_outbox_batch(500).unwrap();
    let b2_ids: Vec<&str> = b2.iter().map(|e| e.entity_id.as_str()).collect();
    assert_eq!(b2_ids, vec![tx.id.as_str()]);
}

#[test]
fn store_transfer_leg_amount_edit_syncs_same_currency_and_keeps_cross_currency_independent() {
    let store = Store::open_in_memory().unwrap();
    let rub_a = test_account(
        "019b3500-0000-7000-8000-000000002c01",
        "RUB A",
        "RUB",
        100_000,
    );
    let rub_b = test_account(
        "019b3500-0000-7000-8000-000000002c02",
        "RUB B",
        "RUB",
        20_000,
    );
    let usd_c = test_account(
        "019b3500-0000-7000-8000-000000002c03",
        "USD C",
        "USD",
        50_000,
    );
    store.upsert_account(&rub_a).unwrap();
    store.upsert_account(&rub_b).unwrap();
    store.upsert_account(&usd_c).unwrap();

    // Same-currency transfer: editing one leg's amount must update the sibling atomically.
    let g_same = "019b3500-0000-7000-8000-000000002c10".to_string();
    let mut same_out = transfer_leg(
        "019b3500-0000-7000-8000-000000002c11",
        &rub_a.id,
        &g_same,
        TransactionType::TransferOut,
        5_000,
    );
    let mut same_in = transfer_leg(
        "019b3500-0000-7000-8000-000000002c12",
        &rub_b.id,
        &g_same,
        TransactionType::TransferIn,
        5_000,
    );
    same_out.status = TransactionStatus::Confirmed;
    same_in.status = TransactionStatus::Confirmed;
    store.create_transfer(&same_out, &same_in).unwrap();

    let mut edited_same = same_out.clone();
    edited_same.amount_minor = 8_500;
    edited_same.updated_at = "2026-12-19T09:00:00.000Z".to_string(); // same ts -> must advance +1ms
    store.update_transfer_leg(&edited_same, false).unwrap();

    let out_after = store.get_transaction(&same_out.id).unwrap().unwrap();
    let in_after = store.get_transaction(&same_in.id).unwrap().unwrap();
    assert_eq!(out_after.amount_minor, 8_500);
    assert_eq!(in_after.amount_minor, 8_500);
    assert!(out_after.updated_at > same_out.updated_at);
    assert!(in_after.updated_at > same_in.updated_at);

    let bals = store.account_balances(true).unwrap();
    let bal_a = bals.iter().find(|b| b.account.id == rub_a.id).unwrap();
    let bal_b = bals.iter().find(|b| b.account.id == rub_b.id).unwrap();
    assert_eq!(bal_a.confirmed_balance_minor, 91_500);
    assert_eq!(bal_b.confirmed_balance_minor, 28_500);

    // Cross-currency transfer: editing RUB leg must NOT overwrite USD leg amount.
    let g_fx = "019b3500-0000-7000-8000-000000002c20".to_string();
    let mut fx_out = transfer_leg(
        "019b3500-0000-7000-8000-000000002c21",
        &rub_a.id,
        &g_fx,
        TransactionType::TransferOut,
        95_000,
    );
    let mut fx_in = transfer_leg(
        "019b3500-0000-7000-8000-000000002c22",
        &usd_c.id,
        &g_fx,
        TransactionType::TransferIn,
        1_000,
    );
    fx_out.status = TransactionStatus::Confirmed;
    fx_in.status = TransactionStatus::Confirmed;
    store.create_transfer(&fx_out, &fx_in).unwrap();

    let mut edited_fx = fx_out.clone();
    edited_fx.amount_minor = 97_000;
    edited_fx.updated_at = "2026-12-19T10:00:00.000Z".to_string();
    store.update_transfer_leg(&edited_fx, false).unwrap();

    assert_eq!(
        store
            .get_transaction(&fx_out.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        97_000
    );
    assert_eq!(
        store
            .get_transaction(&fx_in.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        1_000
    );
}

#[test]
fn store_transfer_note_edit_preserves_same_currency_fee_difference() {
    let store = Store::open_in_memory().unwrap();
    let rub_a = test_account(
        "019b3500-0000-7000-8000-000000002c31",
        "RUB fee source",
        "RUB",
        200_000,
    );
    let rub_b = test_account(
        "019b3500-0000-7000-8000-000000002c32",
        "RUB fee destination",
        "RUB",
        10_000,
    );
    let group = "019b3500-0000-7000-8000-000000002c33".to_string();
    let mut out_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000002c34",
        &rub_a.id,
        &group,
        TransactionType::TransferOut,
        101_000,
    );
    let mut in_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000002c35",
        &rub_b.id,
        &group,
        TransactionType::TransferIn,
        100_000,
    );
    out_leg.status = TransactionStatus::Confirmed;
    in_leg.status = TransactionStatus::Confirmed;

    let snap = SnapshotV1 {
        schema_version: SNAPSHOT_SCHEMA_VERSION,
        exported_at: "2026-12-19T09:30:00.000Z".to_string(),
        source: Some("runecash_mobile".to_string()),
        accounts: vec![rub_a, rub_b],
        categories: Vec::new(),
        transactions: vec![out_leg.clone(), in_leg.clone()],
    };
    store.import_snapshot_v1(&snap).unwrap();

    let mut note_edit = out_leg.clone();
    note_edit.note = Some("fee included".to_string());
    note_edit.updated_at = "2026-12-19T10:00:00.000Z".to_string();
    store.update_transfer_leg(&note_edit, true).unwrap();

    assert_eq!(
        store
            .get_transaction(&out_leg.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        101_000
    );
    assert_eq!(
        store
            .get_transaction(&in_leg.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        100_000
    );

    let mut amount_edit = store.get_transaction(&out_leg.id).unwrap().unwrap();
    amount_edit.amount_minor = 102_000;
    amount_edit.updated_at = "2026-12-19T10:01:00.000Z".to_string();
    store.update_transfer_leg(&amount_edit, false).unwrap();

    assert_eq!(
        store
            .get_transaction(&out_leg.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        102_000
    );
    assert_eq!(
        store
            .get_transaction(&in_leg.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        100_000
    );
}

#[test]
fn store_transfer_note_edit_versions_both_legs_for_atomic_lww() {
    let store_amount_editor = Store::open_in_memory().unwrap();
    let store_note_editor = Store::open_in_memory().unwrap();
    let rub_a = test_account(
        "019b3500-0000-7000-8000-000000003041",
        "RUB atomic source",
        "RUB",
        200_000,
    );
    let rub_b = test_account(
        "019b3500-0000-7000-8000-000000003042",
        "RUB atomic destination",
        "RUB",
        10_000,
    );
    let group = "019b3500-0000-7000-8000-000000003043".to_string();
    let mut out_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000003044",
        &rub_a.id,
        &group,
        TransactionType::TransferOut,
        100_000,
    );
    let mut in_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000003045",
        &rub_b.id,
        &group,
        TransactionType::TransferIn,
        100_000,
    );
    out_leg.status = TransactionStatus::Confirmed;
    in_leg.status = TransactionStatus::Confirmed;

    for store in [&store_amount_editor, &store_note_editor] {
        store.upsert_account(&rub_a).unwrap();
        store.upsert_account(&rub_b).unwrap();
        store.create_transfer(&out_leg, &in_leg).unwrap();
        ack_all_outbox(store);
    }

    // Device A edits the amount offline; its store propagates it to both legs.
    let mut amount_edit = store_amount_editor
        .get_transaction(&out_leg.id)
        .unwrap()
        .unwrap();
    amount_edit.amount_minor = 120_000;
    amount_edit.updated_at = "2026-12-19T10:00:00.000Z".to_string();
    store_amount_editor
        .update_transfer_leg(&amount_edit, false)
        .unwrap();

    // Device B starts from the pre-edit pair and only adds a note. Even though the
    // sibling's visible fields are unchanged, both legs must be versioned and queued
    // together: sync resolves LWW per transaction row, not per transfer group.
    let mut note_edit = store_note_editor
        .get_transaction(&out_leg.id)
        .unwrap()
        .unwrap();
    note_edit.note = Some("note wins later".to_string());
    note_edit.updated_at = "2026-12-19T11:00:00.000Z".to_string();
    store_note_editor
        .update_transfer_leg(&note_edit, false)
        .unwrap();

    let note_batch = store_note_editor.pending_outbox_batch(500).unwrap();
    let mut note_versions = note_batch
        .iter()
        .filter_map(|entry| match &entry.payload {
            SyncEntityPayload::Transaction(tx)
                if tx.transfer_group_id.as_deref() == Some(&group) =>
            {
                Some(tx.clone())
            }
            _ => None,
        })
        .collect::<Vec<_>>();
    note_versions.sort_by(|a, b| a.id.cmp(&b.id));
    let mut expected_ids = [out_leg.id.clone(), in_leg.id.clone()];
    expected_ids.sort();
    assert_eq!(
        note_versions
            .iter()
            .map(|tx| tx.id.as_str())
            .collect::<Vec<_>>(),
        expected_ids
            .iter()
            .map(|id| id.as_str())
            .collect::<Vec<_>>()
    );
    assert!(
        note_versions
            .iter()
            .all(|tx| tx.updated_at == note_edit.updated_at),
        "both transfer legs must carry the same atomic pair version"
    );
    assert!(
        note_versions.iter().all(|tx| tx.amount_minor == 100_000),
        "the note edit must carry forward the pre-edit amounts on both legs"
    );

    // Apply the rows Device B successfully pushed as server winners over Device A's
    // offline amount edit. The pair must converge to 1000/1000, not 1000/1200.
    let pulled = note_versions
        .into_iter()
        .enumerate()
        .map(|(idx, tx)| SyncPullChange {
            server_seq: idx as i64 + 1,
            payload: SyncEntityPayload::Transaction(tx),
        })
        .collect::<Vec<_>>();
    store_amount_editor
        .apply_pulled_changes(&pulled, 2)
        .unwrap();
    assert_eq!(
        store_amount_editor
            .get_transaction(&out_leg.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        100_000
    );
    assert_eq!(
        store_amount_editor
            .get_transaction(&in_leg.id)
            .unwrap()
            .unwrap()
            .amount_minor,
        100_000
    );
}

#[test]
fn store_transfer_delete_uses_single_pair_version_when_leg_versions_differ() {
    let store = Store::open_in_memory().unwrap();
    let rub_a = test_account(
        "019b3500-0000-7000-8000-000000003051",
        "RUB delete source",
        "RUB",
        200_000,
    );
    let rub_b = test_account(
        "019b3500-0000-7000-8000-000000003052",
        "RUB delete destination",
        "RUB",
        10_000,
    );
    store.upsert_account(&rub_a).unwrap();
    store.upsert_account(&rub_b).unwrap();

    let group = "019b3500-0000-7000-8000-000000003053".to_string();
    let mut out_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000003054",
        &rub_a.id,
        &group,
        TransactionType::TransferOut,
        100_000,
    );
    let mut in_leg = transfer_leg(
        "019b3500-0000-7000-8000-000000003055",
        &rub_b.id,
        &group,
        TransactionType::TransferIn,
        100_000,
    );
    // Imported/migrated pairs may carry different leg versions. Use a deletion timestamp
    // between them: per-leg monotonic advancement used to produce different delete versions.
    out_leg.updated_at = "2026-12-19T10:00:00.000Z".to_string();
    in_leg.updated_at = "2026-12-19T08:00:00.000Z".to_string();
    store.create_transfer(&out_leg, &in_leg).unwrap();

    store
        .soft_delete_transfer_group(&group, "2026-12-19T09:00:00.000Z".to_string())
        .unwrap();
    let out_after = store.get_transaction(&out_leg.id).unwrap().unwrap();
    let in_after = store.get_transaction(&in_leg.id).unwrap().unwrap();
    assert!(out_after.deleted_at.is_some());
    assert!(in_after.deleted_at.is_some());
    assert_eq!(
        out_after.updated_at, in_after.updated_at,
        "delete must version the transfer pair atomically"
    );
    assert_eq!(out_after.updated_at, "2026-12-19T10:00:00.001Z");
}

#[test]
fn store_edits_and_soft_deletes_advance_updated_at_monotonically() {
    assert_eq!(
        advance_updated_at("2026-12-19T12:00:00.000Z", "2026-12-19T12:00:00.000Z").unwrap(),
        "2026-12-19T12:00:00.001Z"
    );
    assert_eq!(
        advance_updated_at("2026-12-19T12:00:00.500Z", "2026-12-19T11:59:50.000Z").unwrap(),
        "2026-12-19T12:00:00.501Z"
    );
    assert_eq!(
        advance_updated_at("2026-12-19T12:00:00.500Z", "2026-12-19T12:00:01.000Z").unwrap(),
        "2026-12-19T12:00:01.000Z"
    );

    let store = Store::open_in_memory().unwrap();
    let base_ts = "2026-12-19T12:00:00.000Z";
    let older_ts = "2026-12-19T11:59:00.000Z";

    let mut acc = test_account("019b3500-0000-7000-8000-000000002d01", "A", "RUB", 1000);
    acc.updated_at = base_ts.to_string();
    store.upsert_account(&acc).unwrap();

    let archived = store
        .set_account_archived(&acc.id, Some(older_ts.to_string()), older_ts.to_string())
        .unwrap();
    assert_eq!(archived.updated_at, "2026-12-19T12:00:00.001Z");

    let del_acc = store
        .soft_delete_account(&acc.id, older_ts.to_string())
        .unwrap();
    assert_eq!(del_acc.updated_at, "2026-12-19T12:00:00.002Z");

    let cat = Category {
        id: "019b3500-0000-7000-8000-000000002d02".to_string(),
        parent_id: None,
        name: "Solo".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: base_ts.to_string(),
        deleted_at: None,
    };
    store.upsert_category(&cat).unwrap();
    let del_cat = store
        .soft_delete_category(&cat.id, base_ts.to_string())
        .unwrap();
    assert_eq!(del_cat.updated_at, "2026-12-19T12:00:00.001Z");

    let tx = Transaction {
        id: "019b3500-0000-7000-8000-000000002d03".to_string(),
        account_id: acc.id.clone(),
        category_id: None,
        tx_type: TransactionType::Expense,
        amount_minor: 500,
        occurred_at: base_ts.to_string(),
        note: None,
        tags: Vec::new(),
        transfer_group_id: None,
        status: TransactionStatus::Confirmed,
        origin: "mobile".to_string(),
        updated_at: base_ts.to_string(),
        deleted_at: None,
    };
    store.upsert_transaction(&tx).unwrap();
    let del_tx = store
        .soft_delete_transaction(&tx.id, older_ts.to_string())
        .unwrap();
    assert_eq!(del_tx.updated_at, "2026-12-19T12:00:00.001Z");
}

#[test]
fn store_history_search_supports_cyrillic_unicode_case_folding() {
    let store = Store::open_in_memory().unwrap();
    let acc = test_account(
        "019b3500-0000-7000-8000-000000002e01",
        "Карта",
        "RUB",
        50_000,
    );
    store.upsert_account(&acc).unwrap();

    let root = Category {
        id: "019b3500-0000-7000-8000-000000002e02".to_string(),
        parent_id: None,
        name: "Продукты".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: "2026-12-19T08:00:00.000Z".to_string(),
        deleted_at: None,
    };
    let child = Category {
        id: "019b3500-0000-7000-8000-000000002e03".to_string(),
        parent_id: Some(root.id.clone()),
        name: "Кофе".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: "2026-12-19T08:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_category(&root).unwrap();
    store.upsert_category(&child).unwrap();

    let coffee_tx = Transaction {
        id: "019b3500-0000-7000-8000-000000002e04".to_string(),
        account_id: acc.id.clone(),
        category_id: Some(child.id.clone()),
        tx_type: TransactionType::Expense,
        amount_minor: 35_000,
        occurred_at: "2026-12-19T08:30:00.000Z".to_string(),
        note: Some("Утренний кофе на вынос".to_string()),
        tags: vec!["Завтрак".to_string()],
        transfer_group_id: None,
        status: TransactionStatus::Confirmed,
        origin: "mobile".to_string(),
        updated_at: "2026-12-19T08:30:00.000Z".to_string(),
        deleted_at: None,
    };
    let newer_other = Transaction {
        id: "019b3500-0000-7000-8000-000000002e05".to_string(),
        account_id: acc.id.clone(),
        category_id: None,
        tx_type: TransactionType::Expense,
        amount_minor: 90_000,
        occurred_at: "2026-12-19T10:00:00.000Z".to_string(),
        note: Some("Такси домой".to_string()),
        tags: Vec::new(),
        transfer_group_id: None,
        status: TransactionStatus::Confirmed,
        origin: "mobile".to_string(),
        updated_at: "2026-12-19T10:00:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_transaction(&coffee_tx).unwrap();
    store.upsert_transaction(&newer_other).unwrap();

    for query in ["Кофе", "кофе", "КОФЕ", "продукты", "ПРОДУКТЫ", "завтрак"]
    {
        let hits = store
            .list_transactions(&TransactionFilter {
                search_text: Some(query.to_string()),
                limit: Some(1),
                ..Default::default()
            })
            .unwrap();
        assert_eq!(hits.len(), 1, "query '{query}' must match Cyrillic row");
        assert_eq!(hits[0].id, coffee_tx.id);
    }
}

#[test]
fn store_root_category_kind_change_and_delete_guard_active_children() {
    let store = Store::open_in_memory().unwrap();
    let root = Category {
        id: "019b3500-0000-7000-8000-000000002f01".to_string(),
        parent_id: None,
        name: "Mixed".to_string(),
        kind: CategoryKind::Both,
        color: None,
        icon: None,
        updated_at: "2026-12-19T08:00:00.000Z".to_string(),
        deleted_at: None,
    };
    let child_exp = Category {
        id: "019b3500-0000-7000-8000-000000002f02".to_string(),
        parent_id: Some(root.id.clone()),
        name: "Groceries".to_string(),
        kind: CategoryKind::Expense,
        color: None,
        icon: None,
        updated_at: "2026-12-19T08:01:00.000Z".to_string(),
        deleted_at: None,
    };
    let child_inc = Category {
        id: "019b3500-0000-7000-8000-000000002f03".to_string(),
        parent_id: Some(root.id.clone()),
        name: "Cashback".to_string(),
        kind: CategoryKind::Income,
        color: None,
        icon: None,
        updated_at: "2026-12-19T08:02:00.000Z".to_string(),
        deleted_at: None,
    };
    store.upsert_category(&root).unwrap();
    store.upsert_category(&child_exp).unwrap();
    store.upsert_category(&child_inc).unwrap();

    // Narrowing root kind to Expense conflicts with active Income child.
    let mut narrowed = root.clone();
    narrowed.kind = CategoryKind::Expense;
    narrowed.updated_at = "2026-12-19T09:00:00.000Z".to_string();
    let err = store.upsert_category(&narrowed).unwrap_err();
    assert_eq!(err.domain_code(), Some("category_kind_mismatch"));

    // Soft-deleting root while children are active must be rejected.
    let del_err = store
        .soft_delete_category(&root.id, "2026-12-19T09:01:00.000Z".to_string())
        .unwrap_err();
    assert_eq!(del_err.domain_code(), Some("category_has_active_children"));

    // After soft-deleting incompatible child, narrowing root kind succeeds;
    // after soft-deleting all children, deleting the root succeeds.
    store
        .soft_delete_category(&child_inc.id, "2026-12-19T09:02:00.000Z".to_string())
        .unwrap();
    store.upsert_category(&narrowed).unwrap();
    store
        .soft_delete_category(&child_exp.id, "2026-12-19T09:03:00.000Z".to_string())
        .unwrap();
    let deleted_root = store
        .soft_delete_category(&root.id, "2026-12-19T09:04:00.000Z".to_string())
        .unwrap();
    assert!(deleted_root.deleted_at.is_some());
}

#[test]
fn store_snapshot_import_applies_coordinated_category_kind_change() {
    let store = Store::open_in_memory().unwrap();
    let root = test_category(
        "019b3500-0000-7000-8000-000000003001",
        None,
        CategoryKind::Both,
        "2026-12-19T08:00:00.000Z",
    );
    let child = test_category(
        "019b3500-0000-7000-8000-000000003002",
        Some(root.id.clone()),
        CategoryKind::Income,
        "2026-12-19T08:01:00.000Z",
    );
    store.upsert_category(&root).unwrap();
    store.upsert_category(&child).unwrap();

    let mut imported_root = root.clone();
    imported_root.kind = CategoryKind::Expense;
    imported_root.updated_at = "2026-12-19T09:00:00.000Z".to_string();
    let mut imported_child = child.clone();
    imported_child.kind = CategoryKind::Expense;
    imported_child.updated_at = "2026-12-19T09:00:00.000Z".to_string();
    let snap = SnapshotV1 {
        schema_version: SNAPSHOT_SCHEMA_VERSION,
        exported_at: "2026-12-19T09:30:00.000Z".to_string(),
        source: Some("runecash_mobile".to_string()),
        accounts: Vec::new(),
        categories: vec![imported_root, imported_child],
        transactions: Vec::new(),
    };

    let stats = store.import_snapshot_v1(&snap).unwrap();
    assert_eq!(stats.applied, 2);
    assert_eq!(
        store.get_category(&root.id).unwrap().unwrap().kind,
        CategoryKind::Expense
    );
    assert_eq!(
        store.get_category(&child.id).unwrap().unwrap().kind,
        CategoryKind::Expense
    );
}

#[test]
fn store_snapshot_import_promotes_child_to_root_with_kind_change() {
    let store = Store::open_in_memory().unwrap();
    let parent = test_category(
        "019b3500-0000-7000-8000-000000003021",
        None,
        CategoryKind::Expense,
        "2026-12-19T08:00:00.000Z",
    );
    let child = test_category(
        "019b3500-0000-7000-8000-000000003022",
        Some(parent.id.clone()),
        CategoryKind::Expense,
        "2026-12-19T08:01:00.000Z",
    );
    store.upsert_category(&parent).unwrap();
    store.upsert_category(&child).unwrap();

    let mut promoted = child.clone();
    promoted.parent_id = None;
    promoted.kind = CategoryKind::Income;
    promoted.updated_at = "2026-12-19T09:00:00.000Z".to_string();
    let snap = SnapshotV1 {
        schema_version: SNAPSHOT_SCHEMA_VERSION,
        exported_at: "2026-12-19T09:30:00.000Z".to_string(),
        source: Some("runecash_mobile".to_string()),
        accounts: Vec::new(),
        categories: vec![promoted],
        transactions: Vec::new(),
    };

    let stats = store.import_snapshot_v1(&snap).unwrap();
    assert_eq!(stats.applied, 1);
    let after = store.get_category(&child.id).unwrap().unwrap();
    assert_eq!(after.parent_id, None);
    assert_eq!(after.kind, CategoryKind::Income);
}

#[test]
fn store_pull_promotes_child_to_root_before_attaching_new_child() {
    let store = Store::open_in_memory().unwrap();
    let parent = test_category(
        "019b3500-0000-7000-8000-000000003031",
        None,
        CategoryKind::Expense,
        "2026-12-19T08:00:00.000Z",
    );
    let child = test_category(
        "019b3500-0000-7000-8000-000000003032",
        Some(parent.id.clone()),
        CategoryKind::Expense,
        "2026-12-19T08:01:00.000Z",
    );
    store.upsert_category(&parent).unwrap();
    store.upsert_category(&child).unwrap();

    let mut promoted = child.clone();
    promoted.parent_id = None;
    promoted.updated_at = "2026-12-19T09:00:00.000Z".to_string();
    let grandchild = test_category(
        "019b3500-0000-7000-8000-000000003033",
        Some(child.id.clone()),
        CategoryKind::Expense,
        "2026-12-19T09:01:00.000Z",
    );

    let stats = store
        .apply_pulled_changes(
            &[
                SyncPullChange {
                    server_seq: 1,
                    payload: SyncEntityPayload::Category(promoted),
                },
                SyncPullChange {
                    server_seq: 2,
                    payload: SyncEntityPayload::Category(grandchild.clone()),
                },
            ],
            2,
        )
        .unwrap();

    assert_eq!(stats.applied, 2);
    assert_eq!(
        store.get_category(&child.id).unwrap().unwrap().parent_id,
        None
    );
    assert_eq!(
        store
            .get_category(&grandchild.id)
            .unwrap()
            .unwrap()
            .parent_id,
        Some(child.id)
    );
}

#[test]
fn store_pull_applies_coordinated_category_kind_change() {
    let store = Store::open_in_memory().unwrap();
    let root = test_category(
        "019b3500-0000-7000-8000-000000003011",
        None,
        CategoryKind::Expense,
        "2026-12-19T08:00:00.000Z",
    );
    let child = test_category(
        "019b3500-0000-7000-8000-000000003012",
        Some(root.id.clone()),
        CategoryKind::Expense,
        "2026-12-19T08:01:00.000Z",
    );
    store.upsert_category(&root).unwrap();
    store.upsert_category(&child).unwrap();

    let mut pulled_root = root.clone();
    pulled_root.kind = CategoryKind::Income;
    pulled_root.updated_at = "2026-12-19T09:00:00.000Z".to_string();
    let mut pulled_child = child.clone();
    pulled_child.kind = CategoryKind::Income;
    pulled_child.updated_at = "2026-12-19T09:00:00.000Z".to_string();

    let stats = store
        .apply_pulled_changes(
            &[
                SyncPullChange {
                    server_seq: 1,
                    payload: SyncEntityPayload::Category(pulled_root),
                },
                SyncPullChange {
                    server_seq: 2,
                    payload: SyncEntityPayload::Category(pulled_child),
                },
            ],
            2,
        )
        .unwrap();

    assert_eq!(stats.applied, 2);
    assert_eq!(
        store.get_category(&root.id).unwrap().unwrap().kind,
        CategoryKind::Income
    );
    assert_eq!(
        store.get_category(&child.id).unwrap().unwrap().kind,
        CategoryKind::Income
    );

    let mut incompatible_root = store.get_category(&root.id).unwrap().unwrap();
    incompatible_root.kind = CategoryKind::Expense;
    incompatible_root.updated_at = "2026-12-19T10:00:00.000Z".to_string();
    let err = store
        .apply_pulled_changes(
            &[SyncPullChange {
                server_seq: 3,
                payload: SyncEntityPayload::Category(incompatible_root),
            }],
            3,
        )
        .unwrap_err();
    assert_eq!(err.domain_code(), Some("category_kind_mismatch"));
    assert_eq!(
        store.get_category(&root.id).unwrap().unwrap().kind,
        CategoryKind::Income
    );
    assert_eq!(store.get_sync_state().unwrap().last_synced_seq, 2);
}

#[test]
fn store_category_tombstone_allows_narrowed_or_reparented_root_and_rejects_cycles() {
    let source = Store::open_in_memory().unwrap();
    let root = test_category(
        "019b3500-0000-7000-8000-000000003101",
        None,
        CategoryKind::Both,
        "2026-12-19T08:00:00.000Z",
    );
    let other_root = test_category(
        "019b3500-0000-7000-8000-000000003102",
        None,
        CategoryKind::Expense,
        "2026-12-19T08:00:00.000Z",
    );
    let income_child = test_category(
        "019b3500-0000-7000-8000-000000003103",
        Some(root.id.clone()),
        CategoryKind::Income,
        "2026-12-19T08:01:00.000Z",
    );
    source.upsert_category(&root).unwrap();
    source.upsert_category(&other_root).unwrap();
    source.upsert_category(&income_child).unwrap();

    // Soft-delete the income child, then narrow root kind from Both -> Expense.
    let deleted_child = source
        .soft_delete_category(&income_child.id, "2026-12-19T09:00:00.000Z".to_string())
        .unwrap();
    let mut narrowed_root = root.clone();
    narrowed_root.kind = CategoryKind::Expense;
    narrowed_root.updated_at = "2026-12-19T09:01:00.000Z".to_string();
    source.upsert_category(&narrowed_root).unwrap();

    // 1. Export with tombstones and import into a fresh SQLite DB.
    let exported = source.export_snapshot_v1(true).unwrap();
    let fresh_import = Store::open_in_memory().unwrap();
    let import_stats = fresh_import.import_snapshot_v1(&exported).unwrap();
    assert_eq!(import_stats.applied, 3);
    assert_eq!(
        fresh_import.get_category(&root.id).unwrap().unwrap().kind,
        CategoryKind::Expense
    );
    assert!(
        fresh_import
            .get_category(&income_child.id)
            .unwrap()
            .unwrap()
            .deleted_at
            .is_some()
    );

    // 2. Apply the same narrowed root + soft-deleted incompatible child via apply_pulled_changes.
    let fresh_pull = Store::open_in_memory().unwrap();
    let pull_stats = fresh_pull
        .apply_pulled_changes(
            &[
                SyncPullChange {
                    server_seq: 1,
                    payload: SyncEntityPayload::Category(narrowed_root.clone()),
                },
                SyncPullChange {
                    server_seq: 2,
                    payload: SyncEntityPayload::Category(deleted_child.clone()),
                },
            ],
            2,
        )
        .unwrap();
    assert_eq!(pull_stats.applied, 2);

    // 3. Reparenting narrowed_root (now with only tombstone child) under other_root creates a
    //    valid depth-3 tombstone chain that must also snapshot-roundtrip and pull cleanly.
    let mut reparented_root = narrowed_root.clone();
    reparented_root.parent_id = Some(other_root.id.clone());
    reparented_root.updated_at = "2026-12-19T09:02:00.000Z".to_string();
    source.upsert_category(&reparented_root).unwrap();

    let exported_reparented = source.export_snapshot_v1(true).unwrap();
    let fresh_reparented = Store::open_in_memory().unwrap();
    fresh_reparented
        .import_snapshot_v1(&exported_reparented)
        .unwrap();
    assert_eq!(
        fresh_reparented
            .get_category(&root.id)
            .unwrap()
            .unwrap()
            .parent_id,
        Some(other_root.id.clone())
    );

    // 4. Un-deleting the tombstone child re-enforces active-tree depth and kind invariants.
    let mut undeleted_kind = deleted_child.clone();
    undeleted_kind.deleted_at = None;
    undeleted_kind.updated_at = "2026-12-19T09:05:00.000Z".to_string();
    let kind_err = fresh_import.upsert_category(&undeleted_kind).unwrap_err();
    assert_eq!(kind_err.domain_code(), Some("category_kind_mismatch"));

    let mut undeleted_depth = deleted_child.clone();
    undeleted_depth.kind = CategoryKind::Expense;
    undeleted_depth.deleted_at = None;
    undeleted_depth.updated_at = "2026-12-19T09:06:00.000Z".to_string();
    let depth_err = fresh_reparented
        .upsert_category(&undeleted_depth)
        .unwrap_err();
    assert_eq!(depth_err.domain_code(), Some("category_depth_exceeded"));

    // 5. Cycles across tombstones are still rejected everywhere (store, snapshot, pull).
    let mut cyclic_parent = other_root.clone();
    cyclic_parent.parent_id = Some(income_child.id.clone());
    cyclic_parent.deleted_at = Some("2026-12-19T09:10:00.000Z".to_string());
    cyclic_parent.updated_at = "2026-12-19T09:10:00.000Z".to_string();
    let cycle_err = source.upsert_category(&cyclic_parent).unwrap_err();
    assert_eq!(cycle_err.domain_code(), Some("category_self_parent"));

    let mut cyclic_snap = exported_reparented.clone();
    for cat in &mut cyclic_snap.categories {
        if cat.id == other_root.id {
            cat.parent_id = Some(income_child.id.clone());
            cat.deleted_at = Some("2026-12-19T09:10:00.000Z".to_string());
            cat.updated_at = "2026-12-19T09:10:00.000Z".to_string();
        }
    }
    let snap_cycle_err = cyclic_snap.validate().unwrap_err();
    assert_eq!(snap_cycle_err.code, "category_self_parent");
}

#[test]
fn store_pull_and_snapshot_apply_reparented_root_with_soft_deleted_child_on_populated_db() {
    // Regression for F-1 / BUG_0001: on an ALREADY-POPULATED DB containing
    // (other_root, root R, active child C), receiving (soft-deleted C, reparented R) in
    // one batch via either `apply_pulled_changes` or `import_snapshot_v1` must succeed.
    let other_root = test_category(
        "019b3500-0000-7000-8000-000000003201",
        None,
        CategoryKind::Expense,
        "2026-12-19T08:00:00.000Z",
    );
    let root_r = test_category(
        "019b3500-0000-7000-8000-000000003202",
        None,
        CategoryKind::Both,
        "2026-12-19T08:00:00.000Z",
    );
    let active_child = test_category(
        "019b3500-0000-7000-8000-000000003203",
        Some(root_r.id.clone()),
        CategoryKind::Income,
        "2026-12-19T08:01:00.000Z",
    );

    let mut deleted_child = active_child.clone();
    deleted_child.deleted_at = Some("2026-12-19T09:00:00.000Z".to_string());
    deleted_child.updated_at = "2026-12-19T09:00:00.000Z".to_string();

    let mut reparented_r = root_r.clone();
    reparented_r.parent_id = Some(other_root.id.clone());
    reparented_r.kind = CategoryKind::Expense;
    reparented_r.updated_at = "2026-12-19T09:01:00.000Z".to_string();

    // 1. Sync Pull onto an already-synced DB
    let pull_store = Store::open_in_memory().unwrap();
    pull_store.upsert_category(&other_root).unwrap();
    pull_store.upsert_category(&root_r).unwrap();
    pull_store.upsert_category(&active_child).unwrap();
    ack_all_outbox(&pull_store);

    let pull_stats = pull_store
        .apply_pulled_changes(
            &[
                SyncPullChange {
                    server_seq: 10,
                    payload: SyncEntityPayload::Category(deleted_child.clone()),
                },
                SyncPullChange {
                    server_seq: 11,
                    payload: SyncEntityPayload::Category(reparented_r.clone()),
                },
            ],
            11,
        )
        .unwrap();
    assert_eq!(pull_stats.applied, 2);
    assert_eq!(
        pull_store
            .get_category(&root_r.id)
            .unwrap()
            .unwrap()
            .parent_id,
        Some(other_root.id.clone())
    );
    assert!(
        pull_store
            .get_category(&active_child.id)
            .unwrap()
            .unwrap()
            .deleted_at
            .is_some()
    );

    // 2. Snapshot Import onto an already-populated DB
    let snap_store = Store::open_in_memory().unwrap();
    snap_store.upsert_category(&other_root).unwrap();
    snap_store.upsert_category(&root_r).unwrap();
    snap_store.upsert_category(&active_child).unwrap();
    ack_all_outbox(&snap_store);

    let snap = SnapshotV1 {
        schema_version: SNAPSHOT_SCHEMA_VERSION,
        exported_at: "2026-12-19T09:05:00.000Z".to_string(),
        source: Some("runecash_mobile".to_string()),
        accounts: Vec::new(),
        categories: vec![
            other_root.clone(),
            reparented_r.clone(),
            deleted_child.clone(),
        ],
        transactions: Vec::new(),
    };
    let imp_stats = snap_store.import_snapshot_v1(&snap).unwrap();
    assert_eq!(imp_stats.applied, 2);
    assert_eq!(imp_stats.noop, 1);
    assert_eq!(
        snap_store
            .get_category(&root_r.id)
            .unwrap()
            .unwrap()
            .parent_id,
        Some(other_root.id.clone())
    );

    // 3. Outbox co-batches reparented_r AND deleted_child together so push never deadlocks!
    let batch = snap_store.pending_outbox_batch(500).unwrap();
    let batch_ids: Vec<&str> = batch.iter().map(|e| e.entity_id.as_str()).collect();
    assert_eq!(
        batch_ids,
        vec![reparented_r.id.as_str(), deleted_child.id.as_str()],
        "reparented parent and tombstoned child must co-batch in parent-before-child order"
    );

    // If the parent is marked rejected in outbox, the child MUST be held back.
    snap_store
        .finish_push_batch(
            &[],
            &[(
                SyncEntityType::Category,
                reparented_r.id.clone(),
                batch[0].local_rev,
                "invalid_field".to_string(),
                Some("simulated rejection".to_string()),
            )],
        )
        .unwrap();
    let after_reject = snap_store.pending_outbox_batch(500).unwrap();
    assert!(
        after_reject.is_empty(),
        "child must be held back when pending parent has last_error_code set"
    );
}

#[test]
fn store_create_transfer_rejects_duplicate_group_id_and_preserves_balances() {
    let store = Store::open_in_memory().unwrap();
    let acc_a = test_account("019b3500-0000-7000-8000-000000003301", "A", "RUB", 100_000);
    let acc_b = test_account("019b3500-0000-7000-8000-000000003302", "B", "USD", 10_000);
    store.upsert_account(&acc_a).unwrap();
    store.upsert_account(&acc_b).unwrap();

    let group = "019b3500-0000-7000-8000-000000003303".to_string();
    let mut out1 = transfer_leg(
        "019b3500-0000-7000-8000-000000003304",
        &acc_a.id,
        &group,
        TransactionType::TransferOut,
        95_000,
    );
    let mut in1 = transfer_leg(
        "019b3500-0000-7000-8000-000000003305",
        &acc_b.id,
        &group,
        TransactionType::TransferIn,
        1_000,
    );
    out1.status = TransactionStatus::Confirmed;
    in1.status = TransactionStatus::Confirmed;
    store.create_transfer(&out1, &in1).unwrap();

    // Second create_transfer with the SAME transfer_group_id and fresh leg IDs must fail
    // with `invalid_transfer` and leave account balances completely unchanged.
    let mut out2 = transfer_leg(
        "019b3500-0000-7000-8000-000000003306",
        &acc_a.id,
        &group,
        TransactionType::TransferOut,
        95_000,
    );
    let mut in2 = transfer_leg(
        "019b3500-0000-7000-8000-000000003307",
        &acc_b.id,
        &group,
        TransactionType::TransferIn,
        1_000,
    );
    out2.status = TransactionStatus::Confirmed;
    in2.status = TransactionStatus::Confirmed;
    let err = store.create_transfer(&out2, &in2).unwrap_err();
    assert_eq!(err.domain_code(), Some("invalid_transfer"));

    // Duplicate leg ID with a different group ID must also be rejected.
    let mut out3 = transfer_leg(
        &out1.id,
        &acc_a.id,
        "019b3500-0000-7000-8000-000000003308",
        TransactionType::TransferOut,
        5_000,
    );
    let mut in3 = transfer_leg(
        "019b3500-0000-7000-8000-000000003309",
        &acc_b.id,
        "019b3500-0000-7000-8000-000000003308",
        TransactionType::TransferIn,
        50,
    );
    out3.status = TransactionStatus::Confirmed;
    in3.status = TransactionStatus::Confirmed;
    let dup_leg_err = store.create_transfer(&out3, &in3).unwrap_err();
    assert_eq!(dup_leg_err.domain_code(), Some("invalid_transfer"));

    let balances = store.account_balances(true).unwrap();
    let bal_a = balances.iter().find(|b| b.account.id == acc_a.id).unwrap();
    let bal_b = balances.iter().find(|b| b.account.id == acc_b.id).unwrap();
    assert_eq!(bal_a.confirmed_balance_minor, 5_000);
    assert_eq!(bal_b.confirmed_balance_minor, 11_000);
}
