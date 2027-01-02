use std::collections::{HashMap, HashSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::error::DomainError;
use crate::time::validate_timestamp;
use crate::types::{Account, Category, Transaction, TransactionType};

pub const SNAPSHOT_SCHEMA_VERSION: u32 = 1;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SnapshotV1 {
    pub schema_version: u32,
    pub exported_at: String,
    #[serde(default)]
    pub source: Option<String>,
    pub accounts: Vec<Account>,
    pub categories: Vec<Category>,
    pub transactions: Vec<Transaction>,
}

impl SnapshotV1 {
    /// Parses a JSON string strictly as `SnapshotV1`, verifying schema_version and rejecting floats
    /// in `amount_minor`.
    pub fn from_json_str(json: &str) -> Result<Self, DomainError> {
        let value: Value = serde_json::from_str(json)
            .map_err(|e| DomainError::new("invalid_field", format!("Malformed JSON: {e}")))?;
        Self::from_json_value(&value)
    }

    pub fn from_json_value(value: &Value) -> Result<Self, DomainError> {
        match value.get("schema_version").and_then(Value::as_u64) {
            Some(v) if v == SNAPSHOT_SCHEMA_VERSION as u64 => {}
            _ => {
                return Err(DomainError::new(
                    "unsupported_schema_version",
                    "Snapshot schema_version must equal 1",
                ));
            }
        }
        if let Some(txs) = value.get("transactions").and_then(Value::as_array) {
            for (idx, tx_val) in txs.iter().enumerate() {
                if let Some(amt) = tx_val.get("amount_minor")
                    && (!amt.is_i64() || amt.as_i64().is_none_or(|v| v <= 0))
                {
                    return Err(DomainError::new(
                        "invalid_amount",
                        "amount_minor must be a strictly positive integer",
                    )
                    .with_path(format!("transactions[{idx}]")));
                }
            }
        }
        let snap: SnapshotV1 = serde_json::from_value(value.clone()).map_err(|e| {
            DomainError::new("invalid_field", format!("Invalid snapshot schema: {e}"))
        })?;
        Ok(snap)
    }

    /// Sorts all entity lists and transaction tags deterministically per `contracts/snapshot-v1.md` § 3.
    pub fn sort_deterministic(&mut self) {
        self.accounts.sort_by(|a, b| a.id.cmp(&b.id));
        self.categories.sort_by(|a, b| {
            (
                a.parent_id.is_some(),
                a.parent_id.as_deref().unwrap_or(""),
                a.id.as_str(),
            )
                .cmp(&(
                    b.parent_id.is_some(),
                    b.parent_id.as_deref().unwrap_or(""),
                    b.id.as_str(),
                ))
        });
        for tx in &mut self.transactions {
            tx.tags = tx.normalized_tags();
        }
        self.transactions.sort_by(|a, b| {
            (a.occurred_at.as_str(), a.id.as_str()).cmp(&(b.occurred_at.as_str(), b.id.as_str()))
        });
    }

    /// Serializes canonically sorted JSON (pretty-printed UTF-8).
    pub fn to_canonical_json_pretty(&self) -> Result<String, DomainError> {
        let mut copy = self.clone();
        copy.sort_deterministic();
        serde_json::to_string_pretty(&copy)
            .map_err(|e| DomainError::new("invalid_field", format!("Serialization failed: {e}")))
    }

    /// Validates all snapshot invariants against an optional existing store context.
    pub fn validate_with_context(
        &self,
        existing_accounts: &HashSet<String>,
        existing_categories: &HashMap<String, Category>,
    ) -> Result<(), DomainError> {
        if self.schema_version != SNAPSHOT_SCHEMA_VERSION {
            return Err(DomainError::new(
                "unsupported_schema_version",
                format!("Unsupported schema_version {}", self.schema_version),
            ));
        }
        validate_timestamp(&self.exported_at).map_err(|e| e.with_path("exported_at"))?;

        // 1. Accounts: no duplicates, valid entities.
        let mut snap_account_ids = HashSet::with_capacity(self.accounts.len());
        for (idx, acc) in self.accounts.iter().enumerate() {
            if !snap_account_ids.insert(acc.id.clone()) {
                return Err(DomainError::new(
                    "duplicate_entity_id",
                    format!("Duplicate account id '{}'", acc.id),
                )
                .with_path(format!("accounts[{idx}]")));
            }
            acc.validate()
                .map_err(|e| e.with_path(format!("accounts[{idx}]({})", acc.id)))?;
        }

        // 2. Categories: no duplicates, valid entities, strict 2-level hierarchy.
        let mut snap_cats: HashMap<&str, &Category> = HashMap::with_capacity(self.categories.len());
        for (idx, cat) in self.categories.iter().enumerate() {
            if snap_cats.insert(cat.id.as_str(), cat).is_some() {
                return Err(DomainError::new(
                    "duplicate_entity_id",
                    format!("Duplicate category id '{}'", cat.id),
                )
                .with_path(format!("categories[{idx}]")));
            }
            cat.validate()
                .map_err(|e| e.with_path(format!("categories[{idx}]({})", cat.id)))?;
        }

        for (idx, cat) in self.categories.iter().enumerate() {
            if let Some(ref pid) = cat.parent_id {
                let parent = snap_cats
                    .get(pid.as_str())
                    .copied()
                    .or_else(|| existing_categories.get(pid.as_str()));
                let Some(parent) = parent else {
                    return Err(DomainError::new(
                        "foreign_key_missing",
                        format!("Parent category '{pid}' not found"),
                    )
                    .with_path(format!("categories[{idx}]({})", cat.id)));
                };
                // Reject cycles of any length (even across soft-deleted tombstones).
                let mut visited: HashSet<&str> = HashSet::new();
                visited.insert(cat.id.as_str());
                let mut cur_parent = Some(parent);
                while let Some(anc) = cur_parent {
                    if !visited.insert(anc.id.as_str()) {
                        return Err(DomainError::new(
                            "category_self_parent",
                            "Category hierarchy cannot contain a cycle",
                        )
                        .with_path(format!("categories[{idx}]({})", cat.id)));
                    }
                    cur_parent = anc.parent_id.as_deref().and_then(|next_pid| {
                        snap_cats
                            .get(next_pid)
                            .copied()
                            .or_else(|| existing_categories.get(next_pid))
                    });
                }
                cat.validate_against_parent(parent)
                    .map_err(|e| e.with_path(format!("categories[{idx}]({})", cat.id)))?;
            }
        }

        // 3. Transactions: no duplicates, valid entities, FK integrity, transfer pairs.
        let mut snap_tx_ids = HashSet::with_capacity(self.transactions.len());
        let mut transfer_groups: HashMap<&str, Vec<&Transaction>> = HashMap::new();
        let is_migration_snapshot = self.source.as_deref() == Some("mk_to_runecash");

        for (idx, tx) in self.transactions.iter().enumerate() {
            if !snap_tx_ids.insert(tx.id.as_str()) {
                return Err(DomainError::new(
                    "duplicate_entity_id",
                    format!("Duplicate transaction id '{}'", tx.id),
                )
                .with_path(format!("transactions[{idx}]")));
            }
            tx.validate()
                .map_err(|e| e.with_path(format!("transactions[{idx}]({})", tx.id)))?;

            if !snap_account_ids.contains(&tx.account_id)
                && !existing_accounts.contains(&tx.account_id)
            {
                return Err(DomainError::new(
                    "foreign_key_missing",
                    format!("Referenced account_id '{}' not found", tx.account_id),
                )
                .with_path(format!("transactions[{idx}]({})", tx.id)));
            }

            if let Some(ref cid) = tx.category_id
                && !snap_cats.contains_key(cid.as_str())
                && !existing_categories.contains_key(cid.as_str())
            {
                return Err(DomainError::new(
                    "foreign_key_missing",
                    format!("Referenced category_id '{cid}' not found"),
                )
                .with_path(format!("transactions[{idx}]({})", tx.id)));
            }

            if let Some(ref gid) = tx.transfer_group_id {
                transfer_groups.entry(gid.as_str()).or_default().push(tx);
            }
        }

        // 4. Transfer pair integrity per transfer_group_id.
        for (gid, legs) in transfer_groups {
            let mut out_leg: Option<&Transaction> = None;
            let mut in_leg: Option<&Transaction> = None;
            let mut any_migration = is_migration_snapshot;
            for leg in &legs {
                if leg.origin == "migration" {
                    any_migration = true;
                }
                match leg.tx_type {
                    TransactionType::TransferOut => {
                        if out_leg.is_some() {
                            return Err(DomainError::new(
                                "invalid_transfer",
                                format!("Duplicate transfer_out leg in group '{gid}'"),
                            ));
                        }
                        out_leg = Some(leg);
                    }
                    TransactionType::TransferIn => {
                        if in_leg.is_some() {
                            return Err(DomainError::new(
                                "invalid_transfer",
                                format!("Duplicate transfer_in leg in group '{gid}'"),
                            ));
                        }
                        in_leg = Some(leg);
                    }
                    _ => {
                        return Err(DomainError::new(
                            "invalid_transfer",
                            format!("Non-transfer leg in group '{gid}'"),
                        ));
                    }
                }
            }
            if any_migration && (out_leg.is_none() || in_leg.is_none()) {
                return Err(DomainError::new(
                    "invalid_transfer",
                    format!(
                        "Migration transfer group '{gid}' must have both transfer_out and transfer_in"
                    ),
                ));
            }
            if let (Some(out_tx), Some(in_tx)) = (out_leg, in_leg)
                && out_tx.account_id == in_tx.account_id
            {
                return Err(DomainError::new(
                    "invalid_transfer",
                    format!("Transfer group '{gid}' must link two distinct accounts"),
                ));
            }
        }

        Ok(())
    }

    pub fn validate(&self) -> Result<(), DomainError> {
        self.validate_with_context(&HashSet::new(), &HashMap::new())
    }
}
