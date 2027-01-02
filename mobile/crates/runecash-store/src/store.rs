use std::fmt;
use std::path::Path;

use runecash_domain::{
    Account, Category, CategoryKind, DomainError, SyncEntityPayload, SyncEntityType,
    SyncPullChange, Transaction, TransactionStatus, TransactionType, advance_updated_at,
    new_uuidv7, validate_device_id, validate_timestamp, validate_transfer_pair,
};
use rusqlite::{Connection, OptionalExtension, Transaction as SqlTx, TransactionBehavior, params};
use serde::{Deserialize, Serialize};

use crate::migrations::apply_migrations;

const PREF_SYNC_CONFIG_VERSION: &str = "sync_config_version";

#[derive(Debug)]
pub enum StoreError {
    Domain(DomainError),
    Sqlite(rusqlite::Error),
    Json(serde_json::Error),
    NotFound(String),
    SyncConfigChanged,
}

impl StoreError {
    pub fn domain_code(&self) -> Option<&'static str> {
        match self {
            Self::Domain(d) => Some(d.code),
            _ => None,
        }
    }
}

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Domain(d) => write!(f, "{d}"),
            Self::Sqlite(e) => write!(f, "SQLite error: {e}"),
            Self::Json(e) => write!(f, "JSON error: {e}"),
            Self::NotFound(m) => write!(f, "Not found: {m}"),
            Self::SyncConfigChanged => write!(
                f,
                "Sync server configuration changed while sync was in flight"
            ),
        }
    }
}

impl std::error::Error for StoreError {}

impl From<DomainError> for StoreError {
    fn from(value: DomainError) -> Self {
        Self::Domain(value)
    }
}

impl From<serde_json::Error> for StoreError {
    fn from(value: serde_json::Error) -> Self {
        Self::Json(value)
    }
}

impl From<rusqlite::Error> for StoreError {
    fn from(err: rusqlite::Error) -> Self {
        if let rusqlite::Error::SqliteFailure(_, Some(ref msg)) = err {
            for code in [
                "category_self_parent",
                "category_depth_exceeded",
                "category_has_active_children",
                "category_kind_mismatch",
                "origin_immutable",
            ] {
                if msg.contains(code) {
                    return Self::Domain(DomainError::new(code, msg.clone()));
                }
            }
            if msg.contains("FOREIGN KEY constraint failed") {
                return Self::Domain(DomainError::new("foreign_key_missing", msg.clone()));
            }
        }
        Self::Sqlite(err)
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncState {
    pub last_synced_seq: i64,
    pub device_id: String,
    pub server_url: Option<String>,
    pub auth_token: Option<String>,
    pub clock_skew_warning: bool,
    pub last_clock_skew_ms: u64,
    pub last_sync_at: Option<String>,
    pub last_sync_error: Option<String>,
    #[serde(default)]
    pub repair_pull_from_seq: Option<i64>,
}

/// Result of committing a push batch inside an `IMMEDIATE` SQLite transaction.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct PushBatchCommit {
    pub removed: usize,
    /// Lowest `server_seq` among superseded items whose outbox row was actually deleted
    /// (i.e., `local_rev` matched with no newer in-flight local edit).
    pub min_superseded_seq: Option<i64>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct OutboxEntry {
    pub entity_type: SyncEntityType,
    pub entity_id: String,
    pub queued_updated_at: String,
    pub local_rev: i64,
    pub last_error_code: Option<String>,
    pub last_error_message: Option<String>,
    pub payload: SyncEntityPayload,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct PullApplyStats {
    pub applied: usize,
    pub kept_local_dirty: usize,
    pub next_seq: i64,
}

/// Captures the sync server identity and monotonic configuration version at the start of a
/// sync cycle. Passing it to push-ack, pull-apply, and outcome-recording writes ensures a
/// delayed response from an old server cannot overwrite a reset cursor or pollute the new
/// server's state after switching `server_url`.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SyncCycleToken {
    pub config_version: i64,
    pub server_url: Option<String>,
}

pub struct Store {
    pub(crate) conn: Connection,
}

impl Store {
    pub fn open<P: AsRef<Path>>(path: P) -> Result<Self, StoreError> {
        if let Some(parent) = path.as_ref().parent()
            && !parent.as_os_str().is_empty()
        {
            std::fs::create_dir_all(parent).map_err(|e| {
                StoreError::Domain(DomainError::new(
                    "invalid_field",
                    format!("Failed to create DB directory: {e}"),
                ))
            })?;
        }
        let mut conn = Connection::open(path)?;
        let default_device = format!("mobile-{}", &new_uuidv7()[..13]);
        apply_migrations(&mut conn, &default_device)?;
        Ok(Self { conn })
    }

    pub fn open_in_memory() -> Result<Self, StoreError> {
        let mut conn = Connection::open_in_memory()?;
        let default_device = format!("mobile-{}", &new_uuidv7()[..13]);
        apply_migrations(&mut conn, &default_device)?;
        Ok(Self { conn })
    }

    pub fn schema_version(&self) -> Result<i32, StoreError> {
        Ok(self
            .conn
            .query_row("PRAGMA user_version", [], |r| r.get(0))?)
    }

    pub fn journal_mode(&self) -> Result<String, StoreError> {
        Ok(self
            .conn
            .query_row("PRAGMA journal_mode", [], |r| r.get(0))?)
    }

    // ------------------------------------------------------------------------
    // Accounts
    // ------------------------------------------------------------------------

    pub fn upsert_account(&self, acc: &Account) -> Result<(), StoreError> {
        acc.validate()?;
        let tx = self.conn.unchecked_transaction()?;
        upsert_account_tx(&tx, acc)?;
        enqueue_outbox_tx(&tx, SyncEntityType::Account, &acc.id, &acc.updated_at)?;
        tx.commit()?;
        Ok(())
    }

    pub fn get_account(&self, id: &str) -> Result<Option<Account>, StoreError> {
        self.conn
            .query_row(
                "SELECT id, name, currency, opening_balance_minor, opening_balance_at, archived_at, updated_at, deleted_at
                 FROM accounts WHERE id = ?1",
                [id],
                row_to_account,
            )
            .optional()
            .map_err(StoreError::from)
    }

    pub fn list_accounts(&self, include_deleted: bool) -> Result<Vec<Account>, StoreError> {
        let sql = if include_deleted {
            "SELECT id, name, currency, opening_balance_minor, opening_balance_at, archived_at, updated_at, deleted_at
             FROM accounts ORDER BY id ASC"
        } else {
            "SELECT id, name, currency, opening_balance_minor, opening_balance_at, archived_at, updated_at, deleted_at
             FROM accounts WHERE deleted_at IS NULL ORDER BY id ASC"
        };
        let mut stmt = self.conn.prepare(sql)?;
        let rows = stmt.query_map([], row_to_account)?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row?);
        }
        Ok(out)
    }

    pub fn set_account_archived(
        &self,
        id: &str,
        archived_at: Option<String>,
        updated_at: String,
    ) -> Result<Account, StoreError> {
        validate_timestamp(&updated_at)?;
        if let Some(ref ts) = archived_at {
            validate_timestamp(ts)?;
        }
        let mut acc = self
            .get_account(id)?
            .ok_or_else(|| StoreError::NotFound(format!("Account '{id}'")))?;
        acc.archived_at = archived_at;
        acc.updated_at = advance_updated_at(&acc.updated_at, &updated_at)?;
        self.upsert_account(&acc)?;
        Ok(acc)
    }

    pub fn soft_delete_account(&self, id: &str, deleted_at: String) -> Result<Account, StoreError> {
        validate_timestamp(&deleted_at)?;
        let mut acc = self
            .get_account(id)?
            .ok_or_else(|| StoreError::NotFound(format!("Account '{id}'")))?;
        let next_updated = advance_updated_at(&acc.updated_at, &deleted_at)?;
        acc.deleted_at = Some(deleted_at);
        acc.updated_at = next_updated;
        self.upsert_account(&acc)?;
        Ok(acc)
    }

    // ------------------------------------------------------------------------
    // Categories (Strict 2-Level)
    // ------------------------------------------------------------------------

    pub fn upsert_category(&self, cat: &Category) -> Result<(), StoreError> {
        cat.validate()?;
        let tx = self.conn.unchecked_transaction()?;
        validate_category_in_tx(&tx, cat)?;
        upsert_category_tx(&tx, cat)?;
        enqueue_outbox_tx(&tx, SyncEntityType::Category, &cat.id, &cat.updated_at)?;
        tx.commit()?;
        Ok(())
    }

    pub fn get_category(&self, id: &str) -> Result<Option<Category>, StoreError> {
        self.conn
            .query_row(
                "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
                 FROM categories WHERE id = ?1",
                [id],
                row_to_category,
            )
            .optional()
            .map_err(StoreError::from)
    }

    pub fn list_categories(&self, include_deleted: bool) -> Result<Vec<Category>, StoreError> {
        let sql = if include_deleted {
            "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
             FROM categories ORDER BY (parent_id IS NOT NULL) ASC, COALESCE(parent_id, '') ASC, id ASC"
        } else {
            "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
             FROM categories WHERE deleted_at IS NULL
             ORDER BY (parent_id IS NOT NULL) ASC, COALESCE(parent_id, '') ASC, id ASC"
        };
        let mut stmt = self.conn.prepare(sql)?;
        let rows = stmt.query_map([], row_to_category)?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row?);
        }
        Ok(out)
    }

    pub fn soft_delete_category(
        &self,
        id: &str,
        deleted_at: String,
    ) -> Result<Category, StoreError> {
        validate_timestamp(&deleted_at)?;
        let tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        let mut cat: Category = tx
            .query_row(
                "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
                 FROM categories WHERE id = ?1",
                [id],
                row_to_category,
            )
            .optional()?
            .ok_or_else(|| StoreError::NotFound(format!("Category '{id}'")))?;
        if cat.parent_id.is_none() {
            let active_children: i64 = tx.query_row(
                "SELECT COUNT(*) FROM categories WHERE parent_id = ?1 AND deleted_at IS NULL",
                [id],
                |r| r.get(0),
            )?;
            if active_children > 0 {
                return Err(StoreError::Domain(DomainError::new(
                    "category_has_active_children",
                    "Cannot delete root category with active subcategories; delete subcategories first",
                )));
            }
        }
        let next_updated = advance_updated_at(&cat.updated_at, &deleted_at)?;
        cat.deleted_at = Some(deleted_at);
        cat.updated_at = next_updated;
        validate_category_in_tx(&tx, &cat)?;
        upsert_category_tx(&tx, &cat)?;
        enqueue_outbox_tx(&tx, SyncEntityType::Category, &cat.id, &cat.updated_at)?;
        tx.commit()?;
        Ok(cat)
    }

    // ------------------------------------------------------------------------
    // Transactions & Atomic Paired Transfers
    // ------------------------------------------------------------------------

    pub fn upsert_transaction(&self, tx_entity: &Transaction) -> Result<(), StoreError> {
        tx_entity.validate()?;
        let sql_tx = self.conn.unchecked_transaction()?;
        validate_tx_origin_and_fks(&sql_tx, tx_entity)?;
        upsert_transaction_tx(&sql_tx, tx_entity)?;
        enqueue_outbox_tx(
            &sql_tx,
            SyncEntityType::Transaction,
            &tx_entity.id,
            &tx_entity.updated_at,
        )?;
        sql_tx.commit()?;
        Ok(())
    }

    pub fn create_transfer(
        &self,
        out_leg: &Transaction,
        in_leg: &Transaction,
    ) -> Result<(), StoreError> {
        validate_transfer_pair(out_leg, in_leg)?;
        let Some(group_id) = out_leg.transfer_group_id.as_deref() else {
            return Err(StoreError::Domain(DomainError::new(
                "invalid_transfer",
                "Transfer pair requires non-null transfer_group_id",
            )));
        };
        let sql_tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        let existing_group_rows: i64 = sql_tx.query_row(
            "SELECT COUNT(*) FROM transactions WHERE transfer_group_id = ?1",
            [group_id],
            |r| r.get(0),
        )?;
        if existing_group_rows > 0 {
            return Err(StoreError::Domain(DomainError::new(
                "invalid_transfer",
                format!("Transfer group '{group_id}' already exists"),
            )));
        }
        let existing_leg_rows: i64 = sql_tx.query_row(
            "SELECT COUNT(*) FROM transactions WHERE id = ?1 OR id = ?2",
            params![&out_leg.id, &in_leg.id],
            |r| r.get(0),
        )?;
        if existing_leg_rows > 0 {
            return Err(StoreError::Domain(DomainError::new(
                "invalid_transfer",
                "Transfer leg transaction id already exists",
            )));
        }
        validate_tx_origin_and_fks(&sql_tx, out_leg)?;
        validate_tx_origin_and_fks(&sql_tx, in_leg)?;
        upsert_transaction_tx(&sql_tx, out_leg)?;
        upsert_transaction_tx(&sql_tx, in_leg)?;
        enqueue_outbox_tx(
            &sql_tx,
            SyncEntityType::Transaction,
            &out_leg.id,
            &out_leg.updated_at,
        )?;
        enqueue_outbox_tx(
            &sql_tx,
            SyncEntityType::Transaction,
            &in_leg.id,
            &in_leg.updated_at,
        )?;
        sql_tx.commit()?;
        Ok(())
    }

    pub fn get_transaction(&self, id: &str) -> Result<Option<Transaction>, StoreError> {
        self.conn
            .query_row(
                "SELECT id, account_id, category_id, type, amount_minor, occurred_at, note, tags,
                        transfer_group_id, status, origin, updated_at, deleted_at
                 FROM transactions WHERE id = ?1",
                [id],
                row_to_transaction,
            )
            .optional()
            .map_err(StoreError::from)
    }

    pub fn soft_delete_transaction(
        &self,
        id: &str,
        deleted_at: String,
    ) -> Result<Transaction, StoreError> {
        validate_timestamp(&deleted_at)?;
        let mut item = self
            .get_transaction(id)?
            .ok_or_else(|| StoreError::NotFound(format!("Transaction '{id}'")))?;
        let next_updated = advance_updated_at(&item.updated_at, &deleted_at)?;
        item.deleted_at = Some(deleted_at);
        item.updated_at = next_updated;
        self.upsert_transaction(&item)?;
        Ok(item)
    }

    /// Soft-deletes BOTH legs of a transfer pair in one transaction so account balances
    /// never keep a half-deleted transfer. Returns the number of legs updated.
    pub fn soft_delete_transfer_group(
        &self,
        group_id: &str,
        deleted_at: String,
    ) -> Result<usize, StoreError> {
        validate_timestamp(&deleted_at)?;
        let sql_tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        let mut legs = load_transfer_pair_tx(&sql_tx, group_id)?;
        if legs.is_empty() {
            return Err(StoreError::NotFound(format!("Transfer group '{group_id}'")));
        }
        let mut pair_version = deleted_at.clone();
        for leg in &legs {
            pair_version = advance_updated_at(&leg.updated_at, &pair_version)?;
        }
        for leg in &mut legs {
            leg.deleted_at = Some(deleted_at.clone());
            leg.updated_at = pair_version.clone();
            upsert_transaction_tx(&sql_tx, leg)?;
            enqueue_outbox_tx(
                &sql_tx,
                SyncEntityType::Transaction,
                &leg.id,
                &leg.updated_at,
            )?;
        }
        let updated = legs.len();
        sql_tx.commit()?;
        Ok(updated)
    }

    /// Upserts one transfer leg inside one `IMMEDIATE` transaction.
    /// - Treats the transfer pair as one LWW conflict unit: every leg edit assigns the same
    ///   strictly increasing `updated_at` pair version to both legs and queues both for sync.
    /// - When `propagate_status` is set, propagates `status` to the sibling leg.
    /// - When both legs' accounts share the same currency and were previously equal, an explicit
    ///   amount edit propagates `amount_minor` to the sibling leg. Pre-existing amount differences
    ///   (for example transfer fees) stay independent and are never erased by note/status edits.
    ///   Cross-currency transfer legs stay independently editable.
    pub fn update_transfer_leg(
        &self,
        leg: &Transaction,
        propagate_status: bool,
    ) -> Result<(), StoreError> {
        leg.validate()?;
        let sql_tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        validate_tx_origin_and_fks(&sql_tx, leg)?;

        let mut updated_leg = leg.clone();
        let prev_leg_state: Option<(String, i64)> = sql_tx
            .query_row(
                "SELECT updated_at, amount_minor FROM transactions WHERE id = ?1",
                [&updated_leg.id],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )
            .optional()?;
        let prev_amount = prev_leg_state.as_ref().map(|(_, amount)| *amount);

        let siblings = if let Some(group_id) = &updated_leg.transfer_group_id {
            load_transfer_pair_tx(&sql_tx, group_id)?
        } else {
            Vec::new()
        };

        // Sync resolves LWW independently per transaction row. A transfer edit therefore
        // must version BOTH rows with one timestamp strictly newer than either previous row;
        // otherwise a later note edit can win on one row while an older amount edit wins on
        // its sibling, splitting the pair on the server.
        let mut pair_version = updated_leg.updated_at.clone();
        if let Some((prev_ts, _)) = &prev_leg_state {
            pair_version = advance_updated_at(prev_ts, &pair_version)?;
        }
        for sibling in &siblings {
            if sibling.id != updated_leg.id {
                pair_version = advance_updated_at(&sibling.updated_at, &pair_version)?;
            }
        }
        updated_leg.updated_at = pair_version.clone();

        upsert_transaction_tx(&sql_tx, &updated_leg)?;
        enqueue_outbox_tx(
            &sql_tx,
            SyncEntityType::Transaction,
            &updated_leg.id,
            &updated_leg.updated_at,
        )?;

        if updated_leg.transfer_group_id.is_some() {
            let leg_currency: String = sql_tx.query_row(
                "SELECT currency FROM accounts WHERE id = ?1",
                [&updated_leg.account_id],
                |r| r.get(0),
            )?;
            for mut sibling in siblings {
                if sibling.id == updated_leg.id {
                    continue;
                }
                let sibling_currency: String = sql_tx.query_row(
                    "SELECT currency FROM accounts WHERE id = ?1",
                    [&sibling.account_id],
                    |r| r.get(0),
                )?;
                let same_currency = sibling_currency == leg_currency;
                let propagate_amount = same_currency
                    && prev_amount == Some(sibling.amount_minor)
                    && updated_leg.amount_minor != sibling.amount_minor;
                if propagate_amount {
                    sibling.amount_minor = updated_leg.amount_minor;
                }
                if propagate_status {
                    sibling.status = updated_leg.status;
                }
                sibling.updated_at = pair_version.clone();
                upsert_transaction_tx(&sql_tx, &sibling)?;
                enqueue_outbox_tx(
                    &sql_tx,
                    SyncEntityType::Transaction,
                    &sibling.id,
                    &sibling.updated_at,
                )?;
            }
        }
        sql_tx.commit()?;
        Ok(())
    }

    // ------------------------------------------------------------------------
    // Sync Outbox & Sync State
    // ------------------------------------------------------------------------

    pub fn outbox_count(&self) -> Result<usize, StoreError> {
        let count: i64 = self
            .conn
            .query_row("SELECT COUNT(*) FROM sync_outbox", [], |r| r.get(0))?;
        Ok(count.max(0) as usize)
    }

    /// Current `local_rev` of an outbox row, or `None` when the entity is not queued.
    pub fn outbox_local_rev(
        &self,
        entity_type: SyncEntityType,
        entity_id: &str,
    ) -> Result<Option<i64>, StoreError> {
        self.conn
            .query_row(
                "SELECT local_rev FROM sync_outbox WHERE entity_type = ?1 AND entity_id = ?2",
                params![entity_type.as_str(), entity_id],
                |r| r.get(0),
            )
            .optional()
            .map_err(StoreError::from)
    }

    pub fn outbox_rejected_count(&self) -> Result<usize, StoreError> {
        let count: i64 = self.conn.query_row(
            "SELECT COUNT(*) FROM sync_outbox WHERE last_error_code IS NOT NULL",
            [],
            |r| r.get(0),
        )?;
        Ok(count.max(0) as usize)
    }

    /// Reads up to `limit` pending outbox entries (non-rejected first, in topological order).
    /// Dependency barriers enforced in SQL BEFORE `LIMIT`:
    /// - Categories are ordered by ancestor depth (roots -> L2 -> deeper tombstone chains) so a
    ///   pending parent and its pending child can co-batch together within `limit` (required when
    ///   a child is soft-deleted and its root is narrowed/reparented offline), while still holding
    ///   children back whenever a pending ancestor was rejected or did not fit in `limit`.
    /// - Transactions wait until their `account_id` and non-null `category_id` are no longer
    ///   pending in `sync_outbox`.
    pub fn pending_outbox_batch(&self, limit: usize) -> Result<Vec<OutboxEntry>, StoreError> {
        let mut stmt = self.conn.prepare(
            "WITH RECURSIVE cat_anc(cat_id, cur_id, depth, blocked) AS (
               SELECT c.id, c.parent_id, 0, 0
               FROM categories c
               JOIN sync_outbox o ON o.entity_type = 'category' AND o.entity_id = c.id
               WHERE o.last_error_code IS NULL
               UNION ALL
               SELECT a.cat_id,
                      p.parent_id,
                      a.depth + 1,
                      CASE
                        WHEN po.entity_id IS NOT NULL AND po.last_error_code IS NOT NULL THEN 1
                        ELSE a.blocked
                      END
               FROM cat_anc a
               JOIN categories p ON p.id = a.cur_id
               LEFT JOIN sync_outbox po ON po.entity_type = 'category' AND po.entity_id = p.id
               WHERE a.cur_id IS NOT NULL AND a.depth < 1024
             ),
             cat_meta AS (
               SELECT cat_id, MAX(depth) AS depth, MAX(blocked) AS blocked
               FROM cat_anc
               GROUP BY cat_id
             )
             SELECT o.entity_type, o.entity_id, o.queued_updated_at, o.local_rev, o.last_error_code, o.last_error_message
             FROM sync_outbox o
             LEFT JOIN cat_meta cm ON o.entity_type = 'category' AND cm.cat_id = o.entity_id
             LEFT JOIN transactions t ON o.entity_type = 'transaction' AND t.id = o.entity_id
             WHERE o.last_error_code IS NULL
               AND (o.entity_type != 'category' OR COALESCE(cm.blocked, 0) = 0)
               AND (
                 o.entity_type != 'transaction'
                 OR (
                   NOT EXISTS (
                     SELECT 1 FROM sync_outbox a
                     WHERE a.entity_type = 'account' AND a.entity_id = t.account_id
                   )
                   AND (
                     t.category_id IS NULL
                     OR NOT EXISTS (
                       SELECT 1 FROM sync_outbox cat
                       WHERE cat.entity_type = 'category' AND cat.entity_id = t.category_id
                     )
                   )
                 )
               )
             ORDER BY
               CASE o.entity_type
                 WHEN 'account' THEN 0
                 WHEN 'category' THEN 1
                 ELSE 2
               END ASC,
               CASE WHEN o.entity_type = 'category' THEN COALESCE(cm.depth, 0) ELSE 0 END ASC,
               o.queued_updated_at ASC
             LIMIT ?1",
        )?;
        let rows = stmt.query_map([limit as i64], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
                r.get::<_, i64>(3)?,
                r.get::<_, Option<String>>(4)?,
                r.get::<_, Option<String>>(5)?,
            ))
        })?;

        let mut entries = Vec::new();
        for row in rows {
            let (etype_s, eid, queued_at, local_rev, err_code, err_msg) = row?;
            let entity_type = SyncEntityType::parse(&etype_s)?;
            let payload = match entity_type {
                SyncEntityType::Account => {
                    let Some(a) = self.get_account(&eid)? else {
                        continue;
                    };
                    SyncEntityPayload::Account(a)
                }
                SyncEntityType::Category => {
                    let Some(c) = self.get_category(&eid)? else {
                        continue;
                    };
                    SyncEntityPayload::Category(c)
                }
                SyncEntityType::Transaction => {
                    let Some(t) = self.get_transaction(&eid)? else {
                        continue;
                    };
                    SyncEntityPayload::Transaction(t)
                }
            };
            entries.push(OutboxEntry {
                entity_type,
                entity_id: eid,
                queued_updated_at: queued_at,
                local_rev,
                last_error_code: err_code,
                last_error_message: err_msg,
                payload,
            });
        }

        // Preserve strict depth ordering from SQL while filtering out any child category
        // whose pending parent did not fit inside `limit`.
        let selected_cat_ids: std::collections::HashSet<String> = entries
            .iter()
            .filter_map(|e| match &e.payload {
                SyncEntityPayload::Category(c) => Some(c.id.clone()),
                _ => None,
            })
            .collect();
        let mut filtered = Vec::with_capacity(entries.len());
        for entry in entries {
            if let SyncEntityPayload::Category(ref cat) = entry.payload
                && let Some(ref pid) = cat.parent_id
                && !selected_cat_ids.contains(pid)
                && self
                    .outbox_local_rev(SyncEntityType::Category, pid)?
                    .is_some()
            {
                continue;
            }
            filtered.push(entry);
        }
        Ok(filtered)
    }

    /// Captures the active sync target and monotonic config version at the start of a sync cycle.
    pub fn begin_sync_cycle(&self) -> Result<SyncCycleToken, StoreError> {
        let tx = self.conn.unchecked_transaction()?;
        let config_version = read_sync_config_version_tx(&tx)?;
        let server_url: Option<String> =
            tx.query_row("SELECT server_url FROM sync_state WHERE id = 1", [], |r| {
                r.get(0)
            })?;
        Ok(SyncCycleToken {
            config_version,
            server_url,
        })
    }

    /// Returns the monotonic configuration version bumped on every `server_url` switch.
    pub fn sync_config_version(&self) -> Result<i64, StoreError> {
        let tx = self.conn.unchecked_transaction()?;
        read_sync_config_version_tx(&tx)
    }

    /// Removes acknowledged items ONLY when `local_rev` still matches (protecting concurrent edits),
    /// and marks rejected items with their error code without silently dropping them.
    pub fn finish_push_batch(
        &self,
        acked: &[(SyncEntityType, String, i64)],
        rejected: &[(SyncEntityType, String, i64, String, Option<String>)],
    ) -> Result<usize, StoreError> {
        Ok(self
            .finish_push_batch_inner(None, acked, &[], rejected)?
            .removed)
    }

    /// Like `finish_push_batch`, but verifies inside the same `IMMEDIATE` SQLite write
    /// transaction that the sync server configuration has not changed since `token` was issued,
    /// and atomically persists `repair_pull_from_seq` when any superseded item whose `local_rev`
    /// still matched has a winning `server_seq <= last_synced_seq`.
    pub fn finish_push_batch_for_cycle(
        &self,
        token: &SyncCycleToken,
        acked: &[(SyncEntityType, String, i64)],
        superseded: &[(SyncEntityType, String, i64, Option<i64>)],
        rejected: &[(SyncEntityType, String, i64, String, Option<String>)],
    ) -> Result<PushBatchCommit, StoreError> {
        self.finish_push_batch_inner(Some(token), acked, superseded, rejected)
    }

    fn finish_push_batch_inner(
        &self,
        token: Option<&SyncCycleToken>,
        acked: &[(SyncEntityType, String, i64)],
        superseded: &[(SyncEntityType, String, i64, Option<i64>)],
        rejected: &[(SyncEntityType, String, i64, String, Option<String>)],
    ) -> Result<PushBatchCommit, StoreError> {
        let tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        if let Some(tok) = token {
            verify_sync_cycle_tx(&tx, tok)?;
        }
        let mut commit = PushBatchCommit::default();
        for (etype, eid, local_rev) in acked {
            commit.removed += tx.execute(
                "DELETE FROM sync_outbox WHERE entity_type = ?1 AND entity_id = ?2 AND local_rev = ?3",
                params![etype.as_str(), eid, local_rev],
            )?;
        }
        for (etype, eid, local_rev, server_seq) in superseded {
            let deleted = tx.execute(
                "DELETE FROM sync_outbox WHERE entity_type = ?1 AND entity_id = ?2 AND local_rev = ?3",
                params![etype.as_str(), eid, local_rev],
            )?;
            commit.removed += deleted;
            // Only record a repair pull when THIS local_rev was actually removed (no newer
            // in-flight local edit bumped local_rev while the push was in flight).
            if deleted > 0
                && let Some(seq) = *server_seq
            {
                commit.min_superseded_seq = Some(
                    commit
                        .min_superseded_seq
                        .map_or(seq, |current| current.min(seq)),
                );
            }
        }
        if let Some(min_seq) = commit.min_superseded_seq {
            let stored_cursor: i64 = tx.query_row(
                "SELECT last_synced_seq FROM sync_state WHERE id = 1",
                [],
                |r| r.get(0),
            )?;
            if min_seq <= stored_cursor {
                let repair_from = min_seq.saturating_sub(1);
                tx.execute(
                    "UPDATE sync_state
                     SET repair_pull_from_seq = CASE
                         WHEN repair_pull_from_seq IS NULL THEN ?1
                         ELSE MIN(repair_pull_from_seq, ?1)
                     END
                     WHERE id = 1",
                    [repair_from],
                )?;
            }
        }
        for (etype, eid, local_rev, code, msg) in rejected {
            tx.execute(
                "UPDATE sync_outbox
                 SET last_error_code = ?4, last_error_message = ?5
                 WHERE entity_type = ?1 AND entity_id = ?2 AND local_rev = ?3",
                params![etype.as_str(), eid, local_rev, code, msg],
            )?;
        }
        tx.commit()?;
        Ok(commit)
    }

    /// Queues every local entity (accounts, categories, transactions, including tombstones) into
    /// `sync_outbox` for offline-to-VPS bootstrap per `contracts/sync-protocol.md` § 7.
    pub fn queue_all_for_bootstrap(&self) -> Result<usize, StoreError> {
        let tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        let count = queue_all_for_bootstrap_tx(&tx)?;
        tx.commit()?;
        Ok(count)
    }

    /// Applies pulled server changes in strict topological order inside one SQLite transaction,
    /// respecting client Pull LWW rules (`contracts/sync-protocol.md` § 4) and advancing `last_synced_seq`.
    pub fn apply_pulled_changes(
        &self,
        changes: &[SyncPullChange],
        next_seq: i64,
    ) -> Result<PullApplyStats, StoreError> {
        self.apply_pulled_changes_inner(None, changes, next_seq, None)
    }

    /// Like `apply_pulled_changes`, but verifies inside the same `IMMEDIATE` SQLite write
    /// transaction that the sync server configuration still matches `token` before applying
    /// changes, advancing `last_synced_seq`, and clearing any satisfied `repair_pull_from_seq`.
    pub fn apply_pulled_changes_for_cycle(
        &self,
        token: &SyncCycleToken,
        changes: &[SyncPullChange],
        next_seq: i64,
        pulled_from_seq: i64,
    ) -> Result<PullApplyStats, StoreError> {
        self.apply_pulled_changes_inner(Some(token), changes, next_seq, Some(pulled_from_seq))
    }

    fn apply_pulled_changes_inner(
        &self,
        token: Option<&SyncCycleToken>,
        changes: &[SyncPullChange],
        next_seq: i64,
        pulled_from_seq: Option<i64>,
    ) -> Result<PullApplyStats, StoreError> {
        let mut ordered: Vec<&SyncPullChange> = changes.iter().collect();
        ordered.sort_by_key(|c| (c.payload.topological_tier(), c.server_seq));

        let tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        if let Some(tok) = token {
            verify_sync_cycle_tx(&tx, tok)?;
        }
        let mut stats = PullApplyStats {
            next_seq,
            ..Default::default()
        };
        let mut pending_categories: Vec<&Category> = Vec::new();

        for change in ordered {
            let etype = change.payload.entity_type();
            let eid = change.payload.entity_id();
            let dirty: bool = tx
                .query_row(
                    "SELECT 1 FROM sync_outbox WHERE entity_type = ?1 AND entity_id = ?2",
                    params![etype.as_str(), eid],
                    |_| Ok(true),
                )
                .optional()?
                .unwrap_or(false);

            match &change.payload {
                SyncEntityPayload::Account(remote) => {
                    remote.validate()?;
                    let local: Option<Account> = tx
                        .query_row(
                            "SELECT id, name, currency, opening_balance_minor, opening_balance_at, archived_at, updated_at, deleted_at
                             FROM accounts WHERE id = ?1",
                            [&remote.id],
                            row_to_account,
                        )
                        .optional()?;
                    if let Some(ref l) = local
                        && remote.updated_at < l.updated_at
                        && dirty
                    {
                        stats.kept_local_dirty += 1;
                        continue;
                    }
                    upsert_account_tx(&tx, remote)?;
                    if dirty {
                        tx.execute(
                            "DELETE FROM sync_outbox WHERE entity_type = 'account' AND entity_id = ?1 AND queued_updated_at <= ?2",
                            params![&remote.id, &remote.updated_at],
                        )?;
                    }
                    stats.applied += 1;
                }
                SyncEntityPayload::Category(remote) => {
                    remote.validate()?;
                    let local: Option<Category> = tx
                        .query_row(
                            "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
                             FROM categories WHERE id = ?1",
                            [&remote.id],
                            row_to_category,
                        )
                        .optional()?;
                    if let Some(ref l) = local
                        && remote.updated_at < l.updated_at
                        && dirty
                    {
                        stats.kept_local_dirty += 1;
                        continue;
                    }
                    pending_categories.push(remote);
                    if dirty {
                        tx.execute(
                            "DELETE FROM sync_outbox WHERE entity_type = 'category' AND entity_id = ?1 AND queued_updated_at <= ?2",
                            params![&remote.id, &remote.updated_at],
                        )?;
                    }
                    stats.applied += 1;
                }
                SyncEntityPayload::Transaction(remote) => {
                    if !pending_categories.is_empty() {
                        upsert_categories_coordinated_tx(&tx, &pending_categories)?;
                        pending_categories.clear();
                    }
                    remote.validate()?;
                    let local: Option<Transaction> = tx
                        .query_row(
                            "SELECT id, account_id, category_id, type, amount_minor, occurred_at, note, tags,
                                    transfer_group_id, status, origin, updated_at, deleted_at
                             FROM transactions WHERE id = ?1",
                            [&remote.id],
                            row_to_transaction,
                        )
                        .optional()?;
                    if let Some(ref l) = local
                        && remote.updated_at < l.updated_at
                        && dirty
                    {
                        stats.kept_local_dirty += 1;
                        continue;
                    }
                    upsert_transaction_tx(&tx, remote)?;
                    if dirty {
                        tx.execute(
                            "DELETE FROM sync_outbox WHERE entity_type = 'transaction' AND entity_id = ?1 AND queued_updated_at <= ?2",
                            params![&remote.id, &remote.updated_at],
                        )?;
                    }
                    stats.applied += 1;
                }
            }
        }
        if !pending_categories.is_empty() {
            upsert_categories_coordinated_tx(&tx, &pending_categories)?;
        }

        if let Some(pulled_from) = pulled_from_seq {
            tx.execute(
                "UPDATE sync_state
                 SET last_synced_seq = MAX(last_synced_seq, ?1),
                     repair_pull_from_seq = CASE
                         WHEN repair_pull_from_seq IS NOT NULL AND repair_pull_from_seq >= ?2 THEN NULL
                         ELSE repair_pull_from_seq
                     END
                 WHERE id = 1",
                params![next_seq, pulled_from],
            )?;
        } else {
            tx.execute(
                "UPDATE sync_state SET last_synced_seq = MAX(last_synced_seq, ?1) WHERE id = 1",
                [next_seq],
            )?;
        }
        tx.commit()?;
        Ok(stats)
    }

    pub fn get_sync_state(&self) -> Result<SyncState, StoreError> {
        self.conn
            .query_row(
                "SELECT last_synced_seq, device_id, server_url, auth_token, clock_skew_warning,
                        last_clock_skew_ms, last_sync_at, last_sync_error, repair_pull_from_seq
                 FROM sync_state WHERE id = 1",
                [],
                |r| {
                    Ok(SyncState {
                        last_synced_seq: r.get(0)?,
                        device_id: r.get(1)?,
                        server_url: r.get(2)?,
                        auth_token: r.get(3)?,
                        clock_skew_warning: r.get::<_, i64>(4)? != 0,
                        last_clock_skew_ms: r.get::<_, i64>(5)?.max(0) as u64,
                        last_sync_at: r.get(6)?,
                        last_sync_error: r.get(7)?,
                        repair_pull_from_seq: r.get(8)?,
                    })
                },
            )
            .map_err(StoreError::from)
    }

    pub fn update_sync_config(
        &self,
        server_url: Option<&str>,
        auth_token: Option<&str>,
        device_id: Option<&str>,
    ) -> Result<SyncState, StoreError> {
        if let Some(did) = device_id {
            validate_device_id(did)?;
        }
        let clean_url = server_url
            .map(|u| u.trim().trim_end_matches('/').to_string())
            .filter(|u| !u.is_empty());
        let clean_token = auth_token
            .map(|t| t.trim().to_string())
            .filter(|t| !t.is_empty());
        let sql_tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        if let Some(did) = device_id {
            sql_tx.execute("UPDATE sync_state SET device_id = ?1 WHERE id = 1", [did])?;
        }
        let current_url: Option<String> =
            sql_tx.query_row("SELECT server_url FROM sync_state WHERE id = 1", [], |r| {
                r.get(0)
            })?;
        // `last_synced_seq` is a sequence in the server's database, so it is only
        // meaningful for the server it was earned on. Switching the URL atomically resets
        // the cursor, bumps `sync_config_version` (invalidating any in-flight sync against
        // the previous server), and re-queues every local entity for bootstrap.
        let url_changed = current_url.as_deref() != clean_url.as_deref();
        sql_tx.execute(
            "UPDATE sync_state SET server_url = ?1, auth_token = ?2 WHERE id = 1",
            params![clean_url, clean_token],
        )?;
        if url_changed {
            sql_tx.execute(
                "UPDATE sync_state
                 SET last_synced_seq = 0,
                     clock_skew_warning = 0,
                     last_clock_skew_ms = 0,
                     last_sync_at = NULL,
                     last_sync_error = NULL,
                     repair_pull_from_seq = NULL
                 WHERE id = 1",
                [],
            )?;
            bump_sync_config_version_tx(&sql_tx)?;
            queue_all_for_bootstrap_tx(&sql_tx)?;
        }
        sql_tx.commit()?;
        self.get_sync_state()
    }

    pub fn record_sync_outcome(
        &self,
        last_sync_at: Option<&str>,
        clock_skew_ms: Option<u64>,
        clock_skew_warning: Option<bool>,
        last_sync_error: Option<&str>,
    ) -> Result<(), StoreError> {
        self.record_sync_outcome_inner(
            None,
            last_sync_at,
            clock_skew_ms,
            clock_skew_warning,
            last_sync_error,
        )
    }

    /// Like `record_sync_outcome`, but fails with `SyncConfigChanged` if the server URL
    /// changed since `token` was captured so a stale cycle cannot stamp the new server's state.
    pub fn record_sync_outcome_for_cycle(
        &self,
        token: &SyncCycleToken,
        last_sync_at: Option<&str>,
        clock_skew_ms: Option<u64>,
        clock_skew_warning: Option<bool>,
        last_sync_error: Option<&str>,
    ) -> Result<(), StoreError> {
        self.record_sync_outcome_inner(
            Some(token),
            last_sync_at,
            clock_skew_ms,
            clock_skew_warning,
            last_sync_error,
        )
    }

    fn record_sync_outcome_inner(
        &self,
        token: Option<&SyncCycleToken>,
        last_sync_at: Option<&str>,
        clock_skew_ms: Option<u64>,
        clock_skew_warning: Option<bool>,
        last_sync_error: Option<&str>,
    ) -> Result<(), StoreError> {
        if let Some(ts) = last_sync_at {
            validate_timestamp(ts)?;
        }
        let tx = SqlTx::new_unchecked(&self.conn, TransactionBehavior::Immediate)?;
        if let Some(tok) = token {
            verify_sync_cycle_tx(&tx, tok)?;
        }
        if let Some(ts) = last_sync_at {
            tx.execute("UPDATE sync_state SET last_sync_at = ?1 WHERE id = 1", [ts])?;
        }
        if let (Some(ms), Some(warn)) = (clock_skew_ms, clock_skew_warning) {
            tx.execute(
                "UPDATE sync_state SET last_clock_skew_ms = ?1, clock_skew_warning = ?2 WHERE id = 1",
                params![ms as i64, if warn { 1i64 } else { 0i64 }],
            )?;
        }
        tx.execute(
            "UPDATE sync_state SET last_sync_error = ?1 WHERE id = 1",
            [last_sync_error],
        )?;
        tx.commit()?;
        Ok(())
    }

    // ------------------------------------------------------------------------
    // App Preferences
    // ------------------------------------------------------------------------

    pub fn get_pref(&self, key: &str) -> Result<Option<String>, StoreError> {
        self.conn
            .query_row("SELECT value FROM app_prefs WHERE key = ?1", [key], |r| {
                r.get(0)
            })
            .optional()
            .map_err(StoreError::from)
    }

    pub fn set_pref(&self, key: &str, value: &str) -> Result<(), StoreError> {
        self.conn.execute(
            "INSERT INTO app_prefs (key, value) VALUES (?1, ?2)
             ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            params![key, value],
        )?;
        Ok(())
    }
}

// ============================================================================
// Internal SQL Transaction Helpers
// ============================================================================

fn read_sync_config_version_tx(tx: &SqlTx<'_>) -> Result<i64, StoreError> {
    let raw: Option<String> = tx
        .query_row(
            "SELECT value FROM app_prefs WHERE key = ?1",
            [PREF_SYNC_CONFIG_VERSION],
            |r| r.get(0),
        )
        .optional()?;
    Ok(raw.and_then(|v| v.parse::<i64>().ok()).unwrap_or(0))
}

fn bump_sync_config_version_tx(tx: &SqlTx<'_>) -> Result<i64, StoreError> {
    let next = read_sync_config_version_tx(tx)?.saturating_add(1);
    tx.execute(
        "INSERT INTO app_prefs (key, value) VALUES (?1, ?2)
         ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        params![PREF_SYNC_CONFIG_VERSION, next.to_string()],
    )?;
    Ok(next)
}

fn verify_sync_cycle_tx(tx: &SqlTx<'_>, token: &SyncCycleToken) -> Result<(), StoreError> {
    let current_version = read_sync_config_version_tx(tx)?;
    let current_url: Option<String> =
        tx.query_row("SELECT server_url FROM sync_state WHERE id = 1", [], |r| {
            r.get(0)
        })?;
    if current_version != token.config_version || current_url != token.server_url {
        return Err(StoreError::SyncConfigChanged);
    }
    Ok(())
}

fn queue_all_for_bootstrap_tx(tx: &SqlTx<'_>) -> Result<usize, StoreError> {
    let mut count = 0usize;
    {
        let mut stmt = tx.prepare("SELECT id, updated_at FROM accounts")?;
        let rows: Vec<(String, String)> = stmt
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<Result<_, _>>()?;
        for (id, upd) in rows {
            enqueue_outbox_tx(tx, SyncEntityType::Account, &id, &upd)?;
            count += 1;
        }
    }
    {
        let mut stmt = tx.prepare(
            "SELECT id, updated_at FROM categories
             ORDER BY (parent_id IS NOT NULL) ASC, id ASC",
        )?;
        let rows: Vec<(String, String)> = stmt
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<Result<_, _>>()?;
        for (id, upd) in rows {
            enqueue_outbox_tx(tx, SyncEntityType::Category, &id, &upd)?;
            count += 1;
        }
    }
    {
        let mut stmt = tx.prepare("SELECT id, updated_at FROM transactions")?;
        let rows: Vec<(String, String)> = stmt
            .query_map([], |r| Ok((r.get(0)?, r.get(1)?)))?
            .collect::<Result<_, _>>()?;
        for (id, upd) in rows {
            enqueue_outbox_tx(tx, SyncEntityType::Transaction, &id, &upd)?;
            count += 1;
        }
    }
    Ok(count)
}

pub(crate) fn upsert_account_tx(tx: &SqlTx<'_>, acc: &Account) -> Result<(), StoreError> {
    tx.execute(
        "INSERT INTO accounts (id, name, currency, opening_balance_minor, opening_balance_at, archived_at, updated_at, deleted_at)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)
         ON CONFLICT(id) DO UPDATE SET
           name = excluded.name,
           currency = excluded.currency,
           opening_balance_minor = excluded.opening_balance_minor,
           opening_balance_at = excluded.opening_balance_at,
           archived_at = excluded.archived_at,
           updated_at = excluded.updated_at,
           deleted_at = excluded.deleted_at",
        params![
            acc.id,
            acc.name,
            acc.currency,
            acc.opening_balance_minor,
            acc.opening_balance_at,
            acc.archived_at,
            acc.updated_at,
            acc.deleted_at,
        ],
    )?;
    Ok(())
}

fn load_category_tx(tx: &SqlTx<'_>, id: &str) -> Result<Option<Category>, StoreError> {
    tx.query_row(
        "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
         FROM categories WHERE id = ?1",
        [id],
        row_to_category,
    )
    .optional()
    .map_err(StoreError::from)
}

pub(crate) fn validate_category_in_tx(tx: &SqlTx<'_>, cat: &Category) -> Result<(), StoreError> {
    if let Some(ref pid) = cat.parent_id {
        let parent = load_category_tx(tx, pid)?.ok_or_else(|| {
            StoreError::Domain(DomainError::new(
                "foreign_key_missing",
                format!("Parent category '{pid}' does not exist"),
            ))
        })?;

        // Reject cycles of any length (even across soft-deleted tombstones).
        let mut visited = std::collections::HashSet::new();
        visited.insert(cat.id.clone());
        visited.insert(parent.id.clone());
        let mut cur_parent_id = parent.parent_id.clone();
        while let Some(next_pid) = cur_parent_id {
            if !visited.insert(next_pid.clone()) {
                return Err(StoreError::Domain(DomainError::new(
                    "category_self_parent",
                    "Category hierarchy cannot contain a cycle",
                )));
            }
            cur_parent_id = load_category_tx(tx, &next_pid)?.and_then(|c| c.parent_id);
        }

        let active_children: i64 = tx.query_row(
            "SELECT COUNT(*) FROM categories WHERE parent_id = ?1 AND deleted_at IS NULL",
            [&cat.id],
            |r| r.get(0),
        )?;
        if active_children > 0 {
            return Err(StoreError::Domain(DomainError::new(
                "category_has_active_children",
                "Cannot move root category with active children to Level 2",
            )));
        }

        cat.validate_against_parent(&parent)?;
    } else if cat.kind != CategoryKind::Both {
        // Changing a root category's kind must not contradict any active child's kind.
        let incompatible_children: i64 = tx.query_row(
            "SELECT COUNT(*) FROM categories
             WHERE parent_id = ?1 AND deleted_at IS NULL AND kind <> ?2",
            params![&cat.id, cat.kind.as_str()],
            |r| r.get(0),
        )?;
        if incompatible_children > 0 {
            return Err(StoreError::Domain(DomainError::new(
                "category_kind_mismatch",
                "Cannot change root category kind while active subcategories have an incompatible kind",
            )));
        }
    }
    Ok(())
}

pub(crate) fn upsert_category_tx(tx: &SqlTx<'_>, cat: &Category) -> Result<(), StoreError> {
    tx.execute(
        "INSERT INTO categories (id, parent_id, name, kind, color, icon, updated_at, deleted_at)
         VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8)
         ON CONFLICT(id) DO UPDATE SET
           parent_id = excluded.parent_id,
           name = excluded.name,
           kind = excluded.kind,
           color = excluded.color,
           icon = excluded.icon,
           updated_at = excluded.updated_at,
           deleted_at = excluded.deleted_at",
        params![
            cat.id,
            cat.parent_id,
            cat.name,
            cat.kind.as_str(),
            cat.color,
            cat.icon,
            cat.updated_at,
            cat.deleted_at,
        ],
    )?;
    Ok(())
}

/// Validates the final state of a batch of category upserts. Rows omitted from `cats`
/// keep their current database version, while rows present in `cats` use their final version.
/// This lets coordinated parent/child kind changes be checked as one atomic state transition
/// instead of rejecting valid batches for their intermediate order.
pub(crate) fn validate_category_batch_in_tx(
    tx: &SqlTx<'_>,
    cats: &[&Category],
) -> Result<(), StoreError> {
    let overlay: std::collections::HashMap<&str, &Category> =
        cats.iter().map(|cat| (cat.id.as_str(), *cat)).collect();

    for cat in cats.iter().copied() {
        if let Some(ref pid) = cat.parent_id {
            let parent_from_db;
            let parent = if let Some(parent) = overlay.get(pid.as_str()) {
                *parent
            } else {
                parent_from_db = load_category_tx(tx, pid)?.ok_or_else(|| {
                    StoreError::Domain(DomainError::new(
                        "foreign_key_missing",
                        format!("Parent category '{pid}' does not exist"),
                    ))
                })?;
                &parent_from_db
            };

            // Reject cycles of any length (even across soft-deleted tombstones).
            let mut visited = std::collections::HashSet::new();
            visited.insert(cat.id.clone());
            visited.insert(parent.id.clone());
            let mut cur_parent_id = parent.parent_id.clone();
            while let Some(next_pid) = cur_parent_id {
                if !visited.insert(next_pid.clone()) {
                    return Err(StoreError::Domain(DomainError::new(
                        "category_self_parent",
                        "Category hierarchy cannot contain a cycle",
                    )));
                }
                cur_parent_id = if let Some(anc) = overlay.get(next_pid.as_str()) {
                    anc.parent_id.clone()
                } else {
                    load_category_tx(tx, &next_pid)?.and_then(|c| c.parent_id)
                };
            }

            cat.validate_against_parent(parent)?;

            let db_children: Vec<Category> = {
                let mut stmt = tx.prepare(
                    "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
                     FROM categories WHERE parent_id = ?1",
                )?;
                stmt.query_map([&cat.id], row_to_category)?
                    .collect::<Result<Vec<_>, _>>()?
            };
            let mut has_active_children = false;
            for child in &db_children {
                if let Some(final_child) = overlay.get(child.id.as_str()) {
                    if final_child.deleted_at.is_none()
                        && final_child.parent_id.as_deref() == Some(cat.id.as_str())
                    {
                        has_active_children = true;
                        break;
                    }
                } else if child.deleted_at.is_none() {
                    has_active_children = true;
                    break;
                }
            }
            if !has_active_children {
                has_active_children = cats.iter().any(|other| {
                    other.id != cat.id
                        && other.deleted_at.is_none()
                        && other.parent_id.as_deref() == Some(cat.id.as_str())
                });
            }
            if has_active_children {
                return Err(StoreError::Domain(DomainError::new(
                    "category_has_active_children",
                    "Cannot move root category with active children to Level 2",
                )));
            }
        }
    }

    for cat in cats
        .iter()
        .copied()
        .filter(|cat| cat.parent_id.is_none() && cat.kind != CategoryKind::Both)
    {
        let db_children: Vec<Category> = {
            let mut stmt = tx.prepare(
                "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
                 FROM categories WHERE parent_id = ?1",
            )?;
            stmt.query_map([&cat.id], row_to_category)?
                .collect::<Result<Vec<_>, _>>()?
        };
        let mut final_child_kinds = Vec::new();
        for child in &db_children {
            if let Some(final_child) = overlay.get(child.id.as_str()) {
                if final_child.deleted_at.is_none()
                    && final_child.parent_id.as_deref() == Some(cat.id.as_str())
                {
                    final_child_kinds.push(final_child.kind);
                }
            } else if child.deleted_at.is_none() {
                final_child_kinds.push(child.kind);
            }
        }
        for other in cats.iter().copied() {
            if other.id != cat.id
                && other.deleted_at.is_none()
                && other.parent_id.as_deref() == Some(cat.id.as_str())
                && !db_children.iter().any(|child| child.id == other.id)
            {
                final_child_kinds.push(other.kind);
            }
        }
        if final_child_kinds
            .iter()
            .any(|kind| !cat.kind.allows_child(*kind))
        {
            return Err(StoreError::Domain(DomainError::new(
                "category_kind_mismatch",
                "Cannot change root category kind while active subcategories have an incompatible kind",
            )));
        }
    }
    Ok(())
}

/// Applies category upserts as one atomic batch. Restrictive roots are temporarily broadened
/// inside the SQLite transaction so coordinated child kind updates can execute before the
/// root reaches its final restrictive kind. The temporary state never commits: either every
/// final upsert succeeds or the whole transaction rolls back.
pub(crate) fn upsert_categories_coordinated_tx(
    tx: &SqlTx<'_>,
    cats: &[&Category],
) -> Result<(), StoreError> {
    if cats.is_empty() {
        return Ok(());
    }
    validate_category_batch_in_tx(tx, cats)?;

    // Pre-apply tombstones on already-existing active rows so subsequent root narrowing
    // or reparenting in the same batch never aborts with `category_has_active_children`
    // or `category_kind_mismatch` against a child being soft-deleted in this batch.
    for cat in cats.iter().copied() {
        if let Some(ref deleted_at) = cat.deleted_at {
            tx.execute(
                "UPDATE categories SET deleted_at = ?2 WHERE id = ?1 AND deleted_at IS NULL",
                params![&cat.id, deleted_at],
            )?;
        }
    }

    let mut roots = Vec::new();
    let mut children = Vec::new();
    for cat in cats.iter().copied() {
        if cat.parent_id.is_none() {
            roots.push(cat);
        } else {
            children.push(cat);
        }
    }

    for cat in &roots {
        match load_category_tx(tx, &cat.id)? {
            None => upsert_category_tx(tx, cat)?,
            Some(existing) if existing.parent_id.is_some() => {
                // A promoted child must become a root before restrictive-parent checks or
                // new children are applied. Updating it to its final root state is safe here:
                // max-depth rules mean it cannot already have active children.
                upsert_category_tx(tx, cat)?;
            }
            Some(existing) if existing.kind != CategoryKind::Both && existing.kind != cat.kind => {
                tx.execute(
                    "UPDATE categories SET kind = 'both' WHERE id = ?1",
                    [&cat.id],
                )?;
            }
            Some(_) => {}
        }
    }
    // Topologically order children so any parent (including a reparented root that now
    // sits above a soft-deleted tombstone child) is inserted before its descendants.
    // Within the same depth, move already-existing children before demoting existing roots.
    let child_by_id: std::collections::HashMap<&str, &Category> =
        children.iter().map(|cat| (cat.id.as_str(), *cat)).collect();
    let mut depth_cache: std::collections::HashMap<&str, usize> =
        std::collections::HashMap::with_capacity(children.len());
    let mut existing_root_flags: std::collections::HashMap<&str, bool> =
        std::collections::HashMap::with_capacity(children.len());
    for cat in &children {
        let mut depth = 0usize;
        let mut cur = cat.parent_id.as_deref();
        while let Some(pid) = cur {
            if let Some(&cached) = depth_cache.get(pid) {
                depth += cached + 1;
                break;
            }
            if let Some(parent_child) = child_by_id.get(pid) {
                depth += 1;
                cur = parent_child.parent_id.as_deref();
            } else {
                break;
            }
        }
        depth_cache.insert(cat.id.as_str(), depth);
        let is_existing_root =
            load_category_tx(tx, &cat.id)?.is_some_and(|existing| existing.parent_id.is_none());
        existing_root_flags.insert(cat.id.as_str(), is_existing_root);
    }
    children.sort_by_key(|cat| {
        (
            depth_cache.get(cat.id.as_str()).copied().unwrap_or(0),
            existing_root_flags
                .get(cat.id.as_str())
                .copied()
                .unwrap_or(false),
        )
    });
    for cat in &children {
        upsert_category_tx(tx, cat)?;
    }
    for cat in &roots {
        upsert_category_tx(tx, cat)?;
    }
    Ok(())
}

pub(crate) fn validate_tx_origin_and_fks(
    tx: &SqlTx<'_>,
    entity: &Transaction,
) -> Result<(), StoreError> {
    let existing_origin: Option<String> = tx
        .query_row(
            "SELECT origin FROM transactions WHERE id = ?1",
            [&entity.id],
            |r| r.get(0),
        )
        .optional()?;
    if let Some(orig) = existing_origin
        && orig != entity.origin
    {
        return Err(StoreError::Domain(DomainError::new(
            "origin_immutable",
            format!(
                "Cannot change Transaction.origin from '{orig}' to '{}'",
                entity.origin
            ),
        )));
    }
    let acc_exists: bool = tx
        .query_row(
            "SELECT 1 FROM accounts WHERE id = ?1",
            [&entity.account_id],
            |_| Ok(true),
        )
        .optional()?
        .unwrap_or(false);
    if !acc_exists {
        return Err(StoreError::Domain(DomainError::new(
            "foreign_key_missing",
            format!("Account '{}' does not exist", entity.account_id),
        )));
    }
    if let Some(ref cid) = entity.category_id {
        let cat_exists: bool = tx
            .query_row("SELECT 1 FROM categories WHERE id = ?1", [cid], |_| {
                Ok(true)
            })
            .optional()?
            .unwrap_or(false);
        if !cat_exists {
            return Err(StoreError::Domain(DomainError::new(
                "foreign_key_missing",
                format!("Category '{cid}' does not exist"),
            )));
        }
    }
    Ok(())
}

pub(crate) fn upsert_transaction_tx(
    tx: &SqlTx<'_>,
    entity: &Transaction,
) -> Result<(), StoreError> {
    let tags_json = serde_json::to_string(&entity.normalized_tags())?;
    tx.execute(
        "INSERT INTO transactions (
           id, account_id, category_id, type, amount_minor, occurred_at, note, tags,
           transfer_group_id, status, origin, updated_at, deleted_at
         ) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?8, ?9, ?10, ?11, ?12, ?13)
         ON CONFLICT(id) DO UPDATE SET
           account_id = excluded.account_id,
           category_id = excluded.category_id,
           type = excluded.type,
           amount_minor = excluded.amount_minor,
           occurred_at = excluded.occurred_at,
           note = excluded.note,
           tags = excluded.tags,
           transfer_group_id = excluded.transfer_group_id,
           status = excluded.status,
           origin = excluded.origin,
           updated_at = excluded.updated_at,
           deleted_at = excluded.deleted_at",
        params![
            entity.id,
            entity.account_id,
            entity.category_id,
            entity.tx_type.as_str(),
            entity.amount_minor,
            entity.occurred_at,
            entity.note,
            tags_json,
            entity.transfer_group_id,
            entity.status.as_str(),
            entity.origin,
            entity.updated_at,
            entity.deleted_at,
        ],
    )?;
    Ok(())
}

pub(crate) fn enqueue_outbox_tx(
    tx: &SqlTx<'_>,
    entity_type: SyncEntityType,
    entity_id: &str,
    updated_at: &str,
) -> Result<(), StoreError> {
    tx.execute(
        "INSERT INTO sync_outbox (entity_type, entity_id, queued_updated_at, local_rev, last_error_code, last_error_message)
         VALUES (?1, ?2, ?3, 1, NULL, NULL)
         ON CONFLICT(entity_type, entity_id) DO UPDATE SET
           queued_updated_at = excluded.queued_updated_at,
           local_rev = sync_outbox.local_rev + 1,
           last_error_code = NULL,
           last_error_message = NULL",
        params![entity_type.as_str(), entity_id, updated_at],
    )?;
    Ok(())
}

pub(crate) fn row_to_account(r: &rusqlite::Row<'_>) -> rusqlite::Result<Account> {
    Ok(Account {
        id: r.get(0)?,
        name: r.get(1)?,
        currency: r.get(2)?,
        opening_balance_minor: r.get(3)?,
        opening_balance_at: r.get(4)?,
        archived_at: r.get(5)?,
        updated_at: r.get(6)?,
        deleted_at: r.get(7)?,
    })
}

pub(crate) fn row_to_category(r: &rusqlite::Row<'_>) -> rusqlite::Result<Category> {
    let kind_s: String = r.get(3)?;
    let kind = CategoryKind::parse(&kind_s).unwrap_or(CategoryKind::Expense);
    Ok(Category {
        id: r.get(0)?,
        parent_id: r.get(1)?,
        name: r.get(2)?,
        kind,
        color: r.get(4)?,
        icon: r.get(5)?,
        updated_at: r.get(6)?,
        deleted_at: r.get(7)?,
    })
}

fn load_transfer_pair_tx(tx: &SqlTx<'_>, group_id: &str) -> Result<Vec<Transaction>, StoreError> {
    let mut stmt = tx.prepare(
        "SELECT id, account_id, category_id, type, amount_minor, occurred_at, note, tags,
                transfer_group_id, status, origin, updated_at, deleted_at
         FROM transactions WHERE transfer_group_id = ?1 ORDER BY id",
    )?;
    let rows = stmt
        .query_map([group_id], row_to_transaction)?
        .collect::<Result<Vec<_>, _>>()?;
    Ok(rows)
}

pub(crate) fn row_to_transaction(r: &rusqlite::Row<'_>) -> rusqlite::Result<Transaction> {
    let tx_type_s: String = r.get(3)?;
    let tags_json: String = r.get(7)?;
    let status_s: String = r.get(9)?;
    let tags: Vec<String> = serde_json::from_str(&tags_json).unwrap_or_default();
    Ok(Transaction {
        id: r.get(0)?,
        account_id: r.get(1)?,
        category_id: r.get(2)?,
        tx_type: TransactionType::parse(&tx_type_s).unwrap_or(TransactionType::Expense),
        amount_minor: r.get(4)?,
        occurred_at: r.get(5)?,
        note: r.get(6)?,
        tags,
        transfer_group_id: r.get(8)?,
        status: TransactionStatus::parse(&status_s).unwrap_or(TransactionStatus::Confirmed),
        origin: r.get(10)?,
        updated_at: r.get(11)?,
        deleted_at: r.get(12)?,
    })
}
