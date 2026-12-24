use std::collections::{HashMap, HashSet};

use runecash_domain::{
    Account, Category, DomainError, SNAPSHOT_SCHEMA_VERSION, SnapshotV1, SyncEntityType,
    Transaction, now_utc_rfc3339_ms,
};
use rusqlite::OptionalExtension;

use crate::store::{
    Store, StoreError, enqueue_outbox_tx, row_to_account, row_to_category, row_to_transaction,
    upsert_account_tx, upsert_categories_coordinated_tx, upsert_transaction_tx,
};

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct ImportStats {
    pub applied: usize,
    pub noop: usize,
    pub superseded: usize,
}

impl Store {
    /// Exports a deterministically sorted `SnapshotV1` per `contracts/snapshot-v1.md` § 3.
    pub fn export_snapshot_v1(&self, include_tombstones: bool) -> Result<SnapshotV1, StoreError> {
        let accounts = self.list_accounts(include_tombstones)?;
        let categories = self.list_categories(include_tombstones)?;
        let transactions = self.list_transactions(&crate::TransactionFilter {
            include_deleted: include_tombstones,
            ..Default::default()
        })?;
        let mut snap = SnapshotV1 {
            schema_version: SNAPSHOT_SCHEMA_VERSION,
            exported_at: now_utc_rfc3339_ms(),
            source: Some("runecash_mobile".to_string()),
            accounts,
            categories,
            transactions,
        };
        snap.sort_deterministic();
        Ok(snap)
    }

    /// Atomically validates and imports `SnapshotV1` in strict topological order with UUIDv7
    /// idempotency and LWW conflict resolution per `contracts/snapshot-v1.md` § 4.
    pub fn import_snapshot_v1(&self, snap: &SnapshotV1) -> Result<ImportStats, StoreError> {
        let existing_accounts: HashSet<String> = self
            .list_accounts(true)?
            .into_iter()
            .map(|a| a.id)
            .collect();
        let existing_categories: HashMap<String, Category> = self
            .list_categories(true)?
            .into_iter()
            .map(|c| (c.id.clone(), c))
            .collect();

        // Pre-commit strict validation across entire payload.
        snap.validate_with_context(&existing_accounts, &existing_categories)?;

        let tx = self.conn.unchecked_transaction()?;
        let mut stats = ImportStats::default();

        // 1. Accounts
        for acc in &snap.accounts {
            let existing: Option<Account> = tx
                .query_row(
                    "SELECT id, name, currency, opening_balance_minor, opening_balance_at, archived_at, updated_at, deleted_at
                     FROM accounts WHERE id = ?1",
                    [&acc.id],
                    row_to_account,
                )
                .optional()?;
            match existing {
                None => {
                    upsert_account_tx(&tx, acc)?;
                    enqueue_outbox_tx(&tx, SyncEntityType::Account, &acc.id, &acc.updated_at)?;
                    stats.applied += 1;
                }
                Some(ref cur) if cur.canonical_eq(acc) => {
                    stats.noop += 1;
                }
                Some(ref cur) if acc.updated_at > cur.updated_at => {
                    upsert_account_tx(&tx, acc)?;
                    enqueue_outbox_tx(&tx, SyncEntityType::Account, &acc.id, &acc.updated_at)?;
                    stats.applied += 1;
                }
                Some(_) => {
                    stats.superseded += 1;
                }
            }
        }

        // 2. Categories. Select final versions under LWW first, then apply them as one
        // coordinated batch so parent/child kind changes do not fail on intermediate states.
        let mut ordered_cats: Vec<&Category> = snap.categories.iter().collect();
        ordered_cats.sort_by_key(|c| c.parent_id.is_some());
        let mut cats_to_apply = Vec::new();
        for cat in ordered_cats {
            let existing: Option<Category> = tx
                .query_row(
                    "SELECT id, parent_id, name, kind, color, icon, updated_at, deleted_at
                     FROM categories WHERE id = ?1",
                    [&cat.id],
                    row_to_category,
                )
                .optional()?;
            match existing {
                None => {
                    cats_to_apply.push(cat);
                    stats.applied += 1;
                }
                Some(ref cur) if cur.canonical_eq(cat) => {
                    stats.noop += 1;
                }
                Some(ref cur) if cat.updated_at > cur.updated_at => {
                    cats_to_apply.push(cat);
                    stats.applied += 1;
                }
                Some(_) => {
                    stats.superseded += 1;
                }
            }
        }
        upsert_categories_coordinated_tx(&tx, &cats_to_apply)?;
        for cat in cats_to_apply {
            enqueue_outbox_tx(&tx, SyncEntityType::Category, &cat.id, &cat.updated_at)?;
        }

        // 3. Transactions
        for item in &snap.transactions {
            let existing: Option<Transaction> = tx
                .query_row(
                    "SELECT id, account_id, category_id, type, amount_minor, occurred_at, note, tags,
                            transfer_group_id, status, origin, updated_at, deleted_at
                     FROM transactions WHERE id = ?1",
                    [&item.id],
                    row_to_transaction,
                )
                .optional()?;
            match existing {
                None => {
                    upsert_transaction_tx(&tx, item)?;
                    enqueue_outbox_tx(
                        &tx,
                        SyncEntityType::Transaction,
                        &item.id,
                        &item.updated_at,
                    )?;
                    stats.applied += 1;
                }
                Some(ref cur) if cur.origin != item.origin => {
                    return Err(StoreError::Domain(DomainError::new(
                        "origin_immutable",
                        format!(
                            "Snapshot transaction '{}' attempts to change origin '{}' -> '{}'",
                            item.id, cur.origin, item.origin
                        ),
                    )));
                }
                Some(ref cur) if cur.canonical_eq(item) => {
                    stats.noop += 1;
                }
                Some(ref cur) if item.updated_at > cur.updated_at => {
                    upsert_transaction_tx(&tx, item)?;
                    enqueue_outbox_tx(
                        &tx,
                        SyncEntityType::Transaction,
                        &item.id,
                        &item.updated_at,
                    )?;
                    stats.applied += 1;
                }
                Some(_) => {
                    stats.superseded += 1;
                }
            }
        }

        tx.commit()?;
        Ok(stats)
    }
}
