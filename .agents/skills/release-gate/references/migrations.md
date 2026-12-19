# Migrations — PostgreSQL server and SQLite mobile

RuneCash has two databases with separate migration lifecycles and shared domain invariants:
- **`server/`**: PostgreSQL via `runecash-db` in Docker Compose. `DESIGN.md` § 8 says `runecash-api` auto-runs migrations at start; verify the exact mechanism when chosen in M0 (`docs/decisions.md` OQ-1) and record it in `docs/architecture.md`/`docs/release.md`.
- **`mobile/`**: SQLite in WAL mode on the phone, created/upgraded locally. Migrations must preserve existing local data and keep the ability to export/import `runecash_snapshot.json`.

**Never rely on a push to apply migrations, or on it not to.** Make the deploy path explicit and observed.

## Server PostgreSQL — rules

- **Every schema change is a migration file** with monotonic number/timestamp agreed/reserved in the brief if parallel builders exist (`delegation/references/parallel-tracks.md`). No hand-editing an applied migration; no direct production DDL from an agent/MCP tool/manual ad-hoc command; no agent direct DB access (single write point is `runecash-api`).
- **Name the production target explicitly on every production command.** Load the production connection secret/operator variable into the one command using it, never commit it, never echo it in logs/output, never link a DB client to an implicit default project/host. Refuse commands with no target; never default to production.
- **Before a deploying push or promotion, read the migration ledger/schema/dry-run** for the database the new code will read. List pending migrations. Nothing must be applied by surprise between approval and owner go.
- **Owner go required for production migrations and any irreversible data change.** Agents may prepare commands/steps/evidence; the owner (or an approved release procedure after explicit go) executes/approves. Take/verify a production backup before applying migrations or restarting containers that may auto-migrate.
- **Order vs code:** apply migrations after go and before promoting/restarting new code; then read ledger/schema again. If API auto-runs migrations at container start, make the update procedure take a verified backup and confirm the exact pending migration set before starting new containers; ensure it is not an unreviewed surprise. If a migration drops/renames something old code calls, name the window (old code failing between migration and new build) in go/no-go once there are real users/data. Prefer expand/contract: add new, deploy code reading both/backfilling, drop old only after new build is live and old code/data path is no longer needed.
- **Forward-only in production. Rollback is a reviewed corrective migration**, not restoring a dump unless the owner explicitly decides data loss is acceptable and approves a restore drill/backup restore. App rollback uses the previous image/commit only once it is known to run against current schema (expand/contract makes this possible); otherwise rollback plan includes forward fix or approved restore.
- **Migrations run end-to-end in integration tests against the real PostgreSQL schema** with representative pre-existing rows when altering data; applying a migration proves syntax, not that its body/backfill works. Test constraints (2-level category depth, positive integer amounts, UUID format, FKs, unique ids) and `server_seq`/`audit_log` behavior after schema change. Test upgrade from previous released schema on a realistic dataset as well as from zero where relevant.
- **Backups:** DESIGN.md § 8 requires automatic `pg_dump` rotation (14 daily + 4 weekly) on VPS; verify backup exists before destructive migrations and record restore drill cadence (`go-live.md`). A backup claim without evidence is a claim.
- **Record applied migration(s), target, evidence/exit code, before/after schema version, window and backup in the release history/coverage map.** A production migration not recorded is incomplete.

## Server PostgreSQL — verification after deployment

- `/api/v1/health` reports status, **schema version**, `server_time`; schema version matches expected after migration and build.
- Probe a DB-backed path through an unguessable id that cannot exist (e.g. well-formed unknown UUIDv7 transaction/account returns product's own 404, proved through API→DB query) to confirm code and schema meet. If the probe fails, record failure and cause before further production write; fix via normal reviewed flow, never as part of the probe.
- Check `runecash-api` container is healthy and its image/commit matches release; check `runecash-db` data volume intact; check `runecash-mcp-*` instances healthy/current and using token registry/origin config.
- If `reverse-proxy`/TLS/route allowlist changed, verify externally only health and sync routes exposed, agent APIs/MCP/internal DB not public. An automatic migration at API start that fails should fail health/startup loudly (fail-fast), not silently serve old/mismatched schema.

## Mobile SQLite — rules

- **Every schema change is a migration file in `runecash-store`** executed inside a transaction with version tracking; no destructive drop of owner data on upgrade. Existing rows (accounts, categories, transactions, soft-deleted tombstones, outbox, sync_state) must survive/transform correctly.
- **Migrations are safe on a populated previous released database.** Test: create a DB with previous schema + realistic data (multiple currencies, 2-level categories, drafts, confirmations, deleted rows/tombstones, pending outbox, last synced cursor, notes with emoji/tags), run the upgrade, assert data/invariants/reports preserved and outbox intact. Add a fresh-install test from zero as well.
- **Keep offline-first and idempotency:** upgrading must not drop `sync_outbox`/`sync_state` or reset `last_synced_seq` silently (would cause re-push/duplicates or skipped pulls); UUIDv7 ids preserved; `origin` immutable, timestamps normalized.
- **Snapshot compatibility:** after migration, export/import `runecash_snapshot.json` round-trips and still matches `contracts/snapshot-v1.md`; if snapshot schema changes, it requires a new contract/version and migration path for existing snapshots (owner decision), not silent break.
- **Rollback on a phone is hard:** users may not reinstall cleanly. Design additive/compatible migrations where possible; if an upgrade fails, it must fail before committing partial changes (transaction), show a clear error, and keep old DB intact; document recovery via snapshot export/backup. Never treat "reinstall" as normal migration rollback for owner data.
- **Test on headless Rune scenario** with a pre-upgrade fixture DB if UI/reports depend on migrated data; verify Feed/Reports/Accounts show correct preserved data and drafts/origin badges.
- **Record mobile migration test evidence** (fixture schema/data, command, exit code, counts) in coverage map/release. Production owner phone update instructions include backup/export recommendation when data-loss risk exists.

## Shared domain invariants in migrations

Any schema change must preserve the invariants enumerated in `AGENTS.md` § 2 / `DESIGN.md`:
- UUIDv7 ids; `Transaction.id` unique/idempotency key;
- `amount_minor` positive integer (no float columns/rounding; CHECK/constraint where possible);
- categories strictly 2 levels (`parent_id` only references root; root with active children cannot become child; enforce in DB constraints/triggers and domain validation where possible);
- each account one ISO-4217 currency; reports grouping per currency; no cross-currency totals stored/summed;
- timestamps UTC RFC 3339 millisecond precision (explicit type format in SQLite text / PostgreSQL timestamptz or agreed representation);
- `origin` open normalized lowercase string bounded length, immutable on transaction after insert; `migration`/`mobile`/`agent:<name>` values; API token registry enforces `(origin, permissions)`;
- `status` confirmed default, draft explicit; drafts excluded from confirmed balance; `audit_log` immutable append-only, includes `before`/`after`, `actor`, `action` (`create`,`update`,`delete`,`conflict_superseded`), `created_at`;
- `server_seq` global monotonic across accounts/categories/transactions (PostgreSQL only) automatically updated on insert/update; soft delete `deleted_at` tombstone synced;
- transfer pair `transfer_out`+`transfer_in` with shared `transfer_group_id` (supports across currencies), atomic creation.

A migration that weakens/drops an invariant without an explicit decision in `docs/decisions.md` is a blocker; add tests asserting the constraint rejects violating rows after migration.
