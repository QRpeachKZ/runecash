# RuneCash Frozen Contract — Canonical Snapshot v1 (`runecash_snapshot.json`)

**Status:** Frozen (M0) · **Schema Version:** `1` · **Applies to:** `mobile/` (`runecash-domain`, `runecash-store`), `server/runecash_api` (CLI import/export), `tools/mk_to_runecash` (Track C), and `PROTOTYPE.html` export compatibility.

---

## 1. Purpose

`runecash_snapshot.json` is the portable, self-contained JSON representation of a complete RuneCash dataset. It is used for:
1. Local manual backups and restores directly on the mobile device (no VPS required).
2. One-time historical data migration from MISA Money Keeper via `tools/mk_to_runecash` (Track C).
3. Local CLI import/export inside the `runecash-api` container on VPS (never exposed over public HTTP).

---

## 2. Top-Level JSON Schema

```json
{
  "schema_version": 1,
  "exported_at": "2026-12-19T12:00:00.000Z",
  "source": "runecash_mobile",
  "accounts": [ /* Account[] */ ],
  "categories": [ /* Category[] */ ],
  "transactions": [ /* Transaction[] */ ]
}
```

| Field | Type | Required | Description |
|---|---|---|---|
| `schema_version` | `integer` | REQUIRED | Must equal `1`. Importers MUST reject unknown or missing versions (`unsupported_schema_version`). |
| `exported_at` | `string` | REQUIRED | UTC RFC 3339 ms timestamp when the snapshot was generated. |
| `source` | `string` | OPTIONAL | Informational producer tag (e.g. `"runecash_mobile"`, `"runecash_api_cli"`, `"mk_to_runecash"`, `"runecash_prototype"`). Ignored for domain validation. |
| `accounts` | `array<Account>` | REQUIRED | List of `Account` objects matching `contracts/domain-rules.md` § 2.1. |
| `categories` | `array<Category>` | REQUIRED | List of `Category` objects matching `contracts/domain-rules.md` § 2.2. |
| `transactions` | `array<Transaction>` | REQUIRED | List of `Transaction` objects matching `contracts/domain-rules.md` § 2.3. |

### Compatibility with `PROTOTYPE.html`
- `PROTOTYPE.html`'s `Export runecash_snapshot.json` emits `schema_version: 1`, `exported_at`, `source: "runecash_prototype"`, and the exact field names for `accounts`, `categories`, and `transactions` defined in `contracts/domain-rules.md`.
- Importers MUST accept snapshots both with and without the optional `source` field, and MUST ignore unknown additive top-level metadata fields only if explicitly allowed; unknown/missing required entity fields MUST be rejected.

---

## 3. Deterministic Export Rules

Exporters (`runecash-store`, `runecash_api` CLI, `mk_to_runecash`) MUST produce deterministic output so round-trip diffs are stable:
1. `accounts` sorted by `id ASC`.
2. `categories` sorted by `(parent_id IS NOT NULL ASC, parent_id ASC, id ASC)` (all Level-1 roots before Level-2 children).
3. `transactions` sorted by `(occurred_at ASC, id ASC)`.
4. Every entity's `tags` array sorted lexicographically (`ASC`) with no duplicates.
5. Soft-deleted tombstones (`deleted_at != null`) MAY be included in full-state backups (default on sync-participating stores) so restoring a backup preserves tombstones; migration snapshots contain only active records (`deleted_at = null`).

---

## 4. Deterministic Import Rules

Importers (mobile app SQLite and server PostgreSQL CLI) MUST apply a snapshot inside a **single atomic database transaction**:

### 4.1 Strict Pre-Commit Validation
Validate the entire payload before committing; any single violation aborts the whole import with a clear diagnostic referencing the offending array, index, entity `id`, and error code:
1. `schema_version === 1` and `exported_at` is valid UTC RFC 3339 ms.
2. No duplicate `id` within `accounts`, within `categories`, or within `transactions`.
3. Every entity satisfies all invariants in `contracts/domain-rules.md` (valid UUIDv7, ISO-4217 currency, `amount_minor > 0`, 2-level categories, valid `origin`, UTC RFC 3339 ms timestamps).
4. Referential integrity:
   - Every `Category.parent_id` (when non-null) resolves to a Level-1 root category present in the snapshot or already in the target store.
   - Every `Transaction.account_id` resolves to an account in the snapshot or target store.
   - Every `Transaction.category_id` (when non-null) resolves to a category in the snapshot or target store.
5. Transfer pair integrity:
   - Every `transfer_group_id` present in the snapshot MUST link at most one `transfer_out` and one `transfer_in` on distinct accounts (`category_id == null`). For migration snapshots, every `transfer_group_id` MUST form a complete pair (`transfer_out` + `transfer_in`).

### 4.2 Topological Upsert & UUIDv7 Idempotency
Apply entities in strict topological order:
1. `accounts`
2. root `categories` (`parent_id == null`)
3. child `categories` (`parent_id != null`)
4. `transactions`

For each entity:
- **Absent in store:** insert. (On mobile, enqueue in `sync_outbox`; on server CLI, assign `server_seq` and write `audit_log` with `actor = "cli_import"`, `action = "create"`.)
- **Present with identical canonical state:** `noop` (do not bump `server_seq`, do not duplicate, do not enqueue outbox). Re-importing the exact same snapshot is 100% idempotent.
- **Present with differing state:**
  - If `Transaction.origin` differs → **abort import** (`origin_immutable`).
  - Otherwise resolve by LWW (`updated_at`): newer wins; on server, preserve losing version in `audit_log` (`action = "conflict_superseded"`, `actor = "cli_import"`).

---

## 5. Track C (`tools/mk_to_runecash`) Migration Rules (`origin = "migration"`)

When converting MISA Money Keeper `.xlsx` exports into `runecash_snapshot.json`:
1. **`origin` binding:** Every migrated transaction MUST have `origin = "migration"` and `status = "confirmed"`.
2. **Exact decimal arithmetic:** Parse all sheet balances and transaction amounts with exact decimal arithmetic (`Decimal`), converting to integer minor units (`amount_minor > 0` for transactions, signed `opening_balance_minor` for accounts). Floating-point conversion is forbidden.
3. **Sheet balance chain verification:** For every worksheet (account), verify `Opening balance + sum(income, transfer_in) - sum(expense, transfer_out) == Closing balance` (exact minor-unit match). On any mismatch, abort immediately with the sheet name and row number; never emit a partial or unverified snapshot.
4. **Timezone conversion:** Convert Money Keeper's local `M/D/YYYY` + `HH:MM` timestamps to UTC RFC 3339 ms using an explicitly supplied IANA timezone CLI argument (e.g. `--tz Asia/Almaty` or `--tz Europe/Moscow`); never guess the host's local timezone implicitly.
5. **Deterministic UUIDv7 & categories:** Generate valid RFC 9562 UUIDv7 IDs for accounts, categories, and transactions; map raw `(Parent Category, Category)` pairs strictly through the user-approved 2-level category map (abort on any unmapped pair).
6. **Metadata:** Set `source = "mk_to_runecash"`, `schema_version = 1`, and `deleted_at = null` on all emitted entities.
