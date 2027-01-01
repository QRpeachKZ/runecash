"""Convert category trigger to deferrable tombstone-aware constraint trigger and add transfer pair trigger."""

from __future__ import annotations

from alembic import op

revision = "0002_deferrable_triggers"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_categories_invariants ON categories")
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

                -- Reject cycles of any length (even across soft-deleted tombstones) so full
                -- snapshots remain acyclic and restorable into an empty database.
                DECLARE
                    cur_parent UUID := parent_rec.parent_id;
                    hops INT := 0;
                BEGIN
                    WHILE cur_parent IS NOT NULL LOOP
                        IF cur_parent = NEW.id THEN
                            RAISE EXCEPTION 'category_self_parent: category hierarchy cannot contain a cycle'
                                USING ERRCODE = '23514';
                        END IF;
                        hops := hops + 1;
                        IF hops > 64 THEN
                            RAISE EXCEPTION 'category_depth_exceeded: category hierarchy chain too deep'
                                USING ERRCODE = '23514';
                        END IF;
                        SELECT parent_id INTO cur_parent FROM categories WHERE id = cur_parent;
                    END LOOP;
                END;

                -- Soft-deleted tombstones retain parent_id != id and FK existence,
                -- but skip active-tree depth and kind checks so restoring snapshots
                -- after a parent was narrowed or reparented never fails.
                IF NEW.deleted_at IS NULL AND parent_rec.parent_id IS NOT NULL THEN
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

                IF NEW.deleted_at IS NULL AND parent_rec.kind <> 'both' AND NEW.kind <> parent_rec.kind THEN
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
            RETURN NULL;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER trg_transactions_transfer_invariants
        AFTER INSERT OR UPDATE ON transactions
        DEFERRABLE INITIALLY IMMEDIATE
        FOR EACH ROW
        EXECUTE FUNCTION enforce_transaction_transfer_invariants()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_transactions_transfer_invariants ON transactions")
    op.execute("DROP FUNCTION IF EXISTS enforce_transaction_transfer_invariants()")

    op.execute("DROP TRIGGER IF EXISTS trg_categories_invariants ON categories")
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

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_categories_invariants
        BEFORE INSERT OR UPDATE ON categories
        FOR EACH ROW
        EXECUTE FUNCTION enforce_category_invariants()
        """
    )
