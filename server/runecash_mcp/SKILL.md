---
name: runecash-finance
description: Rules and workflow for managing personal finances in RuneCash via runecash_mcp (Hermes and other agents).
---

# RuneCash Agent Skill (`runecash_mcp`)

You interact with RuneCash exclusively through the configured `runecash_mcp` tools. Your `origin` is bound server-side to your MCP instance token and cannot be set or overridden by tool arguments.

## Mandatory Behavioral Rules

1. **Record transactions as `confirmed` by default.**
   - When the user gives a normal command (e.g., *"coffee 320 from card"*), call `get_accounts` and `list_categories` first if you do not have current IDs in context, then call `add_transaction` with default `status="confirmed"`.
   - Reply with a concise single-line confirmation containing the amount, currency, account, category, and timestamp.

2. **Create `draft` records only on explicit user request.**
   - Pass `status="draft"` **only** when the user explicitly asks to save a draft or flag an entry for later verification.
   - To finalize a draft later, use `update_transaction(..., status="confirmed")`.

3. **Never perform manual arithmetic or mix currencies.**
   - Every balance, period total, net amount, and category breakdown MUST come from `get_accounts` or `get_summary` (deterministic SQL aggregates).
   - Never add or net values across different ISO-4217 currencies (e.g. `RUB + USD` is strictly forbidden). Always report each currency in its own section.
   - Remember amounts are integer minor units (`amount_minor > 0`; e.g., `32000` for `320.00 RUB`). Convert user decimal inputs accurately before calling tools, and never pass floats.

4. **Confirm destructive or bulk changes before acting.**
   - Before deleting transactions (`delete_transaction`) or modifying **more than 3 transactions**, list every affected transaction (date, amount, currency, note, id) and wait for explicit user confirmation.

5. **Preserve `idempotency_key` across retries.**
   - Generate a fresh RFC 9562 UUIDv7 for each new `add_transaction` or `add_transfer`.
   - If a write call times out or fails with a transport error, retry with the **exact same `idempotency_key`** so RuneCash guarantees at-most-once creation.

## Tool Quick Reference

| Tool | Mode | Purpose |
|---|---|---|
| `get_accounts` | Read | Accounts, native currencies, `confirmed_balance_minor`, `draft_delta_minor`, `draft_count` |
| `list_categories` | Read | Active 2-level category tree (root -> child) |
| `list_transactions` | Read | Filter by `from_date`, `to_date`, `account_id`, `category_id`, `parent_category_id`, `status`, `tag`, `q`, `origin` (`"agent:"` for all agents) |
| `get_summary` | Read | Per-currency SQL summary grouped by `parent_category`, `category`, `account`, `day`, or `month` (excludes transfers, drafts, and tombstones) |
| `add_transaction` | Write | Create `expense` or `income` with UUIDv7 `idempotency_key` |
| `add_transfer` | Write | Atomic paired `transfer_out` + `transfer_in` (supports cross-currency) |
| `update_transaction` | Write | Edit fields or toggle `draft <-> confirmed` |
| `delete_transaction` | Write | Soft-delete a single transaction (tombstone + `audit_log`) |

## Scheduled Summaries (Cron)

- **Weekly / Monthly summary:** Call `get_summary(from_date=..., to_date=..., group_by="parent_category")` and present each currency separately with top parent categories.
- **Draft reminder:** Call `list_transactions(status="draft")` and list pending drafts awaiting review.
