use std::collections::HashSet;
use std::path::PathBuf;

use rune::{AppHandle, SecretInput, TextEdit};
use runecash_domain::{
    Account, AccountBalance, Category, CategoryKind, PeriodReport, SnapshotV1, Transaction,
    TransactionStatus, TransactionType, advance_updated_at, calc_has_operator,
    eval_calc_expression, format_minor, format_minor_plain, format_utc_ms, month_bounds_utc,
    new_uuidv7, now_utc_ms, now_utc_rfc3339_ms, parse_minor, parse_utc_ms, shift_timestamp_ms,
    split_utc_parts,
};
use runecash_store::{
    AutofillSuggestion, Store, SyncState, TransactionFilter, seed_starter_if_empty,
};
use runecash_sync::{SyncClient, SyncClientConfig, validate_server_url};

use crate::i18n::Language;
use crate::theme::ThemeMode;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Screen {
    QuickAdd,
    History,
    Accounts,
    Reports,
    Settings,
}

impl Screen {
    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "history" => Self::History,
            "accounts" => Self::Accounts,
            "reports" => Self::Reports,
            "settings" => Self::Settings,
            _ => Self::QuickAdd,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum QuickEntryMode {
    Expense,
    Income,
    Transfer,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PeriodKind {
    Week,
    Month,
    All,
}

pub struct EditTxModal {
    pub tx_id: String,
    pub account_id: String,
    pub tx_type: TransactionType,
    pub origin: String,
    pub amount_edit: TextEdit,
    pub note_edit: TextEdit,
    pub status: TransactionStatus,
    pub confirm_delete: bool,
    pub error: Option<String>,
}

pub struct AppState {
    pub db_path: PathBuf,
    pub store: Store,
    pub app_handle: Option<AppHandle<AppState>>,

    // Navigation & Appearance
    pub screen: Screen,
    pub theme_mode: ThemeMode,
    pub language: Language,
    pub toast: Option<(String, bool)>, // (message, is_error)

    // Cached read models from SQLite (single source of truth)
    pub balances: Vec<AccountBalance>,
    pub categories: Vec<Category>,
    pub history_txs: Vec<Transaction>,
    pub period_report: PeriodReport,
    pub sync_state: SyncState,
    pub outbox_count: usize,
    pub outbox_rejected: usize,

    // Screen 1: Quick Add
    pub active_account_idx: usize,
    pub transfer_dest_idx: usize,
    pub entry_mode: QuickEntryMode,
    pub calc_expr: String,
    pub transfer_dest_amount: TextEdit,
    pub selected_parent_cat: Option<String>,
    pub selected_child_cat: Option<String>,
    pub note_open: bool,
    pub quick_note: TextEdit,
    pub quick_tags: TextEdit,
    pub quick_is_draft: bool,
    pub quick_occurred_at: String,
    /// True only when the user explicitly picked a date/time. When false, saves use the
    /// current time so an app left open across midnight never back-dates new entries.
    pub quick_date_overridden: bool,
    pub autofill: Option<AutofillSuggestion>,
    pub cat_picker_open: bool,
    pub cat_picker_search: TextEdit,
    pub date_modal_open: bool,

    // Screen 2: History
    pub history_period: PeriodKind,
    pub history_year: i32,
    pub history_month: u32,
    pub history_search: TextEdit,
    pub history_filters_open: bool,
    pub filter_account_id: Option<String>,
    pub filter_category_id: Option<String>,
    pub filter_status: Option<TransactionStatus>,
    pub filter_origin: Option<String>,
    pub edit_modal: Option<EditTxModal>,

    // Screen 3: Accounts
    pub new_acc_open: bool,
    pub new_acc_name: TextEdit,
    pub new_acc_currency: TextEdit,
    pub new_acc_opening: TextEdit,
    pub new_acc_error: Option<String>,

    // Screen 4: Local Reports
    pub report_period: PeriodKind,
    pub report_year: i32,
    pub report_month: u32,
    pub expanded_report_parents: HashSet<String>,

    // Screen 5: Settings & Data
    pub new_root_cat_name: TextEdit,
    pub new_root_cat_kind: CategoryKind,
    pub adding_sub_parent_id: Option<String>,
    pub new_sub_cat_name: TextEdit,
    pub cat_editor_error: Option<String>,
    pub snapshot_path_edit: TextEdit,
    pub sync_url_edit: TextEdit,
    pub sync_token_edit: SecretInput,
    pub sync_device_edit: TextEdit,
    pub sync_in_flight: bool,
}

impl AppState {
    pub fn initialize(app_handle: Option<AppHandle<AppState>>) -> Self {
        let db_path = resolve_db_path();
        let existed = db_path.exists();
        let store = Store::open(&db_path).expect("open RuneCash SQLite store");

        let no_seed = std::env::var("RUNECASH_NO_SEED").ok().as_deref() == Some("1");
        if !existed && !no_seed {
            let _ = seed_starter_if_empty(&store);
        }

        let env_theme = std::env::var("RUNECASH_THEME").ok();
        let theme_mode = env_theme
            .as_deref()
            .map(ThemeMode::parse)
            .or_else(|| {
                store
                    .get_pref("theme")
                    .ok()
                    .flatten()
                    .map(|v| ThemeMode::parse(&v))
            })
            .unwrap_or(ThemeMode::System);

        let env_lang = std::env::var("RUNECASH_LANG").ok();
        let language = env_lang
            .as_deref()
            .map(Language::parse)
            .or_else(|| {
                store
                    .get_pref("language")
                    .ok()
                    .flatten()
                    .map(|v| Language::parse(&v))
            })
            .unwrap_or(Language::En);

        let screen = std::env::var("RUNECASH_START_SCREEN")
            .ok()
            .map(|s| Screen::parse(&s))
            .unwrap_or(Screen::QuickAdd);

        let now = now_utc_rfc3339_ms();
        let (cur_year, cur_month, _, _, _) = split_utc_parts(&now).unwrap_or((2026, 12, 19, 12, 0));

        let sync_state = store.get_sync_state().expect("read sync_state");
        let default_snap_path = std::env::var("RUNECASH_SNAPSHOT_PATH").unwrap_or_else(|_| {
            db_path
                .parent()
                .map(|p| p.join("runecash_snapshot.json"))
                .unwrap_or_else(|| PathBuf::from("runecash_snapshot.json"))
                .to_string_lossy()
                .to_string()
        });

        let mut state = Self {
            db_path,
            store,
            app_handle,
            screen,
            theme_mode,
            language,
            toast: None,
            balances: Vec::new(),
            categories: Vec::new(),
            history_txs: Vec::new(),
            period_report: PeriodReport::default(),
            sync_url_edit: TextEdit::new(sync_state.server_url.clone().unwrap_or_default()),
            sync_token_edit: SecretInput::new(sync_state.auth_token.clone().unwrap_or_default())
                .single_line(),
            sync_device_edit: TextEdit::new(sync_state.device_id.clone()),
            sync_state,
            outbox_count: 0,
            outbox_rejected: 0,
            active_account_idx: 0,
            transfer_dest_idx: 1,
            entry_mode: QuickEntryMode::Expense,
            calc_expr: String::new(),
            transfer_dest_amount: TextEdit::new(""),
            selected_parent_cat: None,
            selected_child_cat: None,
            note_open: false,
            quick_note: TextEdit::new(""),
            quick_tags: TextEdit::new(""),
            quick_is_draft: false,
            quick_occurred_at: now,
            quick_date_overridden: false,
            autofill: None,
            cat_picker_open: false,
            cat_picker_search: TextEdit::new(""),
            date_modal_open: false,
            history_period: PeriodKind::All,
            history_year: cur_year,
            history_month: cur_month,
            history_search: TextEdit::new(""),
            history_filters_open: false,
            filter_account_id: None,
            filter_category_id: None,
            filter_status: None,
            filter_origin: None,
            edit_modal: None,
            new_acc_open: false,
            new_acc_name: TextEdit::new(""),
            new_acc_currency: TextEdit::new("USD"),
            new_acc_opening: TextEdit::new("0"),
            new_acc_error: None,
            report_period: PeriodKind::All,
            report_year: cur_year,
            report_month: cur_month,
            expanded_report_parents: HashSet::new(),
            new_root_cat_name: TextEdit::new(""),
            new_root_cat_kind: CategoryKind::Expense,
            adding_sub_parent_id: None,
            new_sub_cat_name: TextEdit::new(""),
            cat_editor_error: None,
            snapshot_path_edit: TextEdit::new(default_snap_path),
            sync_in_flight: false,
        };

        state.reload_all();
        state.ensure_default_category_selected();
        state
    }

    pub fn reload_all(&mut self) {
        self.balances = self.store.account_balances(true).unwrap_or_default();
        self.categories = self.store.list_categories(false).unwrap_or_default();
        self.sync_state = self
            .store
            .get_sync_state()
            .unwrap_or_else(|_| self.sync_state.clone());
        self.outbox_count = self.store.outbox_count().unwrap_or(0);
        self.outbox_rejected = self.store.outbox_rejected_count().unwrap_or(0);

        let active_count = self.active_accounts().len();
        if active_count > 0 {
            if self.active_account_idx >= active_count {
                self.active_account_idx = 0;
            }
            if self.transfer_dest_idx >= active_count
                || self.transfer_dest_idx == self.active_account_idx
            {
                self.transfer_dest_idx = (self.active_account_idx + 1) % active_count;
            }
        }
        self.reload_history();
        self.reload_report();
        self.refresh_autofill();
    }

    pub fn active_accounts(&self) -> Vec<&AccountBalance> {
        self.balances
            .iter()
            .filter(|b| b.account.archived_at.is_none())
            .collect()
    }

    pub fn current_account(&self) -> Option<&AccountBalance> {
        let active = self.active_accounts();
        active.get(self.active_account_idx).copied()
    }

    pub fn transfer_dest_account(&self) -> Option<&AccountBalance> {
        let active = self.active_accounts();
        if active.len() < 2 {
            return None;
        }
        let idx = if self.transfer_dest_idx == self.active_account_idx {
            (self.active_account_idx + 1) % active.len()
        } else {
            self.transfer_dest_idx % active.len()
        };
        active.get(idx).copied()
    }

    pub fn root_categories_for_mode(&self) -> Vec<&Category> {
        let tx_type = match self.entry_mode {
            QuickEntryMode::Expense => TransactionType::Expense,
            QuickEntryMode::Income => TransactionType::Income,
            QuickEntryMode::Transfer => return Vec::new(),
        };
        self.categories
            .iter()
            .filter(|c| c.parent_id.is_none() && c.kind.matches_tx_type(tx_type))
            .collect()
    }

    pub fn children_of(&self, parent_id: &str) -> Vec<&Category> {
        self.categories
            .iter()
            .filter(|c| c.parent_id.as_deref() == Some(parent_id))
            .collect()
    }

    pub fn ensure_default_category_selected(&mut self) {
        let roots: Vec<String> = self
            .root_categories_for_mode()
            .into_iter()
            .map(|c| c.id.clone())
            .collect();
        if let Some(ref cur) = self.selected_parent_cat
            && roots.contains(cur)
        {
            return;
        }
        self.selected_parent_cat = roots.into_iter().next();
        self.selected_child_cat = None;
    }

    pub fn set_entry_mode(&mut self, mode: QuickEntryMode) {
        self.entry_mode = mode;
        self.ensure_default_category_selected();
        self.refresh_autofill();
    }

    pub fn step_account(&mut self, delta: isize) {
        let len = self.active_accounts().len();
        if len == 0 {
            return;
        }
        let cur = self.active_account_idx as isize;
        self.active_account_idx = ((cur + delta).rem_euclid(len as isize)) as usize;
        if len > 1 && self.transfer_dest_idx == self.active_account_idx {
            self.transfer_dest_idx = (self.active_account_idx + 1) % len;
            // A different destination currency invalidates any typed destination amount.
            self.transfer_dest_amount.clear();
        }
        self.refresh_autofill();
    }

    pub fn cycle_transfer_dest(&mut self) {
        let len = self.active_accounts().len();
        if len < 2 {
            return;
        }
        let mut next = (self.transfer_dest_idx + 1) % len;
        if next == self.active_account_idx {
            next = (next + 1) % len;
        }
        self.transfer_dest_idx = next;
        self.transfer_dest_amount.clear();
    }

    pub fn calc_press(&mut self, key: &str) {
        match key {
            "⌫" => {
                self.calc_expr.pop();
            }
            "C" => {
                self.calc_expr.clear();
            }
            "+" | "−" | "×" | "÷" => {
                if self.calc_expr.is_empty() {
                    return;
                }
                if self
                    .calc_expr
                    .chars()
                    .last()
                    .is_some_and(|c| matches!(c, '+' | '−' | '×' | '÷' | '-' | '*' | '/'))
                {
                    self.calc_expr.pop();
                }
                self.calc_expr.push_str(key);
            }
            "." | "," => {
                let last_segment = self
                    .calc_expr
                    .rsplit(['+', '−', '×', '÷', '-', '*', '/'])
                    .next()
                    .unwrap_or("");
                if !last_segment.contains('.') && !last_segment.contains(',') {
                    if last_segment.is_empty() {
                        self.calc_expr.push('0');
                    }
                    self.calc_expr.push('.');
                }
            }
            digit => {
                if self.calc_expr.len() < 32 {
                    self.calc_expr.push_str(digit);
                }
            }
        }
        self.refresh_autofill();
    }

    pub fn evaluated_calc_minor(&self) -> Result<i64, String> {
        if self.calc_expr.trim().is_empty() {
            return Ok(0);
        }
        eval_calc_expression(&self.calc_expr).map_err(|e| e.message)
    }

    pub fn refresh_autofill(&mut self) {
        if self.entry_mode == QuickEntryMode::Transfer {
            self.autofill = None;
            return;
        }
        let Ok(amt) = self.evaluated_calc_minor() else {
            self.autofill = None;
            return;
        };
        if amt <= 0 {
            self.autofill = None;
            return;
        }
        let Some(acc) = self.current_account() else {
            self.autofill = None;
            return;
        };
        let tx_type = match self.entry_mode {
            QuickEntryMode::Expense => TransactionType::Expense,
            QuickEntryMode::Income => TransactionType::Income,
            QuickEntryMode::Transfer => return,
        };
        self.autofill = self
            .store
            .smart_autofill(&acc.account.id, tx_type, amt)
            .ok()
            .flatten();
    }

    pub fn apply_autofill(&mut self) {
        let Some(sugg) = self.autofill.clone() else {
            return;
        };
        if let Some(cid) = sugg.category_id
            && let Some(cat) = self.categories.iter().find(|c| c.id == cid)
        {
            if let Some(ref pid) = cat.parent_id {
                self.selected_parent_cat = Some(pid.clone());
                self.selected_child_cat = Some(cid);
            } else {
                self.selected_parent_cat = Some(cid);
                self.selected_child_cat = None;
            }
        }
        if let Some(note) = sugg.note {
            self.quick_note.replace_text(note);
            self.note_open = true;
        }
        if !sugg.tags.is_empty() {
            self.quick_tags.replace_text(sugg.tags.join(", "));
        }
    }

    pub fn submit_quick_add(&mut self) {
        if calc_has_operator(&self.calc_expr) {
            match eval_calc_expression(&self.calc_expr) {
                Ok(minor) if minor > 0 => {
                    self.calc_expr = format_minor_plain(minor);
                    self.refresh_autofill();
                }
                Ok(_) => self.set_toast("Amount must be > 0", true),
                Err(e) => self.set_toast(e.message, true),
            }
            return;
        }

        let amount_minor = match self.evaluated_calc_minor() {
            Ok(v) if v > 0 => v,
            Ok(_) => {
                self.set_toast("Enter an amount > 0", true);
                return;
            }
            Err(e) => {
                self.set_toast(e, true);
                return;
            }
        };

        let Some(src_acc) = self.current_account().map(|b| b.account.clone()) else {
            self.set_toast("Create an account first", true);
            return;
        };

        let note = {
            let trimmed = self.quick_note.text.trim().to_string();
            if trimmed.is_empty() {
                None
            } else {
                Some(trimmed)
            }
        };
        let tags: Vec<String> = self
            .quick_tags
            .text
            .split(',')
            .map(|t| t.trim().to_string())
            .filter(|t| !t.is_empty())
            .collect();
        let status = if self.quick_is_draft {
            TransactionStatus::Draft
        } else {
            TransactionStatus::Confirmed
        };
        let now = now_utc_rfc3339_ms();
        let occurred_at = self.effective_occurred_at();

        match self.entry_mode {
            QuickEntryMode::Expense | QuickEntryMode::Income => {
                let tx_type = if self.entry_mode == QuickEntryMode::Expense {
                    TransactionType::Expense
                } else {
                    TransactionType::Income
                };
                let category_id = self
                    .selected_child_cat
                    .clone()
                    .or_else(|| self.selected_parent_cat.clone());
                let tx = Transaction {
                    id: new_uuidv7(),
                    account_id: src_acc.id,
                    category_id,
                    tx_type,
                    amount_minor,
                    occurred_at,
                    note,
                    tags,
                    transfer_group_id: None,
                    status,
                    origin: "mobile".to_string(),
                    updated_at: now,
                    deleted_at: None,
                };
                match self.store.upsert_transaction(&tx) {
                    Ok(()) => {
                        let msg =
                            format!("Saved {}", format_minor(amount_minor, &src_acc.currency));
                        self.reset_quick_add_inputs();
                        self.reload_all();
                        self.set_toast(msg, false);
                    }
                    Err(e) => self.set_toast(e.to_string(), true),
                }
            }
            QuickEntryMode::Transfer => {
                let Some(dest_acc) = self.transfer_dest_account().map(|b| b.account.clone()) else {
                    self.set_toast("Need at least 2 active accounts for transfer", true);
                    return;
                };
                // Same-currency transfers always move the debit amount: the destination
                // field is hidden for them, so stale text from an earlier cross-currency
                // selection must never be saved invisibly.
                let dest_minor = if dest_acc.currency == src_acc.currency {
                    amount_minor
                } else {
                    match parse_minor(&self.transfer_dest_amount.text) {
                        Ok(v) if v > 0 => v,
                        _ => {
                            self.set_toast("Enter destination amount > 0", true);
                            return;
                        }
                    }
                };
                let group_id = new_uuidv7();
                let out_leg = Transaction {
                    id: new_uuidv7(),
                    account_id: src_acc.id,
                    category_id: None,
                    tx_type: TransactionType::TransferOut,
                    amount_minor,
                    occurred_at: occurred_at.clone(),
                    note: note.clone(),
                    tags: tags.clone(),
                    transfer_group_id: Some(group_id.clone()),
                    status,
                    origin: "mobile".to_string(),
                    updated_at: now.clone(),
                    deleted_at: None,
                };
                let in_leg = Transaction {
                    id: new_uuidv7(),
                    account_id: dest_acc.id,
                    category_id: None,
                    tx_type: TransactionType::TransferIn,
                    amount_minor: dest_minor,
                    occurred_at,
                    note,
                    tags,
                    transfer_group_id: Some(group_id),
                    status,
                    origin: "mobile".to_string(),
                    updated_at: now,
                    deleted_at: None,
                };
                match self.store.create_transfer(&out_leg, &in_leg) {
                    Ok(()) => {
                        let msg = format!(
                            "Transfer {} -> {}",
                            format_minor(amount_minor, &src_acc.currency),
                            format_minor(dest_minor, &dest_acc.currency)
                        );
                        self.reset_quick_add_inputs();
                        self.reload_all();
                        self.set_toast(msg, false);
                    }
                    Err(e) => self.set_toast(e.to_string(), true),
                }
            }
        }
    }

    fn reset_quick_add_inputs(&mut self) {
        self.calc_expr.clear();
        self.quick_note.clear();
        self.quick_tags.clear();
        self.transfer_dest_amount.clear();
        self.note_open = false;
        self.quick_is_draft = false;
        self.quick_occurred_at = now_utc_rfc3339_ms();
        self.quick_date_overridden = false;
        self.autofill = None;
    }

    /// Timestamp a new quick-add entry actually saves: the explicit override when the user
    /// picked a date, otherwise the current time (never a stale launch/reset timestamp).
    pub fn effective_occurred_at(&self) -> String {
        if self.quick_date_overridden {
            self.quick_occurred_at.clone()
        } else {
            now_utc_rfc3339_ms()
        }
    }

    pub fn shift_quick_date(&mut self, delta_ms: i64) {
        let base = self.effective_occurred_at();
        if let Ok(next) = shift_timestamp_ms(&base, delta_ms) {
            self.quick_occurred_at = next;
            self.quick_date_overridden = true;
        }
    }

    // ------------------------------------------------------------------------
    // History & Filtering
    // ------------------------------------------------------------------------

    pub fn reload_history(&mut self) {
        let (from_utc, to_utc) =
            period_bounds(self.history_period, self.history_year, self.history_month);
        let search = self.history_search.text.trim().to_string();
        let filter = TransactionFilter {
            from_utc,
            to_utc,
            account_id: self.filter_account_id.clone(),
            category_id: self.filter_category_id.clone(),
            tx_type: None,
            status: self.filter_status,
            origin: self.filter_origin.clone(),
            search_text: if search.is_empty() {
                None
            } else {
                Some(search)
            },
            include_deleted: false,
            limit: Some(250),
        };
        self.history_txs = self.store.list_transactions(&filter).unwrap_or_default();
    }

    pub fn open_history_for_account(&mut self, account_id: String) {
        self.filter_account_id = Some(account_id);
        self.screen = Screen::History;
        self.reload_history();
    }

    pub fn open_edit_modal(&mut self, tx_id: &str) {
        let Some(tx) = self.history_txs.iter().find(|t| t.id == tx_id) else {
            return;
        };
        self.edit_modal = Some(EditTxModal {
            tx_id: tx.id.clone(),
            account_id: tx.account_id.clone(),
            tx_type: tx.tx_type,
            origin: tx.origin.clone(),
            amount_edit: TextEdit::new(format_minor_plain(tx.amount_minor)),
            note_edit: TextEdit::new(tx.note.clone().unwrap_or_default()),
            status: tx.status,
            confirm_delete: false,
            error: None,
        });
    }

    pub fn save_edit_modal(&mut self) {
        let Some(modal) = self.edit_modal.as_mut() else {
            return;
        };
        let amount_minor = match parse_minor(&modal.amount_edit.text) {
            Ok(v) if v > 0 => v,
            _ => {
                modal.error = Some("Amount must be > 0".to_string());
                return;
            }
        };
        let tx_id = modal.tx_id.clone();
        let note_text = modal.note_edit.text.trim().to_string();
        let new_status = modal.status;
        if let Ok(Some(mut tx)) = self.store.get_transaction(&tx_id) {
            let status_changed = tx.status != new_status;
            let prev_updated = tx.updated_at.clone();
            tx.amount_minor = amount_minor;
            tx.note = if note_text.is_empty() {
                None
            } else {
                Some(note_text)
            };
            tx.status = new_status;
            let now = now_utc_rfc3339_ms();
            tx.updated_at = advance_updated_at(&prev_updated, &now).unwrap_or(now);
            // Transfer legs share their status: confirming or re-drafting one leg must
            // update its sibling atomically or the two account balances diverge.
            let result = if tx.transfer_group_id.is_some() {
                self.store.update_transfer_leg(&tx, status_changed)
            } else {
                self.store.upsert_transaction(&tx)
            };
            match result {
                Ok(()) => {
                    self.edit_modal = None;
                    self.reload_all();
                    self.set_toast("Transaction updated", false);
                }
                Err(e) => {
                    if let Some(m) = self.edit_modal.as_mut() {
                        m.error = Some(e.to_string());
                    }
                }
            }
        }
    }

    pub fn delete_edit_modal(&mut self) {
        let Some(modal) = self.edit_modal.as_mut() else {
            return;
        };
        if !modal.confirm_delete {
            modal.confirm_delete = true;
            return;
        }
        let tx_id = modal.tx_id.clone();
        let now = now_utc_rfc3339_ms();
        // Deleting one leg of a transfer deletes both, in one transaction, so no
        // half-deleted transfer is left counting against a single account.
        let result = match self.store.get_transaction(&tx_id) {
            Ok(Some(tx)) => match tx.transfer_group_id.clone() {
                Some(group_id) => self
                    .store
                    .soft_delete_transfer_group(&group_id, now)
                    .map(|_| ()),
                None => self.store.soft_delete_transaction(&tx_id, now).map(|_| ()),
            },
            Ok(None) => Err(runecash_store::StoreError::NotFound(format!(
                "Transaction '{tx_id}'"
            ))),
            Err(e) => Err(e),
        };
        match result {
            Ok(_) => {
                self.edit_modal = None;
                self.reload_all();
                self.set_toast("Transaction deleted", false);
            }
            Err(e) => {
                if let Some(m) = self.edit_modal.as_mut() {
                    m.error = Some(e.to_string());
                }
            }
        }
    }

    // ------------------------------------------------------------------------
    // Accounts
    // ------------------------------------------------------------------------

    pub fn create_account(&mut self) {
        let name = self.new_acc_name.text.trim().to_string();
        let currency = self.new_acc_currency.text.trim().to_ascii_uppercase();
        let opening_minor = match parse_minor(if self.new_acc_opening.text.trim().is_empty() {
            "0"
        } else {
            &self.new_acc_opening.text
        }) {
            Ok(v) => v,
            Err(e) => {
                self.new_acc_error = Some(e.message);
                return;
            }
        };
        let now = now_utc_rfc3339_ms();
        let acc = Account {
            id: new_uuidv7(),
            name: name.clone(),
            currency,
            opening_balance_minor: opening_minor,
            opening_balance_at: now.clone(),
            archived_at: None,
            updated_at: now,
            deleted_at: None,
        };
        match self.store.upsert_account(&acc) {
            Ok(()) => {
                self.new_acc_name.clear();
                self.new_acc_opening.replace_text("0");
                self.new_acc_error = None;
                self.new_acc_open = false;
                self.reload_all();
                self.set_toast(format!("Account '{name}' created"), false);
            }
            Err(e) => {
                self.new_acc_error = Some(e.to_string());
            }
        }
    }

    pub fn toggle_archive_account(&mut self, id: &str, currently_archived: bool) {
        let now = now_utc_rfc3339_ms();
        let archived_at = if currently_archived {
            None
        } else {
            Some(now.clone())
        };
        match self.store.set_account_archived(id, archived_at, now) {
            Ok(_) => {
                self.reload_all();
                self.set_toast(
                    if currently_archived {
                        "Account restored"
                    } else {
                        "Account archived"
                    },
                    false,
                );
            }
            Err(e) => self.set_toast(e.to_string(), true),
        }
    }

    // ------------------------------------------------------------------------
    // Reports
    // ------------------------------------------------------------------------

    pub fn reload_report(&mut self) {
        let (from_utc, to_utc) =
            period_bounds(self.report_period, self.report_year, self.report_month);
        self.period_report = self
            .store
            .period_report(from_utc.as_deref(), to_utc.as_deref(), None)
            .unwrap_or_default();
    }

    pub fn toggle_report_parent(&mut self, key: String) {
        if !self.expanded_report_parents.remove(&key) {
            self.expanded_report_parents.insert(key);
        }
    }

    // ------------------------------------------------------------------------
    // Settings: Theme, Language, 2-Level Categories, Snapshot, Sync
    // ------------------------------------------------------------------------

    pub fn set_theme_mode(&mut self, mode: ThemeMode) {
        self.theme_mode = mode;
        let _ = self.store.set_pref("theme", mode.as_str());
    }

    pub fn set_language(&mut self, lang: Language) {
        self.language = lang;
        let _ = self.store.set_pref("language", lang.as_str());
    }

    pub fn add_root_category(&mut self) {
        let name = self.new_root_cat_name.text.trim().to_string();
        if name.is_empty() {
            self.cat_editor_error = Some("Category name is required".to_string());
            return;
        }
        let color = match self.new_root_cat_kind {
            CategoryKind::Expense => Some("#e07a5f".to_string()),
            CategoryKind::Income => Some("#169c65".to_string()),
            CategoryKind::Both => Some("#6366f1".to_string()),
        };
        let cat = Category {
            id: new_uuidv7(),
            parent_id: None,
            name: name.clone(),
            kind: self.new_root_cat_kind,
            color,
            icon: None,
            updated_at: now_utc_rfc3339_ms(),
            deleted_at: None,
        };
        match self.store.upsert_category(&cat) {
            Ok(()) => {
                self.new_root_cat_name.clear();
                self.cat_editor_error = None;
                self.reload_all();
                self.set_toast(format!("Category '{name}' added"), false);
            }
            Err(e) => self.cat_editor_error = Some(e.to_string()),
        }
    }

    pub fn add_subcategory(&mut self, parent_id: &str) {
        let name = self.new_sub_cat_name.text.trim().to_string();
        if name.is_empty() {
            self.cat_editor_error = Some("Subcategory name is required".to_string());
            return;
        }
        let parent_kind = self
            .categories
            .iter()
            .find(|c| c.id == parent_id)
            .map(|c| c.kind)
            .unwrap_or(CategoryKind::Expense);
        let cat = Category {
            id: new_uuidv7(),
            parent_id: Some(parent_id.to_string()),
            name: name.clone(),
            kind: parent_kind,
            color: None,
            icon: None,
            updated_at: now_utc_rfc3339_ms(),
            deleted_at: None,
        };
        match self.store.upsert_category(&cat) {
            Ok(()) => {
                self.new_sub_cat_name.clear();
                self.adding_sub_parent_id = None;
                self.cat_editor_error = None;
                self.reload_all();
                self.set_toast(format!("Subcategory '{name}' added"), false);
            }
            Err(e) => self.cat_editor_error = Some(e.to_string()),
        }
    }

    pub fn delete_category(&mut self, id: &str) {
        match self.store.soft_delete_category(id, now_utc_rfc3339_ms()) {
            Ok(_) => {
                self.reload_all();
                self.set_toast("Category deleted", false);
            }
            Err(e) => self.set_toast(e.to_string(), true),
        }
    }

    fn snapshot_json(&self) -> Result<String, runecash_store::StoreError> {
        self.store
            .export_snapshot_v1(true)
            .and_then(|s| s.to_canonical_json_pretty().map_err(Into::into))
    }

    fn import_snapshot_json(&mut self, raw: &str) {
        let snap = match SnapshotV1::from_json_str(raw) {
            Ok(s) => s,
            Err(e) => {
                self.set_toast(e.to_string(), true);
                return;
            }
        };
        match self.store.import_snapshot_v1(&snap) {
            Ok(stats) => {
                self.reload_all();
                self.set_toast(
                    format!("Imported: {} applied, {} noop", stats.applied, stats.noop),
                    false,
                );
            }
            Err(e) => self.set_toast(e.to_string(), true),
        }
    }

    pub fn export_snapshot(&mut self) {
        let path = self.snapshot_path_edit.text.trim().to_string();
        if path.is_empty() {
            self.set_toast("Snapshot path is empty", true);
            return;
        }
        match self.snapshot_json() {
            Ok(json) => match std::fs::write(&path, json) {
                Ok(()) => self.set_toast(format!("Exported snapshot to {path}"), false),
                Err(e) => self.set_toast(format!("Write failed: {e}"), true),
            },
            Err(e) => self.set_toast(e.to_string(), true),
        }
    }

    pub fn import_snapshot(&mut self) {
        let path = self.snapshot_path_edit.text.trim().to_string();
        let raw = match std::fs::read_to_string(&path) {
            Ok(r) => r,
            Err(e) => {
                self.set_toast(format!("Read failed: {e}"), true);
                return;
            }
        };
        self.import_snapshot_json(&raw);
    }

    /// Android export through the Storage Access Framework: the user picks a destination
    /// document and Rune streams the snapshot into it via `ContentResolver`.
    #[cfg(target_os = "android")]
    pub fn export_snapshot_to_handle(&mut self, handle: rune::FileHandle) {
        let name = handle.name().to_string();
        match self.snapshot_json() {
            Ok(json) => match handle.write_bytes(json.as_bytes()) {
                Ok(()) => self.set_toast(format!("Exported snapshot to {name}"), false),
                Err(e) => self.set_toast(format!("Write failed: {e}"), true),
            },
            Err(e) => self.set_toast(e.to_string(), true),
        }
    }

    /// Android import through the Storage Access Framework (ACTION_OPEN_DOCUMENT).
    #[cfg(target_os = "android")]
    pub fn import_snapshot_from_handle(&mut self, handle: rune::FileHandle) {
        match handle.read_bytes() {
            Ok(bytes) => match String::from_utf8(bytes) {
                Ok(raw) => self.import_snapshot_json(&raw),
                Err(e) => self.set_toast(format!("Read failed: {e}"), true),
            },
            Err(e) => self.set_toast(format!("Read failed: {e}"), true),
        }
    }

    pub fn save_sync_settings(&mut self) -> bool {
        if self.sync_in_flight {
            self.set_toast(
                "Wait for current sync to finish before changing settings",
                true,
            );
            return false;
        }
        let url = self.sync_url_edit.text.trim().to_string();
        let token = self.sync_token_edit.expose_secret(|s| s.trim().to_string());
        let device = self.sync_device_edit.text.trim().to_string();
        if !url.is_empty()
            && let Err(err) = validate_server_url(&url)
        {
            self.set_toast(err.to_string(), true);
            return false;
        }
        match self.store.update_sync_config(
            if url.is_empty() { None } else { Some(&url) },
            if token.is_empty() { None } else { Some(&token) },
            if device.is_empty() {
                None
            } else {
                Some(&device)
            },
        ) {
            Ok(st) => {
                self.sync_state = st;
                self.outbox_count = self.store.outbox_count().unwrap_or(self.outbox_count);
                self.outbox_rejected = self
                    .store
                    .outbox_rejected_count()
                    .unwrap_or(self.outbox_rejected);
                self.set_toast("Sync settings saved", false);
                true
            }
            Err(e) => {
                self.set_toast(e.to_string(), true);
                false
            }
        }
    }

    /// Triggers manual Push + Pull on a background thread so UI never blocks on network I/O.
    pub fn trigger_sync_now(&mut self) {
        if self.sync_in_flight {
            return;
        }
        if !self.save_sync_settings() {
            return;
        }
        if self.sync_state.server_url.is_none() || self.sync_state.auth_token.is_none() {
            self.set_toast("Configure server URL & token first", true);
            return;
        }

        let db_path = self.db_path.clone();
        if let Some(handle) = self.app_handle.clone() {
            self.sync_in_flight = true;
            std::thread::spawn(move || {
                let outcome = (|| -> Result<String, String> {
                    let bg_store = Store::open(&db_path).map_err(|e| e.to_string())?;
                    let cfg = SyncClientConfig::from_store(&bg_store).map_err(|e| e.to_string())?;
                    let client = SyncClient::new(cfg).map_err(|e| e.to_string())?;
                    let rep = client
                        .sync_now(&bg_store, false)
                        .map_err(|e| e.to_string())?;
                    Ok(format!(
                        "Synced (push {}, pull {}, seq {})",
                        rep.push.applied, rep.pull.applied, rep.pull.next_seq
                    ))
                })();
                handle.update(move |s: &mut AppState, _| {
                    s.sync_in_flight = false;
                    s.reload_all();
                    match outcome {
                        Ok(msg) => s.set_toast(msg, false),
                        Err(err) => s.set_toast(err, true),
                    }
                });
            });
        } else {
            // Headless / synchronous test fallback
            match SyncClientConfig::from_store(&self.store)
                .and_then(SyncClient::new)
                .and_then(|c| c.sync_now(&self.store, false))
            {
                Ok(rep) => {
                    self.reload_all();
                    self.set_toast(
                        format!(
                            "Synced (push {}, pull {}, seq {})",
                            rep.push.applied, rep.pull.applied, rep.pull.next_seq
                        ),
                        false,
                    );
                }
                Err(e) => {
                    self.reload_all();
                    self.set_toast(e.to_string(), true);
                }
            }
        }
    }

    pub fn set_toast(&mut self, msg: impl Into<String>, is_error: bool) {
        self.toast = Some((msg.into(), is_error));
    }

    pub fn category_name(&self, id: Option<&str>, fallback: &str) -> String {
        let Some(cid) = id else {
            return fallback.to_string();
        };
        let Some(cat) = self.categories.iter().find(|c| c.id == cid) else {
            return fallback.to_string();
        };
        if let Some(ref pid) = cat.parent_id
            && let Some(parent) = self.categories.iter().find(|c| c.id == *pid)
        {
            return format!("{} · {}", parent.name, cat.name);
        }
        cat.name.clone()
    }

    pub fn account_by_id(&self, id: &str) -> Option<&Account> {
        self.balances
            .iter()
            .find(|b| b.account.id == id)
            .map(|b| &b.account)
    }
}

pub fn step_month(year: &mut i32, month: &mut u32, delta: i32) {
    let total = (*year) * 12 + (*month as i32 - 1) + delta;
    *year = total.div_euclid(12);
    *month = (total.rem_euclid(12) + 1) as u32;
}

fn period_bounds(kind: PeriodKind, year: i32, month: u32) -> (Option<String>, Option<String>) {
    match kind {
        PeriodKind::All => (None, None),
        PeriodKind::Week => {
            let now = now_utc_ms();
            let week_ago = now - 7 * 86_400_000;
            (Some(format_utc_ms(week_ago)), None)
        }
        PeriodKind::Month => {
            let (s, e) = month_bounds_utc(year, month);
            (Some(s), Some(e))
        }
    }
}

pub fn format_short_date(ts: &str, today_label: &str) -> String {
    let now = now_utc_rfc3339_ms();
    if ts.len() >= 10 && now.len() >= 10 && ts[..10] == now[..10] {
        return today_label.to_string();
    }
    if let Ok((y, m, d, _, _)) = split_utc_parts(ts) {
        return format!("{y:04}-{m:02}-{d:02}");
    }
    ts.get(..10).unwrap_or(ts).to_string()
}

pub fn format_day_time(ts: &str) -> String {
    if let Ok((_, _, _, h, m)) = split_utc_parts(ts) {
        return format!("{h:02}:{m:02}");
    }
    String::new()
}

pub fn parse_day_key(ts: &str) -> String {
    if let Ok(ms) = parse_utc_ms(ts) {
        return format_utc_ms(ms)[..10].to_string();
    }
    ts.get(..10).unwrap_or(ts).to_string()
}

fn resolve_db_path() -> PathBuf {
    if let Ok(p) = std::env::var("RUNECASH_DB_PATH")
        && !p.trim().is_empty()
    {
        return PathBuf::from(p);
    }
    #[cfg(target_os = "android")]
    if let Some(dir) = rune::android::files_dir() {
        return dir.join("runecash.db");
    }
    if let Ok(home) = std::env::var("HOME") {
        return PathBuf::from(home)
            .join(".local")
            .join("share")
            .join("runecash")
            .join("runecash.db");
    }
    PathBuf::from("runecash.db")
}
