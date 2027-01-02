use runecash_app::state::{AppState, QuickEntryMode};
use runecash_domain::{Account, Transaction, TransactionType, new_uuidv7};
use runecash_store::TransactionFilter;

fn make_account(id: &str, name: &str, currency: &str, opening: i64) -> Account {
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

fn all_txs(state: &AppState) -> Vec<Transaction> {
    state
        .store
        .list_transactions(&TransactionFilter {
            limit: Some(500),
            ..Default::default()
        })
        .unwrap()
}

fn new_txs(state: &AppState, before: &[String]) -> Vec<Transaction> {
    all_txs(state)
        .into_iter()
        .filter(|t| !before.iter().any(|id| id == &t.id))
        .collect()
}

fn tx_ids(state: &AppState) -> Vec<String> {
    all_txs(state).into_iter().map(|t| t.id).collect()
}

fn active_pos(state: &AppState, account_id: &str) -> usize {
    state
        .active_accounts()
        .iter()
        .position(|b| b.account.id == account_id)
        .expect("account is active")
}

#[test]
fn quick_add_transfer_amount_and_date_regressions() {
    let db_path = std::env::temp_dir().join(format!("runecash-app-state-{}.db", new_uuidv7()));
    // SAFETY: this test binary runs exactly one test function, so no other thread can
    // observe these variables while they are being mutated.
    unsafe {
        std::env::set_var("RUNECASH_DB_PATH", &db_path);
        std::env::set_var("RUNECASH_NO_SEED", "1");
        std::env::remove_var("RUNECASH_START_SCREEN");
        std::env::remove_var("RUNECASH_SNAPSHOT_PATH");
    }
    let mut state = AppState::initialize(None);

    let rub_a = make_account(
        "019b3500-0000-7000-8000-000000004001",
        "RUB A",
        "RUB",
        100_000,
    );
    let rub_b = make_account("019b3500-0000-7000-8000-000000004002", "RUB B", "RUB", 0);
    let usd_c = make_account("019b3500-0000-7000-8000-000000004003", "USD C", "USD", 0);
    for acc in [&rub_a, &rub_b, &usd_c] {
        state.store.upsert_account(acc).unwrap();
    }
    state.reload_all();

    // --- Cross-currency transfer still honours the explicit destination amount. ---
    state.entry_mode = QuickEntryMode::Transfer;
    state.active_account_idx = active_pos(&state, &rub_a.id);
    state.transfer_dest_idx = active_pos(&state, &usd_c.id);
    state.calc_expr = "950".to_string();
    state.transfer_dest_amount.text = "10".to_string();
    let before = tx_ids(&state);
    state.submit_quick_add();
    let created = new_txs(&state, &before);
    assert_eq!(created.len(), 2, "cross-currency transfer creates two legs");
    let out_leg = created
        .iter()
        .find(|t| t.tx_type == TransactionType::TransferOut)
        .unwrap();
    let in_leg = created
        .iter()
        .find(|t| t.tx_type == TransactionType::TransferIn)
        .unwrap();
    assert_eq!(out_leg.amount_minor, 95_000);
    assert_eq!(in_leg.amount_minor, 1_000);
    assert_eq!(in_leg.account_id, usd_c.id);

    // --- Same-currency transfer ignores stale hidden destination text. ---
    // The destination field is hidden for same-currency transfers; a value left over
    // from an earlier cross-currency selection must never be saved invisibly.
    state.entry_mode = QuickEntryMode::Transfer;
    state.active_account_idx = active_pos(&state, &rub_a.id);
    state.transfer_dest_idx = active_pos(&state, &rub_b.id);
    state.calc_expr = "700".to_string();
    state.transfer_dest_amount.text = "10".to_string();
    let before = tx_ids(&state);
    state.submit_quick_add();
    let created = new_txs(&state, &before);
    assert_eq!(created.len(), 2, "same-currency transfer creates two legs");
    let out_leg = created
        .iter()
        .find(|t| t.tx_type == TransactionType::TransferOut)
        .unwrap();
    let in_leg = created
        .iter()
        .find(|t| t.tx_type == TransactionType::TransferIn)
        .unwrap();
    assert_eq!(out_leg.amount_minor, 70_000);
    assert_eq!(
        in_leg.amount_minor, 70_000,
        "same-currency credit must equal the debit, not a hidden stale value"
    );
    assert_eq!(in_leg.account_id, rub_b.id);
    assert_eq!(out_leg.transfer_group_id, in_leg.transfer_group_id);

    // --- Untouched date always saves "now", never a stale launch timestamp. ---
    state.entry_mode = QuickEntryMode::Expense;
    state.active_account_idx = active_pos(&state, &rub_a.id);
    state.quick_occurred_at = "2020-01-01T00:00:00.000Z".to_string();
    state.quick_date_overridden = false;
    assert!(
        !state.effective_occurred_at().starts_with("2020-01-01"),
        "without an explicit override the effective date must be the current time"
    );
    state.calc_expr = "5".to_string();
    let before = tx_ids(&state);
    state.submit_quick_add();
    let created = new_txs(&state, &before);
    assert_eq!(created.len(), 1);
    assert!(
        !created[0].occurred_at.starts_with("2020-01-01"),
        "entry saved with a stale untouched date: {}",
        created[0].occurred_at
    );

    // --- An explicit override is honoured, then cleared after saving. ---
    state.quick_occurred_at = "2026-12-01T10:00:00.000Z".to_string();
    state.quick_date_overridden = true;
    assert_eq!(state.effective_occurred_at(), "2026-12-01T10:00:00.000Z");
    state.calc_expr = "6".to_string();
    let before = tx_ids(&state);
    state.submit_quick_add();
    let created = new_txs(&state, &before);
    assert_eq!(created.len(), 1);
    assert_eq!(created[0].occurred_at, "2026-12-01T10:00:00.000Z");
    assert!(
        !state.quick_date_overridden,
        "override resets after a successful save"
    );

    // --- First shift with a stale untouched timestamp must shift from current time,
    //     and a second shift must move relative to that already-overridden date. ---
    state.quick_occurred_at = "2020-01-01T00:00:00.000Z".to_string();
    state.quick_date_overridden = false;
    state.shift_quick_date(-3_600_000);
    assert!(state.quick_date_overridden);
    assert!(
        !state.quick_occurred_at.starts_with("2019-12-31"),
        "first shift must compute from current time, not stale launch time: {}",
        state.quick_occurred_at
    );
    let after_first_shift = state.quick_occurred_at.clone();
    state.shift_quick_date(-3_600_000);
    let expected_second =
        runecash_domain::shift_timestamp_ms(&after_first_shift, -3_600_000).unwrap();
    assert_eq!(
        state.quick_occurred_at, expected_second,
        "second shift must advance from the already-overridden timestamp"
    );

    // --- Editing a same-currency transfer leg in History modal syncs BOTH legs' amounts. ---
    state.reload_history();
    let same_rub_out = state
        .history_txs
        .iter()
        .find(|t| t.tx_type == TransactionType::TransferOut && t.amount_minor == 70_000)
        .expect("same-currency transfer out leg")
        .clone();
    let same_group = same_rub_out.transfer_group_id.clone().unwrap();
    state.open_edit_modal(&same_rub_out.id);
    state
        .edit_modal
        .as_mut()
        .unwrap()
        .amount_edit
        .replace_text("650");
    state.save_edit_modal();
    let pair: Vec<_> = all_txs(&state)
        .into_iter()
        .filter(|t| t.transfer_group_id.as_deref() == Some(same_group.as_str()))
        .collect();
    assert_eq!(pair.len(), 2);
    assert!(
        pair.iter().all(|t| t.amount_minor == 65_000),
        "editing a same-currency transfer leg in History must update both legs: {:?}",
        pair
    );

    // --- Bearer token input starts masked, saves cleanly, refreshes outbox_count on URL switch,
    //     and blocks sync config changes while a sync is in flight. ---
    assert!(
        !state.sync_token_edit.is_revealed(),
        "Bearer token input must be masked by default"
    );
    // Drain outbox first so we can verify save_sync_settings refreshes outbox_count after URL change.
    loop {
        let pending = state.store.pending_outbox_batch(500).unwrap();
        if pending.is_empty() {
            break;
        }
        let ack: Vec<_> = pending
            .iter()
            .map(|e| (e.entity_type, e.entity_id.clone(), e.local_rev))
            .collect();
        state.store.finish_push_batch(&ack, &[]).unwrap();
    }
    state.reload_all();
    assert_eq!(state.outbox_count, 0);

    state.sync_url_edit.text = "https://server-a.example.com".to_string();
    state.sync_token_edit.replace_str("token-a");
    assert!(state.save_sync_settings());
    assert!(
        state.outbox_count > 0,
        "save_sync_settings must refresh outbox_count after server_url change re-queues bootstrap"
    );
    assert_eq!(
        state.store.get_sync_state().unwrap().auth_token.as_deref(),
        Some("token-a")
    );
    state.sync_in_flight = true;
    state.sync_url_edit.text = "https://server-b.example.com".to_string();
    assert!(
        !state.save_sync_settings(),
        "must not switch server URL while sync is in flight"
    );
    assert_eq!(
        state.store.get_sync_state().unwrap().server_url.as_deref(),
        Some("https://server-a.example.com")
    );
    state.sync_in_flight = false;

    // SAFETY: same single-threaded reasoning as above; restore the process env.
    unsafe {
        std::env::remove_var("RUNECASH_DB_PATH");
        std::env::remove_var("RUNECASH_NO_SEED");
    }
    drop(state);
    let _ = std::fs::remove_file(&db_path);
    let _ = std::fs::remove_file(format!("{}-wal", db_path.display()));
    let _ = std::fs::remove_file(format!("{}-shm", db_path.display()));
}
