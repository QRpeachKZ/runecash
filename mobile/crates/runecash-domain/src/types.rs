use std::collections::{BTreeMap, HashSet};

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::error::DomainError;
use crate::id::validate_uuidv7;
use crate::time::validate_timestamp;

/// Validates a 3-letter uppercase ASCII ISO-4217 currency code (`^[A-Z]{3}$`).
pub fn validate_currency(currency: &str) -> Result<(), DomainError> {
    let b = currency.as_bytes();
    if b.len() == 3 && b.iter().all(|c| c.is_ascii_uppercase()) {
        Ok(())
    } else {
        Err(DomainError::new(
            "invalid_currency",
            format!("Currency must be 3 uppercase ASCII letters (ISO-4217), got '{currency}'"),
        ))
    }
}

/// Validates `Transaction.origin` per `contracts/domain-rules.md` § 1.5:
/// `^(mobile|migration|agent:[a-z0-9][a-z0-9_-]{0,47})$`
pub fn validate_origin(origin: &str) -> Result<(), DomainError> {
    if origin == "mobile" || origin == "migration" {
        return Ok(());
    }
    if let Some(name) = origin.strip_prefix("agent:") {
        let b = name.as_bytes();
        if (1..=48).contains(&b.len())
            && matches!(b[0], b'a'..=b'z' | b'0'..=b'9')
            && b[1..]
                .iter()
                .all(|&c| matches!(c, b'a'..=b'z' | b'0'..=b'9' | b'_' | b'-'))
        {
            return Ok(());
        }
    }
    Err(DomainError::new(
        "invalid_origin",
        format!("Invalid origin '{origin}'"),
    ))
}

/// Extracts compact display badge label for `origin`:
/// - `mobile` -> `None` (MUST be hidden in UI)
/// - `agent:<name>` -> `Some("<name>")`
/// - `migration` -> `None` (or optional secondary indicator when filtering)
pub fn origin_badge_label(origin: &str) -> Option<&str> {
    origin.strip_prefix("agent:")
}

/// Validates `X-Device-Id` header (`^[a-zA-Z0-9._-]{1,64}$`).
pub fn validate_device_id(device_id: &str) -> Result<(), DomainError> {
    let b = device_id.as_bytes();
    if (1..=64).contains(&b.len())
        && b.iter()
            .all(|&c| c.is_ascii_alphanumeric() || matches!(c, b'.' | b'_' | b'-'))
    {
        Ok(())
    } else {
        Err(DomainError::new(
            "invalid_device_id",
            format!("Invalid X-Device-Id '{device_id}'"),
        ))
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum CategoryKind {
    Expense,
    Income,
    Both,
}

impl CategoryKind {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Expense => "expense",
            Self::Income => "income",
            Self::Both => "both",
        }
    }

    pub fn parse(s: &str) -> Result<Self, DomainError> {
        match s {
            "expense" => Ok(Self::Expense),
            "income" => Ok(Self::Income),
            "both" => Ok(Self::Both),
            _ => Err(DomainError::new(
                "invalid_field",
                format!("Invalid category kind '{s}'"),
            )),
        }
    }

    pub fn allows_child(self, child: CategoryKind) -> bool {
        match self {
            Self::Both => true,
            Self::Expense => matches!(child, Self::Expense),
            Self::Income => matches!(child, Self::Income),
        }
    }

    pub fn matches_tx_type(self, tx_type: TransactionType) -> bool {
        matches!(
            (self, tx_type),
            (
                Self::Both,
                TransactionType::Expense | TransactionType::Income
            ) | (Self::Expense, TransactionType::Expense)
                | (Self::Income, TransactionType::Income)
        )
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransactionType {
    Expense,
    Income,
    TransferOut,
    TransferIn,
}

impl TransactionType {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Expense => "expense",
            Self::Income => "income",
            Self::TransferOut => "transfer_out",
            Self::TransferIn => "transfer_in",
        }
    }

    pub fn parse(s: &str) -> Result<Self, DomainError> {
        match s {
            "expense" => Ok(Self::Expense),
            "income" => Ok(Self::Income),
            "transfer_out" => Ok(Self::TransferOut),
            "transfer_in" => Ok(Self::TransferIn),
            _ => Err(DomainError::new(
                "invalid_field",
                format!("Invalid transaction type '{s}'"),
            )),
        }
    }

    pub fn is_transfer(self) -> bool {
        matches!(self, Self::TransferOut | Self::TransferIn)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransactionStatus {
    #[default]
    Confirmed,
    Draft,
}

impl TransactionStatus {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Confirmed => "confirmed",
            Self::Draft => "draft",
        }
    }

    pub fn parse(s: &str) -> Result<Self, DomainError> {
        match s {
            "confirmed" => Ok(Self::Confirmed),
            "draft" => Ok(Self::Draft),
            _ => Err(DomainError::new(
                "invalid_field",
                format!("Invalid transaction status '{s}'"),
            )),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Account {
    pub id: String,
    pub name: String,
    pub currency: String,
    pub opening_balance_minor: i64,
    pub opening_balance_at: String,
    #[serde(default)]
    pub archived_at: Option<String>,
    pub updated_at: String,
    #[serde(default)]
    pub deleted_at: Option<String>,
}

impl Account {
    pub fn validate(&self) -> Result<(), DomainError> {
        validate_uuidv7(&self.id)?;
        let trimmed = self.name.trim();
        if trimmed.is_empty() || trimmed.chars().count() > 120 {
            return Err(DomainError::new(
                "invalid_field",
                "Account name trimmed length must be 1..=120",
            ));
        }
        validate_currency(&self.currency)?;
        validate_timestamp(&self.opening_balance_at)?;
        if let Some(ref ts) = self.archived_at {
            validate_timestamp(ts)?;
        }
        validate_timestamp(&self.updated_at)?;
        if let Some(ref ts) = self.deleted_at {
            validate_timestamp(ts)?;
        }
        Ok(())
    }

    pub fn canonical_eq(&self, other: &Self) -> bool {
        self == other
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Category {
    pub id: String,
    #[serde(default)]
    pub parent_id: Option<String>,
    pub name: String,
    pub kind: CategoryKind,
    #[serde(default)]
    pub color: Option<String>,
    #[serde(default)]
    pub icon: Option<String>,
    pub updated_at: String,
    #[serde(default)]
    pub deleted_at: Option<String>,
}

impl Category {
    pub fn validate(&self) -> Result<(), DomainError> {
        validate_uuidv7(&self.id)?;
        if let Some(ref pid) = self.parent_id {
            validate_uuidv7(pid)?;
            if pid == &self.id {
                return Err(DomainError::new(
                    "category_self_parent",
                    "Category parent_id cannot equal its own id",
                ));
            }
        }
        let trimmed = self.name.trim();
        if trimmed.is_empty() || trimmed.chars().count() > 120 {
            return Err(DomainError::new(
                "invalid_field",
                "Category name trimmed length must be 1..=120",
            ));
        }
        if let Some(ref color) = self.color
            && color.chars().count() > 32
        {
            return Err(DomainError::new(
                "invalid_field",
                "Category color exceeds 32 chars",
            ));
        }
        if let Some(ref icon) = self.icon
            && icon.chars().count() > 64
        {
            return Err(DomainError::new(
                "invalid_field",
                "Category icon exceeds 64 chars",
            ));
        }
        validate_timestamp(&self.updated_at)?;
        if let Some(ref ts) = self.deleted_at {
            validate_timestamp(ts)?;
        }
        Ok(())
    }

    pub fn validate_against_parent(&self, parent: &Category) -> Result<(), DomainError> {
        // Soft-deleted tombstones retain parent_id != id, FK existence, and acyclicity,
        // but skip active-tree depth and kind checks so syncing or restoring snapshots
        // after a root category was narrowed or reparented never fails (D-016).
        if self.deleted_at.is_some() {
            return Ok(());
        }
        if parent.parent_id.is_some() {
            return Err(DomainError::new(
                "category_depth_exceeded",
                "Cannot attach category to a Level-2 category (max depth is 2)",
            ));
        }
        if !parent.kind.allows_child(self.kind) {
            return Err(DomainError::new(
                "category_kind_mismatch",
                format!(
                    "Child kind '{}' conflicts with parent kind '{}'",
                    self.kind.as_str(),
                    parent.kind.as_str()
                ),
            ));
        }
        Ok(())
    }

    pub fn canonical_eq(&self, other: &Self) -> bool {
        self == other
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Transaction {
    pub id: String,
    pub account_id: String,
    #[serde(default)]
    pub category_id: Option<String>,
    #[serde(rename = "type")]
    pub tx_type: TransactionType,
    pub amount_minor: i64,
    pub occurred_at: String,
    #[serde(default)]
    pub note: Option<String>,
    #[serde(default)]
    pub tags: Vec<String>,
    #[serde(default)]
    pub transfer_group_id: Option<String>,
    #[serde(default)]
    pub status: TransactionStatus,
    pub origin: String,
    pub updated_at: String,
    #[serde(default)]
    pub deleted_at: Option<String>,
}

impl Transaction {
    pub fn validate(&self) -> Result<(), DomainError> {
        validate_uuidv7(&self.id)?;
        validate_uuidv7(&self.account_id)?;
        if let Some(ref cid) = self.category_id {
            validate_uuidv7(cid)?;
        }
        if self.amount_minor <= 0 {
            return Err(DomainError::new(
                "invalid_amount",
                "Transaction amount_minor must be strictly positive (> 0)",
            ));
        }
        validate_timestamp(&self.occurred_at)?;
        if let Some(ref note) = self.note
            && note.chars().count() > 2000
        {
            return Err(DomainError::new(
                "invalid_field",
                "Transaction note exceeds 2000 chars",
            ));
        }
        if self.tags.len() > 32 {
            return Err(DomainError::new(
                "invalid_field",
                "Transaction supports at most 32 tags",
            ));
        }
        let mut seen_tags = HashSet::with_capacity(self.tags.len());
        for tag in &self.tags {
            let trimmed = tag.trim();
            if trimmed.is_empty() || trimmed.chars().count() > 64 {
                return Err(DomainError::new(
                    "invalid_field",
                    "Each tag must have trimmed length 1..=64",
                ));
            }
            if !seen_tags.insert(trimmed) {
                return Err(DomainError::new(
                    "invalid_field",
                    format!("Duplicate tag '{trimmed}'"),
                ));
            }
        }

        if self.tx_type.is_transfer() {
            let Some(ref gid) = self.transfer_group_id else {
                return Err(DomainError::new(
                    "invalid_transfer",
                    "Transfer transaction requires non-null transfer_group_id",
                ));
            };
            validate_uuidv7(gid)?;
            if self.category_id.is_some() {
                return Err(DomainError::new(
                    "invalid_transfer",
                    "Transfer transaction must have category_id = null",
                ));
            }
        } else if self.transfer_group_id.is_some() {
            return Err(DomainError::new(
                "invalid_transfer",
                "Non-transfer transaction must have transfer_group_id = null",
            ));
        }

        validate_origin(&self.origin)?;
        validate_timestamp(&self.updated_at)?;
        if let Some(ref ts) = self.deleted_at {
            validate_timestamp(ts)?;
        }
        Ok(())
    }

    pub fn normalized_tags(&self) -> Vec<String> {
        let mut tags: Vec<String> = self
            .tags
            .iter()
            .map(|t| t.trim().to_string())
            .filter(|t| !t.is_empty())
            .collect();
        tags.sort();
        tags.dedup();
        tags
    }

    pub fn canonical_eq(&self, other: &Self) -> bool {
        self.id == other.id
            && self.account_id == other.account_id
            && self.category_id == other.category_id
            && self.tx_type == other.tx_type
            && self.amount_minor == other.amount_minor
            && self.occurred_at == other.occurred_at
            && self.note == other.note
            && self.normalized_tags() == other.normalized_tags()
            && self.transfer_group_id == other.transfer_group_id
            && self.status == other.status
            && self.origin == other.origin
            && self.updated_at == other.updated_at
            && self.deleted_at == other.deleted_at
    }
}

/// Validates a raw JSON transaction object before typed deserialization so non-integer
/// `amount_minor` values (e.g. `12.34`) deterministically produce `invalid_amount`.
pub fn parse_and_validate_transaction_json(value: &Value) -> Result<Transaction, DomainError> {
    if let Some(amount_val) = value.get("amount_minor")
        && (!amount_val.is_i64() || amount_val.as_i64().is_none_or(|v| v <= 0))
    {
        return Err(DomainError::new(
            "invalid_amount",
            "amount_minor must be a strictly positive integer",
        ));
    }
    let tx: Transaction = serde_json::from_value(value.clone())
        .map_err(|e| DomainError::new("invalid_field", format!("Invalid transaction JSON: {e}")))?;
    tx.validate()?;
    Ok(tx)
}

/// Validates a transfer pair (`transfer_out` + `transfer_in`).
pub fn validate_transfer_pair(
    out_leg: &Transaction,
    in_leg: &Transaction,
) -> Result<(), DomainError> {
    out_leg.validate()?;
    in_leg.validate()?;
    if out_leg.tx_type != TransactionType::TransferOut
        || in_leg.tx_type != TransactionType::TransferIn
    {
        return Err(DomainError::new(
            "invalid_transfer",
            "Transfer pair must consist of one transfer_out and one transfer_in",
        ));
    }
    if out_leg.transfer_group_id.is_none() || out_leg.transfer_group_id != in_leg.transfer_group_id
    {
        return Err(DomainError::new(
            "invalid_transfer",
            "Transfer legs must share a non-null transfer_group_id",
        ));
    }
    if out_leg.account_id == in_leg.account_id {
        return Err(DomainError::new(
            "invalid_transfer",
            "Transfer source and destination accounts must be distinct",
        ));
    }
    if out_leg.id == in_leg.id {
        return Err(DomainError::new(
            "invalid_transfer",
            "Transfer legs must have distinct transaction IDs",
        ));
    }
    Ok(())
}

// ============================================================================
// Report Models (Strictly Per-Currency — Never Cross-Currency Totals)
// ============================================================================

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AccountBalance {
    pub account: Account,
    pub confirmed_balance_minor: i64,
    pub draft_delta_minor: i64,
    pub draft_count: i64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SubcategoryReportRow {
    pub category_id: Option<String>,
    pub category_name: String,
    pub amount_minor: i64,
    pub tx_count: i64,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CategoryReportRow {
    pub parent_id: Option<String>,
    pub parent_name: String,
    pub parent_color: Option<String>,
    pub amount_minor: i64,
    pub tx_count: i64,
    pub subcategories: Vec<SubcategoryReportRow>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CurrencyReport {
    pub currency: String,
    pub income_minor: i64,
    pub expense_minor: i64,
    pub net_minor: i64,
    pub expense_categories: Vec<CategoryReportRow>,
    pub income_categories: Vec<CategoryReportRow>,
}

/// Strictly separated per-currency report map (`currency -> CurrencyReport`).
/// By design, carries NO combined cross-currency sum field.
#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize)]
pub struct PeriodReport {
    pub by_currency: BTreeMap<String, CurrencyReport>,
}

// ============================================================================
// Sync Protocol v1 DTOs (Additive-Compatible: Unknown JSON Fields Ignored)
// ============================================================================

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SyncEntityType {
    Account,
    Category,
    Transaction,
}

impl SyncEntityType {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Account => "account",
            Self::Category => "category",
            Self::Transaction => "transaction",
        }
    }

    pub fn parse(s: &str) -> Result<Self, DomainError> {
        match s {
            "account" => Ok(Self::Account),
            "category" => Ok(Self::Category),
            "transaction" => Ok(Self::Transaction),
            _ => Err(DomainError::new(
                "invalid_field",
                format!("Unknown sync entity_type '{s}'"),
            )),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "entity_type", content = "entity", rename_all = "snake_case")]
pub enum SyncEntityPayload {
    Account(Account),
    Category(Category),
    Transaction(Transaction),
}

impl SyncEntityPayload {
    pub fn entity_type(&self) -> SyncEntityType {
        match self {
            Self::Account(_) => SyncEntityType::Account,
            Self::Category(_) => SyncEntityType::Category,
            Self::Transaction(_) => SyncEntityType::Transaction,
        }
    }

    pub fn entity_id(&self) -> &str {
        match self {
            Self::Account(a) => &a.id,
            Self::Category(c) => &c.id,
            Self::Transaction(t) => &t.id,
        }
    }

    /// Topological tier: 0 = account, 1 = root category, 2 = child category, 3 = transaction.
    pub fn topological_tier(&self) -> u8 {
        match self {
            Self::Account(_) => 0,
            Self::Category(c) if c.parent_id.is_none() => 1,
            Self::Category(_) => 2,
            Self::Transaction(_) => 3,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncPushRequest {
    pub protocol_version: u32,
    pub items: Vec<SyncEntityPayload>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum SyncPushResultStatus {
    Applied,
    Noop,
    Superseded,
    Rejected,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncPushResultItem {
    pub entity_type: SyncEntityType,
    pub entity_id: String,
    pub status: SyncPushResultStatus,
    #[serde(default)]
    pub server_seq: Option<i64>,
    #[serde(default)]
    pub reason_code: Option<String>,
    #[serde(default)]
    pub message: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncPushResponse {
    #[serde(default)]
    pub protocol_version: u32,
    pub server_time: String,
    #[serde(default)]
    pub results: Vec<SyncPushResultItem>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncPullChange {
    pub server_seq: i64,
    #[serde(flatten)]
    pub payload: SyncEntityPayload,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncPullResponse {
    #[serde(default)]
    pub protocol_version: u32,
    pub server_time: String,
    #[serde(default)]
    pub since_seq: i64,
    #[serde(default)]
    pub next_seq: i64,
    #[serde(default)]
    pub has_more: bool,
    #[serde(default)]
    pub changes: Vec<SyncPullChange>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct HealthResponse {
    pub status: String,
    #[serde(default)]
    pub protocol_version: u32,
    #[serde(default)]
    pub schema_version: String,
    pub server_time: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncErrorDetail {
    pub code: String,
    pub message: String,
    #[serde(default)]
    pub details: Option<Value>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct SyncErrorEnvelope {
    pub error: SyncErrorDetail,
}
