---
name: shipping-artifacts
description: "Documenting an AI-built app for handoff, review or audit: the docs that make RuneCash reviewable (architecture, flows, permissions, variables, coverage)."
---

# Shipping Artifacts: the docs that make AI-built code reviewable

## Purpose

**Keep a durable record of intent so the code can be reviewed.** Record what RuneCash should do, who may do what, where secrets live and which rules are actually verified. Without that record, neither a human nor an auditing agent can tell whether code is safe to ship. This skill defines the small document set that restores reviewability.

**Write the intended-state record for humans and the next coding agent.** Every later audit compares code against these docs. A security or performance review is only as good as the intent it can compare against. Code and Git remain truth about current behavior (AGENTS.md § 3); these docs record intended rules, boundaries and reviewed state.

## Locations and names: the repo's setup wins

**Treat this skill's locations and formats as defaults.** Before writing any system doc, coverage map or audit report, look for:

1. `AGENTS.md` and the docs it points to — it names `docs/`, `PLAN.md`, `contracts/` and how decisions are recorded.
2. Existing `docs/` files or equivalents (`ARCHITECTURE.md`, `docs/security.md`, `docs/env.md`). Match on coverage, not name.
3. Existing test-coverage map (for example `docs/test-coverage.md`). A testing-method doc describing how the repo tests is not the coverage map.
4. Where the repo keeps audit/review output.

- **Follow what you find.** Use existing equivalents rather than creating parallel files, and keep the repo's naming/date conventions. Required contents stay the same.
- **Defaults where the repo has none:** core docs in `docs/` (`architecture.md`, `flows.md`, `permissions.md`, `variables.md`), coverage map `docs/test-coverage.md`, reports under `reports/<name>_<timestamp>.md` (gitignored if large). Add no "updated date" line: file history is the source of truth.
- **Say which you did.** Name every location/file written and whether each follows repo setup or a default.
- **Never create a file whose name differs from an existing one only in letter case.** Check case-insensitively first.
- **Skip inapplicable conditional docs and say so in one line** in `architecture.md` (for example "No email — no `emails.md`." / "No SEO — no `seo.md`."). Never invent content.

**Describe the current state honestly, without being paranoid.** The job is an accurate map, not a clean bill of health. Keep docs short, table-and-bullet heavy, free of generic theory. Docs say what is built now; stage changes belong in the plan or decision log.

## Core documents

### `docs/architecture.md`

Describe what RuneCash is and how it hangs together:

- product overview and key assumptions (Local-First, single owner + technical actors);
- tech stack and tracks: `mobile/` (Rust: `runecash-domain`, `runecash-store` SQLite WAL, `runecash-sync`, `runecash-app` Rune UI); `server/` (FastAPI `runecash_api`, `runecash_mcp`, PostgreSQL, Docker Compose, reverse-proxy); `tools/mk_to_runecash`; `contracts/`;
- how authentication and identity flow end to end: `RUNECASH_MOBILE_TOKEN` + `X-Device-Id` for sync; agent tokens bound to `(origin, permissions)`; MCP instance `origin` fail-fast config; `origin` not a tool argument; `AuditLog.actor`;
- trust boundaries: public internet → `reverse-proxy` → internal `runecash_internal` → `runecash-api`/`runecash-db`/`runecash-mcp-*`; phone ↔ TLS sync; agent ↔ MCP ↔ API ↔ DB; secrets in `.env` on VPS outside Git;
- `server_seq`, sync push/pull, LWW and `conflict_superseded`, snapshot import/export CLI (local container only, not HTTP);
- a short Known risks / assumptions list, each backed by where it appears in code, not a generic checklist;
- Related Documents index of every other doc produced.

This is the reviewer's root document; cross-reference everything else from here.

### `docs/flows.md`

Document journeys where permissions and side effects are exercised. Include only flows that touch security, data integrity, external side effects, money, privacy or operational safety:

- each load-bearing flow as actor + precondition + success outcome;
- step-by-step sequence across app/UI → sync/API → DB/jobs/agents/MCP/reverse-proxy;
- the authorization check at each protected step: which token/origin/permission, on which resource, expected deny case;
- trust-boundary crossings: internet→reverse-proxy, phone→server, agent→MCP→API, container→DB, CLI→DB, proxy→API;
- state changes and side effects: `server_seq`, `audit_log`, sync changes, soft-delete tombstones, backups, agent writes.

Expected RuneCash flows (once implemented): mobile sync push/pull; agent record create/update/delete through MCP with `origin` from token; `read_only` refusal at schema boundary; transfer creation; snapshot import CLI; token revocation.

### `docs/permissions.md`

Document who may do what and where each permission is enforced:

- actors and credentials: mobile client (device token + `X-Device-Id`), agent instances (token bound to `(origin, permissions)`), MCP instance config (`origin`, token, `read_only`/`read_write`), CLI snapshot operator (local container access), unauthenticated public (only `/api/v1/health` and `/api/v1/sync/*` via reverse-proxy);
- where scope/origin is derived: token in API registry, never from request body or MCP tool argument;
- resource × operation × actor matrix (including `origin` prefix filter `agent:` and immutable `Transaction.origin`);
- enforcement points: reverse-proxy route allowlist; API token lookup (constant-time comparison); DB constraints; MCP schema omits write tools in `read_only`; default `status = confirmed`, `draft` only explicit;
- which invariants are DB constraints vs code-enforced checks (2-level categories, `amount_minor > 0`, UUIDv7, soft delete, per-currency reports);
- what is out of scope: multi-user roles, workspace tenancy, payment flows.

### `docs/variables.md`

Map configuration and secrets to risks and rotation:

- table of Name · used-by · scope (mobile/server/MCP/VPS) · source · rotation · risk;
- explicit confirmation that no secret is bundled client-side or committed; `.env` lives outside Git on VPS; generated secrets are generated rather than left empty;
- a pre-go-live checklist (which values must exist before `docker compose up`, which are safe defaults, how to rotate a leaked token/secret).

### `docs/test-coverage.md`

Distinguish rules checked today, proposed tests and rules checked by nothing. Keep three clearly separated sections so the map cannot read falsely green:

- **Existing coverage** — tests in the repo today, each tied to the rule it pins; reality, not a wish-list. Include harness/run placement (`just gate`, outside gate, manual).
- **Proposed tests** — recommended cases not yet written, marked by type: unit · integration (SQLite/PostgreSQL) · contract/scenario · headless Rune scenario/visual · two-halves sync · smoke · manual.
- **Gaps** — documented rules with no verification, ranked by exposure.

Give every coverage row: use-case → rule → expected behavior (including deny/negative case) → evidence source (doc + code/test path) → status. Note which checks `just gate` requires and what runs outside it. This map is produced/updated by the gate runner with `test-harness` conventions; use `document-app` for the other core docs.

## Conditional documents (include only when the capability exists)

### `docs/automation.md`

**Include when the app embeds AI agents, MCP tool servers, tool-calling, webhooks or external automation** — RuneCash has `runecash_mcp` and Hermes agents. For every automation or agent, capture:

- trigger, owner, and whether it runs automatically or only after approval (for example cron summaries in Hermes);
- inputs it may read and the exact tools/APIs it may call; the tool surface is itself a hard guardrail (`read_only` has no write tools);
- `origin` configuration and token binding: where `origin` is set (instance config, fail-fast), how it maps to API token registry `(origin, permissions)`, and why it is not a tool parameter;
- where steering lives (the agent's `SKILL.md`/prompt) vs. non-prompt hard guardrails (code, token, schema, DB constraints);
- output contract back to the app: schema, validation, failure handling, idempotency key on writes;
- app-owned side effects vs. agent-owned suggestions; default `status = confirmed`, `draft` only explicit;
- controls: confirmation gates for risky actions (delete/mass change > 3 rows), audit log, rate limits/retries, kill switch/token revocation, prohibition on LLM arithmetic (only deterministic SQL aggregates).

This is the highest-risk surface; keep each agent's card aligned with its code in the same change as any tool/prompt/limit change.

### `docs/cron.md`

**Include only if scheduled or background jobs exist** (for example Hermes weekly/monthly summaries, draft reminders, subscription audit). Capture:

- inventory table: job → schedule → function → secrets → limits → retry;
- how each job stays idempotent;
- how internal calls authenticate (token bound to origin/permissions) and are audited;
- where to see last runs and failures.

### `docs/emails.md` and `docs/seo.md`

**Usually not applicable to RuneCash.** Include `emails.md` only if the app ever sends automated email; include `seo.md` only if a public, indexable bot-facing web surface exists. Otherwise write one line in `architecture.md` noting absence.

## How you can tell it worked

A reviewer who has never seen the code can answer from the docs alone who may do what, where each secret lives, how `origin`/permissions are enforced and what is tested. Each doc agrees with the code.

## Notes

- **Index every produced document** under "Related Documents" in `architecture.md`, or in the repo's existing docs index.
- **Keep examples and finished templates out of these system docs.** They describe this system, not the general method.
- **Keep agent operating context separate.** `AGENTS.md` contains instructions derived from these docs; it is not a system doc. Update both when a boundary changes.
- **Use `document-app` for the core docs.** Coverage map updates follow `test-harness` and `document-app` check mode never rewrites files.
- **Keep the repo's date convention.** Where none exists, omit an "updated date" line.
