use runecash_domain::{Account, Category, CategoryKind, new_uuidv7, now_utc_rfc3339_ms};

use crate::{Store, StoreError};

/// Seeds clean starter accounts & 2-level categories on first app launch when the database is empty.
/// Returns `true` if starter data was created, `false` if accounts or categories already exist.
pub fn seed_starter_if_empty(store: &Store) -> Result<bool, StoreError> {
    if !store.list_accounts(true)?.is_empty() || !store.list_categories(true)?.is_empty() {
        return Ok(false);
    }
    let now = now_utc_rfc3339_ms();

    let acc_rub = Account {
        id: new_uuidv7(),
        name: "Cards RUB".to_string(),
        currency: "RUB".to_string(),
        opening_balance_minor: 500_000,
        opening_balance_at: now.clone(),
        archived_at: None,
        updated_at: now.clone(),
        deleted_at: None,
    };
    let acc_usd = Account {
        id: new_uuidv7(),
        name: "USD Reserve".to_string(),
        currency: "USD".to_string(),
        opening_balance_minor: 25_000,
        opening_balance_at: now.clone(),
        archived_at: None,
        updated_at: now.clone(),
        deleted_at: None,
    };
    store.upsert_account(&acc_rub)?;
    store.upsert_account(&acc_usd)?;

    let roots: &[(&str, CategoryKind, &str, &str, &[&str])] = &[
        (
            "Food",
            CategoryKind::Expense,
            "#e07a5f",
            "utensils",
            &["Groceries", "Coffee", "Dining Out"],
        ),
        (
            "Transport",
            CategoryKind::Expense,
            "#3d7eaa",
            "car",
            &["Taxi", "Transit", "Fuel"],
        ),
        (
            "Home",
            CategoryKind::Expense,
            "#8d6a9f",
            "home",
            &["Rent", "Utilities", "Internet"],
        ),
        (
            "Health",
            CategoryKind::Expense,
            "#d95d77",
            "heart",
            &["Pharmacy", "Clinic"],
        ),
        (
            "Income",
            CategoryKind::Income,
            "#169c65",
            "wallet",
            &["Salary", "Freelance", "Bonus"],
        ),
    ];

    for (name, kind, color, icon, subs) in roots {
        let root_id = new_uuidv7();
        store.upsert_category(&Category {
            id: root_id.clone(),
            parent_id: None,
            name: (*name).to_string(),
            kind: *kind,
            color: Some((*color).to_string()),
            icon: Some((*icon).to_string()),
            updated_at: now.clone(),
            deleted_at: None,
        })?;
        for sub in *subs {
            store.upsert_category(&Category {
                id: new_uuidv7(),
                parent_id: Some(root_id.clone()),
                name: (*sub).to_string(),
                kind: *kind,
                color: None,
                icon: None,
                updated_at: now.clone(),
                deleted_at: None,
            })?;
        }
    }

    Ok(true)
}
