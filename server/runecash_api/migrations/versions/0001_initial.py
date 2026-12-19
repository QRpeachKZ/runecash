"""Initial RuneCash schema with strict domain constraints and triggers."""

from __future__ import annotations

from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SEQUENCE runecash_server_seq START 1 INCREMENT 1")

    op.execute(
        """
        CREATE TABLE accounts (
            id UUID PRIMARY KEY,
            name TEXT NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 120),
            currency CHAR(3) NOT NULL CONSTRAINT ck_accounts_currency CHECK (currency ~ '^[A-Z]{3}$'),
            opening_balance_minor BIGINT NOT NULL,
            opening_balance_at TIMESTAMPTZ NOT NULL,
            archived_at TIMESTAMPTZ,
            updated_at TIMESTAMPTZ NOT NULL,
            deleted_at TIMESTAMPTZ,
            server_seq BIGINT NOT NULL UNIQUE
        )
        """
    )

    op.execute(
        """
        CREATE TABLE categories (
            id UUID PRIMARY KEY,
            parent_id UUID REFERENCES categories(id),
            name TEXT NOT NULL CHECK (char_length(btrim(name)) BETWEEN 1 AND 120),
            kind TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'both')),
            color TEXT CHECK (color IS NULL OR char_length(color) <= 32),
            icon TEXT CHECK (icon IS NULL OR char_length(icon) <= 64),
            updated_at TIMESTAMPTZ NOT NULL,
            deleted_at TIMESTAMPTZ,
            server_seq BIGINT NOT NULL UNIQUE,
            CONSTRAINT ck_categories_no_self_parent CHECK (parent_id IS NULL OR parent_id <> id)
        )
        """
    )
    op.execute("CREATE INDEX idx_categories_parent_id ON categories (parent_id)")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_category_invariants()
        RETURNS TRIGGER AS $$
        DECLARE
            parent_rec RECORD;
        BEGIN
            IF NEW.parent_id IS NOT NULL THEN
                IF NEW.parent_id = NEW.id THEN
                    RAISE EXCEPTION 'category_self_parent: category cannot be its own parent'
                        USING ERRCODE = '23514';
                END IF;

                SELECT id, parent_id, kind INTO parent_rec
                FROM categories
                WHERE id = NEW.parent_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'foreign_key_missing: parent category does not exist'
                        USING ERRCODE = '23503';
                END IF;

                IF parent_rec.parent_id IS NOT NULL THEN
                    RAISE EXCEPTION 'category_depth_exceeded: categories cannot exceed depth 2'
                        USING ERRCODE = '23514';
                END IF;

                IF TG_OP = 'UPDATE' AND OLD.parent_id IS NULL THEN
                    IF EXISTS (
                        SELECT 1 FROM categories
                        WHERE parent_id = NEW.id AND deleted_at IS NULL
                    ) THEN
                        RAISE EXCEPTION
                            'category_has_active_children: root with active children cannot move to L2'
                            USING ERRCODE = '23514';
                    END IF;
                END IF;

                IF parent_rec.kind <> 'both' AND NEW.kind <> parent_rec.kind THEN
                    RAISE EXCEPTION 'category_kind_mismatch: child kind conflicts with parent kind'
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            IF TG_OP = 'UPDATE' AND NEW.parent_id IS NULL
               AND NEW.kind <> 'both' AND NEW.kind IS DISTINCT FROM OLD.kind THEN
                IF EXISTS (
                    SELECT 1 FROM categories
                    WHERE parent_id = NEW.id AND deleted_at IS NULL AND kind <> NEW.kind
                ) THEN
                    RAISE EXCEPTION 'category_kind_mismatch: parent kind conflicts with active children'
                        USING ERRCODE = '23514';
                END IF;
            END IF;

            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_categories_invariants
        AFTER INSERT OR UPDATE ON categories
        DEFERRABLE INITIALLY IMMEDIATE
        FOR EACH ROW
        EXECUTE FUNCTION enforce_category_invariants()
        """
    )

    op.execute(
        """
        CREATE TABLE transactions (
            id UUID PRIMARY KEY,
            account_id UUID NOT NULL REFERENCES accounts(id),
            category_id UUID REFERENCES categories(id),
            type TEXT NOT NULL CHECK (type IN ('expense', 'income', 'transfer_out', 'transfer_in')),
            amount_minor BIGINT NOT NULL CONSTRAINT ck_transactions_amount_minor CHECK (amount_minor > 0),
            occurred_at TIMESTAMPTZ NOT NULL,
            note TEXT CHECK (note IS NULL OR char_length(note) <= 2000),
            tags TEXT[] NOT NULL DEFAULT '{}'::TEXT[] CHECK (COALESCE(array_length(tags, 1), 0) <= 32),
            transfer_group_id UUID,
            status TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'draft')),
            origin TEXT NOT NULL CONSTRAINT ck_transactions_origin
                CHECK (origin ~ '^(mobile|migration|agent:[a-z0-9][a-z0-9_-]{0,47})$'),
            updated_at TIMESTAMPTZ NOT NULL,
            deleted_at TIMESTAMPTZ,
            server_seq BIGINT NOT NULL UNIQUE,
            CONSTRAINT ck_transactions_transfer_rules CHECK (
                (
                    type IN ('transfer_out', 'transfer_in')
                    AND transfer_group_id IS NOT NULL
                    AND category_id IS NULL
                )
                OR
                (type IN ('expense', 'income') AND transfer_group_id IS NULL)
            )
        )
        """
    )
    op.execute("CREATE INDEX idx_transactions_account_id ON transactions (account_id)")
    op.execute("CREATE INDEX idx_transactions_category_id ON transactions (category_id)")
    op.execute("CREATE INDEX idx_transactions_occurred_at ON transactions (occurred_at DESC, id DESC)")
    op.execute(
        "CREATE INDEX idx_transactions_transfer_group_id ON transactions (transfer_group_id) "
        "WHERE transfer_group_id IS NOT NULL"
    )
    op.execute("CREATE INDEX idx_transactions_origin ON transactions (origin)")
    op.execute("CREATE INDEX idx_transactions_tags_gin ON transactions USING GIN (tags)")

    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_transaction_origin_immutable()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.origin IS DISTINCT FROM OLD.origin THEN
                RAISE EXCEPTION 'origin_immutable: transaction origin cannot be modified after creation'
                    USING ERRCODE = '23514';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_transactions_origin_immutable
        BEFORE UPDATE ON transactions
        FOR EACH ROW
        EXECUTE FUNCTION enforce_transaction_origin_immutable()
        """
    )

    # Enforce transfer pair-level invariants per transfer_group_id:
    # at most one transfer_out leg, at most one transfer_in leg, and distinct accounts.
    # Cross-batch pair completeness (a lone transfer leg awaiting its counterpart in a
    # later sync batch) remains a documented client-side responsibility.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_transaction_transfer_invariants()
        RETURNS TRIGGER AS $$
        BEGIN
            IF NEW.transfer_group_id IS NOT NULL THEN
                IF EXISTS (
                    SELECT 1 FROM transactions
                    WHERE transfer_group_id = NEW.transfer_group_id
                      AND id <> NEW.id
                      AND type = NEW.type
                ) THEN
                    RAISE EXCEPTION 'invalid_transfer: transfer_group_id already has a % leg', NEW.type
                        USING ERRCODE = '23514';
                END IF;

                IF EXISTS (
                    SELECT 1 FROM transactions
                    WHERE transfer_group_id = NEW.transfer_group_id
                      AND id <> NEW.id
                      AND account_id = NEW.account_id
                ) THEN
                    RAISE EXCEPTION 'invalid_transfer: transfer legs must use distinct accounts'
                        USING ERRCODE = '23514';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_transactions_transfer_invariants
        BEFORE INSERT OR UPDATE ON transactions
        FOR EACH ROW
        EXECUTE FUNCTION enforce_transaction_transfer_invariants()
        """
    )

    op.execute(
        """
        CREATE TABLE audit_log (
            id UUID PRIMARY KEY,
            entity_type TEXT NOT NULL CHECK (entity_type IN ('account', 'category', 'transaction')),
            entity_id UUID NOT NULL,
            action TEXT NOT NULL CHECK (action IN ('create', 'update', 'delete', 'conflict_superseded')),
            actor TEXT NOT NULL CHECK (char_length(btrim(actor)) >= 1),
            before JSONB,
            after JSONB,
            metadata JSONB,
            created_at TIMESTAMPTZ NOT NULL
        )
        """
    )
    op.execute(
        "CREATE INDEX idx_audit_log_entity ON audit_log (entity_type, entity_id, created_at DESC)"
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION enforce_audit_log_append_only()
        RETURNS TRIGGER AS $$
        BEGIN
            RAISE EXCEPTION 'audit_log is strictly append-only'
                USING ERRCODE = '42501';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_log_append_only
        BEFORE UPDATE OR DELETE ON audit_log
        FOR EACH ROW
        EXECUTE FUNCTION enforce_audit_log_append_only()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_log_append_only ON audit_log")
    op.execute("DROP FUNCTION IF EXISTS enforce_audit_log_append_only()")
    op.execute("DROP TABLE IF EXISTS audit_log")

    op.execute("DROP TRIGGER IF EXISTS trg_transactions_transfer_invariants ON transactions")
    op.execute("DROP FUNCTION IF EXISTS enforce_transaction_transfer_invariants()")
    op.execute("DROP TRIGGER IF EXISTS trg_transactions_origin_immutable ON transactions")
    op.execute("DROP FUNCTION IF EXISTS enforce_transaction_origin_immutable()")
    op.execute("DROP TABLE IF EXISTS transactions")

    op.execute("DROP TRIGGER IF EXISTS trg_categories_invariants ON categories")
    op.execute("DROP FUNCTION IF EXISTS enforce_category_invariants()")
    op.execute("DROP TABLE IF EXISTS categories")

    op.execute("DROP TABLE IF EXISTS accounts")
    op.execute("DROP SEQUENCE IF EXISTS runecash_server_seq")
