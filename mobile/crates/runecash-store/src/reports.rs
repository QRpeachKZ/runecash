use std::collections::BTreeMap;

use runecash_domain::{
    AccountBalance, CategoryReportRow, CurrencyReport, PeriodReport, SubcategoryReportRow,
    Transaction, TransactionStatus, TransactionType,
};
use rusqlite::{OptionalExtension, params, types::Value as SqlValue};

use crate::store::{Store, StoreError, row_to_account, row_to_transaction};

#[derive(Debug, Clone, Default)]
pub struct TransactionFilter {
    pub from_utc: Option<String>,
    pub to_utc: Option<String>,
    pub account_id: Option<String>,
    pub category_id: Option<String>,
    pub tx_type: Option<TransactionType>,
    pub status: Option<TransactionStatus>,
    /// Exact origin (e.g. `"mobile"`, `"agent:hermes"`) OR `"agent:"` prefix to match all agents.
    pub origin: Option<String>,
    pub search_text: Option<String>,
    pub include_deleted: bool,
    pub limit: Option<usize>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct AutofillSuggestion {
    pub category_id: Option<String>,
    pub note: Option<String>,
    pub tags: Vec<String>,
    pub match_count: i64,
}

impl Store {
    /// Deterministic SQL account balance report:
    /// `confirmed_balance_minor = opening_balance_minor + SUM(income, transfer_in) - SUM(expense, transfer_out)`
    /// over `deleted_at IS NULL AND status = 'confirmed'`, with separate `draft_delta_minor` & `draft_count`.
    pub fn account_balances(
        &self,
        include_archived: bool,
    ) -> Result<Vec<AccountBalance>, StoreError> {
        let archive_clause = if include_archived {
            ""
        } else {
            "AND a.archived_at IS NULL"
        };
        let sql = format!(
            "SELECT
                a.id, a.name, a.currency, a.opening_balance_minor, a.opening_balance_at,
                a.archived_at, a.updated_at, a.deleted_at,
                a.opening_balance_minor + COALESCE(SUM(
                    CASE
                        WHEN t.id IS NOT NULL AND t.deleted_at IS NULL AND t.status = 'confirmed' THEN
                            CASE
                                WHEN t.type IN ('income', 'transfer_in') THEN t.amount_minor
                                WHEN t.type IN ('expense', 'transfer_out') THEN -t.amount_minor
                                ELSE 0
                            END
                        ELSE 0
                    END
                ), 0) AS confirmed_balance_minor,
                COALESCE(SUM(
                    CASE
                        WHEN t.id IS NOT NULL AND t.deleted_at IS NULL AND t.status = 'draft' THEN
                            CASE
                                WHEN t.type IN ('income', 'transfer_in') THEN t.amount_minor
                                WHEN t.type IN ('expense', 'transfer_out') THEN -t.amount_minor
                                ELSE 0
                            END
                        ELSE 0
                    END
                ), 0) AS draft_delta_minor,
                COALESCE(SUM(
                    CASE
                        WHEN t.id IS NOT NULL AND t.deleted_at IS NULL AND t.status = 'draft' THEN 1
                        ELSE 0
                    END
                ), 0) AS draft_count
             FROM accounts a
             LEFT JOIN transactions t ON t.account_id = a.id
             WHERE a.deleted_at IS NULL {archive_clause}
             GROUP BY a.id
             ORDER BY a.archived_at IS NOT NULL ASC, a.id ASC"
        );
        let mut stmt = self.conn.prepare(&sql)?;
        let rows = stmt.query_map([], |r| {
            let account = row_to_account(r)?;
            Ok(AccountBalance {
                account,
                confirmed_balance_minor: r.get(8)?,
                draft_delta_minor: r.get(9)?,
                draft_count: r.get(10)?,
            })
        })?;
        let mut out = Vec::new();
        for row in rows {
            out.push(row?);
        }
        Ok(out)
    }

    /// Deterministic SQL period report grouped STRICTLY by `Account.currency`.
    /// Never sums across currencies; excludes soft-deleted, `draft`, and transfer legs.
    pub fn period_report(
        &self,
        from_utc: Option<&str>,
        to_utc: Option<&str>,
        account_id: Option<&str>,
    ) -> Result<PeriodReport, StoreError> {
        let mut where_clauses = vec![
            "t.deleted_at IS NULL".to_string(),
            "a.deleted_at IS NULL".to_string(),
            "t.status = 'confirmed'".to_string(),
            "t.type IN ('expense', 'income')".to_string(),
        ];
        let mut bind: Vec<SqlValue> = Vec::new();
        if let Some(from) = from_utc {
            bind.push(SqlValue::Text(from.to_string()));
            where_clauses.push(format!("t.occurred_at >= ?{}", bind.len()));
        }
        if let Some(to) = to_utc {
            bind.push(SqlValue::Text(to.to_string()));
            where_clauses.push(format!("t.occurred_at <= ?{}", bind.len()));
        }
        if let Some(aid) = account_id {
            bind.push(SqlValue::Text(aid.to_string()));
            where_clauses.push(format!("t.account_id = ?{}", bind.len()));
        }
        let where_sql = where_clauses.join(" AND ");

        // 1. Per-currency income/expense/net totals
        let totals_sql = format!(
            "SELECT
                a.currency,
                COALESCE(SUM(CASE WHEN t.type = 'income' THEN t.amount_minor ELSE 0 END), 0) AS income_minor,
                COALESCE(SUM(CASE WHEN t.type = 'expense' THEN t.amount_minor ELSE 0 END), 0) AS expense_minor
             FROM transactions t
             JOIN accounts a ON a.id = t.account_id
             WHERE {where_sql}
             GROUP BY a.currency
             ORDER BY a.currency ASC"
        );
        let mut by_currency: BTreeMap<String, CurrencyReport> = BTreeMap::new();
        {
            let mut stmt = self.conn.prepare(&totals_sql)?;
            let rows = stmt.query_map(rusqlite::params_from_iter(bind.iter()), |r| {
                let currency: String = r.get(0)?;
                let income_minor: i64 = r.get(1)?;
                let expense_minor: i64 = r.get(2)?;
                Ok((currency, income_minor, expense_minor))
            })?;
            for row in rows {
                let (currency, income_minor, expense_minor) = row?;
                by_currency.insert(
                    currency.clone(),
                    CurrencyReport {
                        currency,
                        income_minor,
                        expense_minor,
                        net_minor: income_minor - expense_minor,
                        expense_categories: Vec::new(),
                        income_categories: Vec::new(),
                    },
                );
            }
        }

        // 2. Per-currency parent -> child category drill-down
        let cat_sql = format!(
            "SELECT
                a.currency,
                t.type,
                COALESCE(p.id, c.id) AS root_id,
                COALESCE(p.name, c.name, 'Uncategorized') AS root_name,
                COALESCE(p.color, c.color) AS root_color,
                CASE WHEN c.parent_id IS NOT NULL THEN c.id ELSE NULL END AS sub_id,
                CASE WHEN c.parent_id IS NOT NULL THEN c.name ELSE NULL END AS sub_name,
                SUM(t.amount_minor) AS total_minor,
                COUNT(*) AS tx_count
             FROM transactions t
             JOIN accounts a ON a.id = t.account_id
             LEFT JOIN categories c ON c.id = t.category_id
             LEFT JOIN categories p ON p.id = c.parent_id
             WHERE {where_sql}
             GROUP BY a.currency, t.type, root_id, root_name, root_color, sub_id, sub_name
             ORDER BY a.currency ASC, t.type ASC, total_minor DESC"
        );

        type GroupKey = (String, String, Option<String>, String, Option<String>);
        let mut grouped: BTreeMap<GroupKey, (i64, i64, Vec<SubcategoryReportRow>)> =
            BTreeMap::new();
        {
            let mut stmt = self.conn.prepare(&cat_sql)?;
            let rows = stmt.query_map(rusqlite::params_from_iter(bind.iter()), |r| {
                Ok((
                    r.get::<_, String>(0)?,
                    r.get::<_, String>(1)?,
                    r.get::<_, Option<String>>(2)?,
                    r.get::<_, String>(3)?,
                    r.get::<_, Option<String>>(4)?,
                    r.get::<_, Option<String>>(5)?,
                    r.get::<_, Option<String>>(6)?,
                    r.get::<_, i64>(7)?,
                    r.get::<_, i64>(8)?,
                ))
            })?;
            for row in rows {
                let (currency, tx_type, root_id, root_name, root_color, sub_id, sub_name, amt, cnt) =
                    row?;
                let entry = grouped
                    .entry((currency, tx_type, root_id, root_name, root_color))
                    .or_insert_with(|| (0, 0, Vec::new()));
                entry.0 += amt;
                entry.1 += cnt;
                if let (Some(sid), Some(sname)) = (sub_id, sub_name) {
                    entry.2.push(SubcategoryReportRow {
                        category_id: Some(sid),
                        category_name: sname,
                        amount_minor: amt,
                        tx_count: cnt,
                    });
                }
            }
        }

        for ((currency, tx_type, parent_id, parent_name, parent_color), (total, cnt, mut subs)) in
            grouped
        {
            subs.sort_by(|a, b| {
                b.amount_minor
                    .cmp(&a.amount_minor)
                    .then_with(|| a.category_name.cmp(&b.category_name))
            });
            let row = CategoryReportRow {
                parent_id,
                parent_name,
                parent_color,
                amount_minor: total,
                tx_count: cnt,
                subcategories: subs,
            };
            if let Some(report) = by_currency.get_mut(&currency) {
                if tx_type == "expense" {
                    report.expense_categories.push(row);
                } else if tx_type == "income" {
                    report.income_categories.push(row);
                }
            }
        }

        for report in by_currency.values_mut() {
            report.expense_categories.sort_by(|a, b| {
                b.amount_minor
                    .cmp(&a.amount_minor)
                    .then_with(|| a.parent_name.cmp(&b.parent_name))
            });
            report.income_categories.sort_by(|a, b| {
                b.amount_minor
                    .cmp(&a.amount_minor)
                    .then_with(|| a.parent_name.cmp(&b.parent_name))
            });
        }

        Ok(PeriodReport { by_currency })
    }

    /// Queries transactions with chronological ordering (`occurred_at DESC, id DESC`) and rich filtering.
    pub fn list_transactions(
        &self,
        filter: &TransactionFilter,
    ) -> Result<Vec<Transaction>, StoreError> {
        let mut clauses = Vec::new();
        let mut bind: Vec<SqlValue> = Vec::new();

        if !filter.include_deleted {
            clauses.push("t.deleted_at IS NULL".to_string());
        }
        if let Some(ref from) = filter.from_utc {
            bind.push(SqlValue::Text(from.clone()));
            clauses.push(format!("t.occurred_at >= ?{}", bind.len()));
        }
        if let Some(ref to) = filter.to_utc {
            bind.push(SqlValue::Text(to.clone()));
            clauses.push(format!("t.occurred_at <= ?{}", bind.len()));
        }
        if let Some(ref aid) = filter.account_id {
            bind.push(SqlValue::Text(aid.clone()));
            clauses.push(format!("t.account_id = ?{}", bind.len()));
        }
        if let Some(ref cid) = filter.category_id {
            bind.push(SqlValue::Text(cid.clone()));
            let idx = bind.len();
            // Match exact category OR any Level-2 child of a Level-1 root category.
            clauses.push(format!("(t.category_id = ?{idx} OR c.parent_id = ?{idx})"));
        }
        if let Some(tx_type) = filter.tx_type {
            bind.push(SqlValue::Text(tx_type.as_str().to_string()));
            clauses.push(format!("t.type = ?{}", bind.len()));
        }
        if let Some(status) = filter.status {
            bind.push(SqlValue::Text(status.as_str().to_string()));
            clauses.push(format!("t.status = ?{}", bind.len()));
        }
        if let Some(ref origin) = filter.origin {
            if origin == "agent:" {
                clauses.push("t.origin LIKE 'agent:%'".to_string());
            } else {
                bind.push(SqlValue::Text(origin.clone()));
                clauses.push(format!("t.origin = ?{}", bind.len()));
            }
        }
        // SQLite's built-in LOWER() is ASCII-only, so Cyrillic/Unicode queries (e.g. "Кофе" <-> "кофе")
        // are filtered in Rust with full Unicode case folding before applying `filter.limit`.
        let search_needle = filter
            .search_text
            .as_deref()
            .map(str::trim)
            .filter(|s| !s.is_empty())
            .map(str::to_lowercase);

        let where_sql = if clauses.is_empty() {
            String::new()
        } else {
            format!("WHERE {}", clauses.join(" AND "))
        };
        let limit_sql = match (search_needle.is_some(), filter.limit) {
            (false, Some(n)) => format!("LIMIT {n}"),
            _ => String::new(),
        };

        let sql = format!(
            "SELECT t.id, t.account_id, t.category_id, t.type, t.amount_minor, t.occurred_at,
                    t.note, t.tags, t.transfer_group_id, t.status, t.origin, t.updated_at, t.deleted_at,
                    c.name, p.name
             FROM transactions t
             LEFT JOIN categories c ON c.id = t.category_id
             LEFT JOIN categories p ON p.id = c.parent_id
             {where_sql}
             ORDER BY t.occurred_at DESC, t.id DESC
             {limit_sql}"
        );
        let mut stmt = self.conn.prepare(&sql)?;
        let rows = stmt.query_map(rusqlite::params_from_iter(bind.iter()), |r| {
            let tx = row_to_transaction(r)?;
            let cat_name: Option<String> = r.get(13)?;
            let parent_name: Option<String> = r.get(14)?;
            Ok((tx, cat_name, parent_name))
        })?;
        let mut out = Vec::new();
        for row in rows {
            let (tx, cat_name, parent_name) = row?;
            if let Some(ref needle) = search_needle {
                let note_hit = tx
                    .note
                    .as_deref()
                    .is_some_and(|n| n.to_lowercase().contains(needle));
                let tag_hit = tx.tags.iter().any(|t| t.to_lowercase().contains(needle));
                let cat_hit = cat_name
                    .as_deref()
                    .is_some_and(|n| n.to_lowercase().contains(needle));
                let parent_hit = parent_name
                    .as_deref()
                    .is_some_and(|n| n.to_lowercase().contains(needle));
                let amt_hit = (tx.amount_minor / 100).to_string().contains(needle)
                    || runecash_domain::format_minor_plain(tx.amount_minor).contains(needle);
                if !(note_hit || tag_hit || cat_hit || parent_hit || amt_hit) {
                    continue;
                }
            }
            out.push(tx);
            if let Some(limit) = filter.limit
                && out.len() >= limit
            {
                break;
            }
        }
        Ok(out)
    }

    /// Smart autofill lookup: finds the most frequent/recent prior category + note + tags
    /// for `(account_id, tx_type, amount_minor)` (falling back to same `tx_type, amount_minor`
    /// across accounts if none exist on this account).
    pub fn smart_autofill(
        &self,
        account_id: &str,
        tx_type: TransactionType,
        amount_minor: i64,
    ) -> Result<Option<AutofillSuggestion>, StoreError> {
        if amount_minor <= 0 || tx_type.is_transfer() {
            return Ok(None);
        }
        let found = self
            .conn
            .query_row(
                "SELECT category_id, note, tags, COUNT(*) AS cnt, MAX(occurred_at) AS latest
                 FROM transactions
                 WHERE deleted_at IS NULL
                   AND type = ?1
                   AND amount_minor = ?2
                   AND (category_id IS NOT NULL OR note IS NOT NULL)
                 GROUP BY account_id = ?3, category_id, note, tags
                 ORDER BY (account_id = ?3) DESC, cnt DESC, latest DESC
                 LIMIT 1",
                params![tx_type.as_str(), amount_minor, account_id],
                |r| {
                    let tags_json: String = r.get(2)?;
                    let tags: Vec<String> = serde_json::from_str(&tags_json).unwrap_or_default();
                    Ok(AutofillSuggestion {
                        category_id: r.get(0)?,
                        note: r.get(1)?,
                        tags,
                        match_count: r.get(3)?,
                    })
                },
            )
            .optional()?;
        Ok(found)
    }
}
