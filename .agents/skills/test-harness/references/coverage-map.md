# The coverage map

The record of what was verified, by which run, and what was not. Required contents for a reviewer — existing coverage, proposed tests, gaps, each row tied to a rule — are defined by `.agents/skills/shipping-artifacts/SKILL.md`. This file adds what RuneCash, running its own gate, owes the map: who writes it, the run records, and the order of sections. Where the two differ, the product's instructions win.

## Who writes it

- **Written by whoever ran the gate, and by nobody else.** A builder records only runs it performed, with limits and log paths. The coordinator keeps a builder's line once it checked that run's log (`delegation` § When it comes back), and writes the full gate's evidence from its own run, never by editing the builder's numbers.
- **Update the map with its tests, starting in the first data stage.** It lands with the stage's code/tests; do not wait for a late docs phase.
- **Stage-by-stage harness receipts go here, not into the doc that describes the test method.** The method doc holds harnesses/rules; what each stage ran belongs in the map.
- **When the map is kept by hand**, `document-app` check mode lists where docs/code disagree and writes nothing; never let a generated command overwrite hand-maintained intent blindly.

## Its sections

Kept in sections so it can never read falsely green.

**The evidence line, first:** "Evidence as of `<date>`. The last released revision is `<tag>`, promoted from `<commit>`." (Before first release: commit and "no production release yet".)

### Gate runs

| Run | Commit/worktree | `just gate` exit | Mobile: unit / integration / scenarios | Server: unit / integration / MCP | Contracts | Sync e2e | Missing / skipped (reason) |
|---|---|---|---|---|---|---|---|

- **Every exit code read from the log.** Record the overall `just gate` exit and per-suite exits/counts as printed.
- **A red run stays in the table beside the green re-run that followed it.**
- **A partial run says it is one**, naming what did not run — a builder's mobile-only run without Docker is not a gate receipt. **"Written, not yet run" is a state of its own**, for a test waiting on something the shared environment lacks (e.g., migration not applied to dev DB), never folded into passing.
- Beneath the table: headless Rune visual run (`just mobile-visual`) exit line `VISUAL_EXIT=<code>`, frame count, release set rows or full sweep; two-halves sync harness result (both commits, kill point, exit code); live agent run if applicable (exact commit, time/tokens/cost).

### Post-deploy checks

Per release: `just server-smoke <url>` output; `/api/v1/health` response fields (`status`, schema version, `server_time`); route-allowlist probe results (only `/api/v1/health` and `/api/v1/sync/*` reachable externally; agent API/MCP not public); each container/runtime deployed and its commit/build identity (`runecash-api`, `runecash-mcp-*`, `reverse-proxy`, `runecash-db` schema/ledger state); migration ledger/apply evidence; backup check/restore drill status if due; mobile build/install identity if the release includes the app; each check named by procedure but not built, as *not run*.

### Existing coverage

Tests in the repository today, each tied to the rule it pins. **Every test file a doc cites exists** — check by path, because docs can cite a test nobody wrote.

| Use case / journey | Rule (doc + code) | Expected behavior incl. deny/negative case | Harness + test/evidence path | Status existing / proposed / none | Runs |
|---|---|---|---|---|---|

### Proposed

Recommended cases not yet written, each marked unit / property / SQLite integration / PostgreSQL integration / contract / MCP integration / headless Rune scenario / visual / two-halves sync / smoke / manual.

### Journeys

**Map every journey in `docs/flows.md` to its end-to-end spec** (headless Rune scenario or API/MCP/sync integration). Record actors/entry (offline mobile, mobile+sync token, agent token `origin`/permissions, CLI snapshot), spec path/case, latest run, any live/operator step outside gate. Flag journeys whose only tests fake the mobile store/server/origin or skip real persistence; those cannot establish the journey.

| Journey (flows doc) | Actors and entry | End-to-end spec and case | Latest run | Uncovered or outside gate |
|---|---|---|---|---|

### Gaps

Documented rules with no verification, ranked by exposure. Two things that would otherwise be lost:

- **A precondition the owner waived** — recorded here, not ticked in the release checklist.
- **Each capture cell the release set does not buy**, with why it was cheapest to drop; the first is next rotation's candidate (`captures.md`).

## What the first data stage must land with

The first stage that introduces the database in each track lands with at least:

- **Each journey of the slice lands as a committed end-to-end test** (headless Rune scenario for mobile UI journeys; real PostgreSQL/API/MCP integration for server/agent journeys). Include offline-first behavior; paid/real-VPS steps remain operator checks with surrounding steps covered by the gate.
- **Domain invariants** (UUIDv7, `amount_minor > 0` integer, 2-level categories, per-currency separation, timestamps UTC ms, soft delete/tombstone, origin immutable) pinned in both stores/contract tests.
- **Origin/permission isolation:** token→`(origin, permissions)` binding; request claiming another origin rejected; `origin` absent from MCP tool params; `read_only` registers no write tools; default `confirmed`, explicit `draft`; idempotency replay acts once.
- **Sync contract scenarios** (once sync lands): push topological order/statuses, pull cursor, LWW + `conflict_superseded` audit, bootstrap duplicate collapse, clock skew warning, old-client compatibility.
- **Public surface:** `/api/v1/health` reports status/schema/`server_time`; reverse-proxy exposes only health and sync; missing/wrong token fails closed.
- **Env schema refuses to boot on missing/malformed variable** and on missing/invalid/mismatched MCP `origin`; `.env.example` and `docs/variables.md` list every variable read.
- **Headless Rune harness** produces PNG frames + element-tree dumps + scenario exit codes and is wired to `just mobile-headless`/`just mobile-scenario`; visual release set wired to `just mobile-visual` outside gate.
- **`just gate` includes all applicable suites** and is protected by a check that a required suite cannot be silently omitted.
