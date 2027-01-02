use rusqlite::Connection;

pub const CURRENT_SCHEMA_VERSION: i32 = 3;

const MIGRATION_0003_CATEGORY_TOMBSTONE_ALIGNMENT: &str = r#"
DROP TRIGGER IF EXISTS trg_categories_insert_depth;
DROP TRIGGER IF EXISTS trg_categories_update_depth;

CREATE TRIGGER trg_categories_insert_depth
BEFORE INSERT ON categories
WHEN NEW.parent_id IS NOT NULL
BEGIN
    SELECT CASE
        WHEN NEW.deleted_at IS NULL
         AND (SELECT parent_id FROM categories WHERE id = NEW.parent_id) IS NOT NULL
        THEN RAISE(ABORT, 'category_depth_exceeded')
    END;
    SELECT CASE
        WHEN NEW.deleted_at IS NULL
         AND (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'expense'
         AND NEW.kind <> 'expense'
        THEN RAISE(ABORT, 'category_kind_mismatch')
        WHEN NEW.deleted_at IS NULL
         AND (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'income'
         AND NEW.kind <> 'income'
        THEN RAISE(ABORT, 'category_kind_mismatch')
    END;
END;

CREATE TRIGGER trg_categories_update_depth
BEFORE UPDATE ON categories
WHEN NEW.parent_id IS NOT NULL
BEGIN
    SELECT CASE
        WHEN EXISTS (
            WITH RECURSIVE ancestors(id) AS (
                SELECT NEW.parent_id
                UNION
                SELECT c.parent_id
                FROM categories c
                JOIN ancestors a ON c.id = a.id
                WHERE c.parent_id IS NOT NULL
            )
            SELECT 1 FROM ancestors WHERE id = NEW.id
        )
        THEN RAISE(ABORT, 'category_self_parent')
    END;
    SELECT CASE
        WHEN NEW.deleted_at IS NULL
         AND (SELECT parent_id FROM categories WHERE id = NEW.parent_id) IS NOT NULL
        THEN RAISE(ABORT, 'category_depth_exceeded')
    END;
    SELECT CASE
        WHEN EXISTS (
            SELECT 1 FROM categories WHERE parent_id = NEW.id AND deleted_at IS NULL
        )
        THEN RAISE(ABORT, 'category_has_active_children')
    END;
    SELECT CASE
        WHEN NEW.deleted_at IS NULL
         AND (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'expense'
         AND NEW.kind <> 'expense'
        THEN RAISE(ABORT, 'category_kind_mismatch')
        WHEN NEW.deleted_at IS NULL
         AND (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'income'
         AND NEW.kind <> 'income'
        THEN RAISE(ABORT, 'category_kind_mismatch')
    END;
END;
"#;

const MIGRATION_0002_SYNC_REPAIR_AND_ROOT_KIND: &str = r#"
ALTER TABLE sync_state ADD COLUMN repair_pull_from_seq INTEGER;

CREATE TRIGGER IF NOT EXISTS trg_categories_update_root_kind
BEFORE UPDATE OF kind ON categories
WHEN NEW.parent_id IS NULL AND NEW.kind <> 'both'
BEGIN
    SELECT CASE
        WHEN EXISTS (
            SELECT 1 FROM categories
            WHERE parent_id = NEW.id
              AND deleted_at IS NULL
              AND kind <> NEW.kind
        )
        THEN RAISE(ABORT, 'category_kind_mismatch')
    END;
END;
"#;

const MIGRATION_0001_INITIAL: &str = r#"
CREATE TABLE accounts (
    id TEXT PRIMARY KEY NOT NULL,
    name TEXT NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 120),
    currency TEXT NOT NULL CHECK(length(currency) = 3 AND currency = upper(currency)),
    opening_balance_minor INTEGER NOT NULL,
    opening_balance_at TEXT NOT NULL,
    archived_at TEXT,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE categories (
    id TEXT PRIMARY KEY NOT NULL,
    parent_id TEXT REFERENCES categories(id),
    name TEXT NOT NULL CHECK(length(trim(name)) BETWEEN 1 AND 120),
    kind TEXT NOT NULL CHECK(kind IN ('expense', 'income', 'both')),
    color TEXT,
    icon TEXT,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    CHECK(parent_id IS NULL OR parent_id <> id)
);

CREATE TABLE transactions (
    id TEXT PRIMARY KEY NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    category_id TEXT REFERENCES categories(id),
    type TEXT NOT NULL CHECK(type IN ('expense', 'income', 'transfer_out', 'transfer_in')),
    amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
    occurred_at TEXT NOT NULL,
    note TEXT,
    tags TEXT NOT NULL DEFAULT '[]',
    transfer_group_id TEXT,
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK(status IN ('confirmed', 'draft')),
    origin TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    CHECK(
        (type IN ('transfer_out', 'transfer_in') AND transfer_group_id IS NOT NULL AND category_id IS NULL)
        OR
        (type IN ('expense', 'income') AND transfer_group_id IS NULL)
    )
);

CREATE INDEX idx_categories_parent ON categories(parent_id);
CREATE INDEX idx_tx_account_occurred ON transactions(account_id, occurred_at DESC);
CREATE INDEX idx_tx_occurred ON transactions(occurred_at DESC, id DESC);
CREATE INDEX idx_tx_category ON transactions(category_id);
CREATE INDEX idx_tx_origin ON transactions(origin);
CREATE INDEX idx_tx_status ON transactions(status);
CREATE INDEX idx_tx_transfer_group ON transactions(transfer_group_id);

-- Strict 2-level category hierarchy triggers
CREATE TRIGGER trg_categories_insert_depth
BEFORE INSERT ON categories
WHEN NEW.parent_id IS NOT NULL
BEGIN
    SELECT CASE
        WHEN (SELECT parent_id FROM categories WHERE id = NEW.parent_id) IS NOT NULL
        THEN RAISE(ABORT, 'category_depth_exceeded')
    END;
    SELECT CASE
        WHEN (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'expense' AND NEW.kind <> 'expense'
        THEN RAISE(ABORT, 'category_kind_mismatch')
        WHEN (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'income' AND NEW.kind <> 'income'
        THEN RAISE(ABORT, 'category_kind_mismatch')
    END;
END;

CREATE TRIGGER trg_categories_update_depth
BEFORE UPDATE ON categories
WHEN NEW.parent_id IS NOT NULL
BEGIN
    SELECT CASE
        WHEN (SELECT parent_id FROM categories WHERE id = NEW.parent_id) IS NOT NULL
        THEN RAISE(ABORT, 'category_depth_exceeded')
    END;
    SELECT CASE
        WHEN EXISTS (
            SELECT 1 FROM categories WHERE parent_id = NEW.id AND deleted_at IS NULL
        )
        THEN RAISE(ABORT, 'category_has_active_children')
    END;
    SELECT CASE
        WHEN (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'expense' AND NEW.kind <> 'expense'
        THEN RAISE(ABORT, 'category_kind_mismatch')
        WHEN (SELECT kind FROM categories WHERE id = NEW.parent_id) = 'income' AND NEW.kind <> 'income'
        THEN RAISE(ABORT, 'category_kind_mismatch')
    END;
END;

-- Immutable Transaction.origin trigger
CREATE TRIGGER trg_transactions_origin_immutable
BEFORE UPDATE ON transactions
WHEN NEW.origin <> OLD.origin
BEGIN
    SELECT RAISE(ABORT, 'origin_immutable');
END;

-- Transactional sync outbox
CREATE TABLE sync_outbox (
    entity_type TEXT NOT NULL CHECK(entity_type IN ('account', 'category', 'transaction')),
    entity_id TEXT NOT NULL,
    queued_updated_at TEXT NOT NULL,
    local_rev INTEGER NOT NULL DEFAULT 1,
    last_error_code TEXT,
    last_error_message TEXT,
    PRIMARY KEY (entity_type, entity_id)
);

-- Sync configuration and cursor state (single row id = 1)
CREATE TABLE sync_state (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    last_synced_seq INTEGER NOT NULL DEFAULT 0,
    device_id TEXT NOT NULL,
    server_url TEXT,
    auth_token TEXT,
    clock_skew_warning INTEGER NOT NULL DEFAULT 0,
    last_clock_skew_ms INTEGER NOT NULL DEFAULT 0,
    last_sync_at TEXT,
    last_sync_error TEXT
);

-- Local UI preferences (theme, language, etc.)
CREATE TABLE app_prefs (
    key TEXT PRIMARY KEY NOT NULL,
    value TEXT NOT NULL
);
"#;

pub fn apply_migrations(
    conn: &mut Connection,
    default_device_id: &str,
) -> Result<(), rusqlite::Error> {
    conn.execute_batch(
        "PRAGMA journal_mode = WAL;
         PRAGMA foreign_keys = ON;
         PRAGMA synchronous = NORMAL;
         PRAGMA busy_timeout = 5000;",
    )?;

    let user_version: i32 = conn.query_row("PRAGMA user_version", [], |r| r.get(0))?;
    if user_version < 1 {
        let tx = conn.transaction()?;
        tx.execute_batch(MIGRATION_0001_INITIAL)?;
        tx.execute(
            "INSERT INTO sync_state (id, last_synced_seq, device_id) VALUES (1, 0, ?1)",
            [default_device_id],
        )?;
        tx.pragma_update(None, "user_version", 1i32)?;
        tx.commit()?;
    }
    if user_version < 2 {
        let tx = conn.transaction()?;
        tx.execute_batch(MIGRATION_0002_SYNC_REPAIR_AND_ROOT_KIND)?;
        tx.pragma_update(None, "user_version", 2i32)?;
        tx.commit()?;
    }
    if user_version < 3 {
        let tx = conn.transaction()?;
        tx.execute_batch(MIGRATION_0003_CATEGORY_TOMBSTONE_ALIGNMENT)?;
        tx.pragma_update(None, "user_version", CURRENT_SCHEMA_VERSION)?;
        tx.commit()?;
    }
    Ok(())
}
