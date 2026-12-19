# The harnesses, the script contract and the two-halves sync harness

How RuneCash's suites are arranged. Folder and recipe names are a suggested layout; the project's instructions and `justfile` win. Verification of mobile UI uses **headless Rune** — PNG frame rendering, element tree dump, scripted input — never a web browser.

## Every harness

Before adding a harness, write down what it fakes. If everything else already fakes the same side, it mostly re-covers ground.

| Harness | Suggested location | Real | Fake | Runs |
|---|---|---|---|---|
| **Unit** | Rust tests beside modules / `mobile/crates/*/tests/`; Python `server/tests/unit/` | pure domain and authorization logic: validation, UUIDv7, category depth ≤2, integer minor units, snapshot serialization, token registry origin/permission resolution, env schema, source guards, SQL/query builders | database, network, UI, external services | `just gate` |
| **Property / round-trip** | dedicated test modules | invariants across generated inputs: snapshot round-trip, money arithmetic, sync merge idempotency/LWW, SQLite↔PostgreSQL parity of domain rules | external services | `just gate` (bounded count) |
| **Integration — mobile store** | `mobile/crates/runecash-store/tests/` | real SQLite WAL database on temp file, applied migrations, CRUD, local report engine (balances, period/category/tag/origin aggregations, per-currency), `sync_outbox` + `sync_state` transactionality, soft delete/tombstones | sync network | `just gate` (`just mobile-gate`) |
| **Integration — server API** | `server/tests/integration/` | real development PostgreSQL (Docker Compose) with applied schema/migrations: constraints, `server_seq` monotonic across accounts/categories/transactions, `audit_log` immutability and `conflict_superseded` snapshots, token registry + `origin`/permissions enforcement, analytics computed in SQL grouped per currency, transfers atomicity, soft delete, MCP integration via real process/API | agent LLM frontend, real VPS/TLS edge (unless proxy test added) | `just gate` (`just server-gate`) |
| **Contract / conformance** | shared fixtures in `contracts/` + tests in both tracks | each track against the frozen contract: domain rules, sync push/pull reference scenarios, snapshot schema and golden fixture; strict API/MCP schema parsing (drop unknown fields, reject invalid, boundary values, max-length emoji, unknown enum policy) | each other's internals; transport can be in-process/HTTP local | `just gate` (`just contracts-test`) once fixtures exist in M0/M1 |
| **MCP integration** | `server/tests/mcp/` or `server/runecash_mcp/tests/` | real `runecash_mcp` process/config with a test API token: fail-fast missing/invalid `origin`, `origin` absent from every tool parameter schema, `read_only` registers no write tools, `read_write` write defaults `confirmed` and `draft` only explicit flag, idempotency key replay acts once, audit rows written, tool output matches deterministic API numbers | Hermes model itself | `just gate` (or `just mcp-test` included in gate) once implemented |
| **Headless Rune scenarios** | `mobile/crates/runecash-app/tests/` / `mobile/tests/scenarios/` | real Rune app with fixture SQLite via `runecash-store`, scripted input (taps/typing/navigation/back/gesture), element-tree dump (roles, labels, text, bounds/geometry, state/focus), PNG frames of key states; core journeys: Quick Add ≤5s path, Feed grouping/filters, Accounts balances/currencies, Reports per-currency, Settings data/snapshot, offline/pending sync, draft badge, agent origin badge | platform OS chrome/keyboard except what headless Rune simulates; network is absent by design (offline-first) | core journey scenarios in `just gate` (`just mobile-scenario`); visual captures outside (`just mobile-visual`) |
| **Visual (headless Rune)** | `mobile/tests/visual/` (release set) → output `reports/visual/<run>/` | a bounded release set of PNG frames + element-tree dumps for changed screens/states/widths/themes; on request a full sweep | OS chrome; fake fixture data | `just mobile-visual` — outside gate on purpose: phase end when a screen/fixture changed, release set before release; full sweep on request |
| **Two-halves sync** | `tests/sync-e2e/` or scripted under `server/tests/e2e/` + `mobile` binary | real `runecash-store`/`runecash-sync` client + real FastAPI + PostgreSQL in local Compose (+ reverse-proxy where testing TLS edge): push/pull round-trip, offline batch, clock skew warning, LWW conflict + audit, bootstrap `Pull(since_seq=0)`, process kill/restart mid-journey, old-client compatibility against frozen fixture | external internet/TLS cert issuer; production VPS | local `just gate` / `just sync-e2e` required by local gate once M2 exists |
| **Live agent** (optional, only when agent prompts/tools change) | `tests/live/` | real model via Hermes frontend against real MCP/API with test data: add transaction from natural phrase → confirmed, explicit draft, transfer, read summary no arithmetic | — | outside gate: costs money/time, non-deterministic; before release if agent guidance/tools changed |
| **Smoke** | `tests/smoke/` | deployed VPS URL, write-free: `/api/v1/health` status/schema/`server_time`; reverse-proxy only exposes health/sync (probe other routes get refused/404); TLS works | — | `just server-smoke <url>` after every deploy, **last** |

## When the product has two halves (`mobile/` ↔ `server/`)

The two halves are joined by `contracts/sync-protocol.md`, `contracts/domain-rules.md` and `contracts/snapshot-v1.md`. For each harness say which of **mobile store/UI, sync client, server API, DB, MCP, reverse-proxy** is real, which is a stub, and which is absent.

- **A defect that needs both real halves is invisible when every suite fakes the other half — and one that needs a restart is doubly so.** Build one harness with **both halves real** in local Compose where a process can be killed in the middle of a journey: create offline transaction(s) → start push → kill server or client mid-flight → restart → push retries with same outbox/idempotency identity → pull → verify one transaction, correct server_seq, audit, and no duplicates/lost notes. Record both tracks' commits and any uncommitted changes with its result.
- **Headless Rune scenario tests against a stub server** cover UI states (pending sync, error, origin badge) but do not prove the wire. The two-halves sync harness proves the wire and real persistence; a UI journey crossing the wire needs a headless Rune scenario backed by a real local API/DB in at least one local gate run.
- **An old client must keep working against a new backend, and a test holds that contract.** A compatibility harness drives the real sync client/protocol against a stub/recorded server speaking the last published protocol message set from a **frozen fixture**, or a real old client build against the new server. It asserts old client boots/works, and new side sends nothing the old one would drop (protocol changes additive; capability detection where an affordance depends on new data). Include the contrast case (new feature works when new server speaks it), so the gate can't pass by simply breaking the feature. Release order in `release-gate`.
- **A check that costs money or touches real external systems is an operator check**, outside every gate and run on purpose after the change (live agent check, real VPS smoke). Smoke proves deploy but is unauthenticated/index-safe: pair with an authenticated canary using dedicated test token/device only when a deploy touches auth/token/origin/sync admission; never a real user's credentials.
- **SQLite↔PostgreSQL parity:** domain invariants and report semantics live in both stores; shared contract scenarios run on both. Where SQLite/PostgreSQL differ (types, datetime precision, JSON, ordering), pin UTC millisecond RFC 3339 strings and deterministic ordering explicitly; a parity test asserts equivalent outputs for fixtures.
- **When hosted CI runs a subset of the local gate, write down what it leaves out and why** (e.g. no Docker, no mobile toolchain, no headless Rune) and put local run commands/results in the PR/output so a reviewer can tell unrun gate from failure.

## The script contract (root `justfile`)

- **`just gate`** — the single gate entry point; calls the applicable contract in order:
  1. `mobile-gate`: `cargo fmt --check`, `cargo clippy -- -D warnings`, Rust unit + property + SQLite integration tests, headless Rune core journey scenarios;
  2. `server-gate`: Python lint/typecheck (`ruff`, `mypy`/project equivalent once chosen), unit tests, PostgreSQL integration tests (Compose test DB/service), MCP integration tests;
  3. `contracts-test`: shared contract/reference scenario suite across both tracks (once fixtures exist);
  4. `sync-e2e` (M2+): real two-halves local Compose journey incl. compatibility suite.
  The exact recipe names are fixed in M0 (`docs/decisions.md`, OQ-3). A product test/recipe should fail if `gate` stops invoking a required suite or if a recipe is missing (compare actual commands, including aliases, not comments).
- **`just mobile-headless -- <scenario>`** — run one headless Rune scenario; writes PNG frames, element-tree JSON and log to an artifacts directory; used by coordinator checks and devs.
- **`just mobile-visual`** — release capture set outside `gate`; prints its exit code as final line (e.g. `VISUAL_EXIT=<code>`) and image count; artifacts written beside runner output dir, never inside one that is wiped.
- **`just server-smoke <url>`** — URL always explicit; write-free; never defaults to production.
- **`just agents-live`** (optional) — live agent check outside gate.
- **No hosted CI** unless wired as its own change (`release-gate`). If wired, it runs `gate` minus checks needing local Docker/headless Rune/sync; local gate covers the gap; never skip silently, name missing suites. **A script/recipe that does not exist is not listed.**

For example, a product can add a test that reads `justfile` and fails when `gate` omits `mobile-scenario` or `server-gate`. Check what commands execute, including aliases/dependencies, rather than accepting a name in a comment.

## Headless Rune harness — expectations

Headless Rune is the source of rendered truth for `mobile/`:

- **Render to PNG:** each scenario/state writes frames for the screen and overlays to a deterministic path; dimension metadata recorded; no hidden auto-update of older images (timestamp/run id identifies the run).
- **Element tree dump:** JSON tree with stable ids/roles, visible text/labels, bounds/geometry, style token references or computed values where needed, focus/disabled/selected state, scroll position. Tests pin content/roles/geometry/state in the tree and inspect PNG for paint/layout defects that assertions can't see.
- **Scripted input:** deterministic scripts for taps, typing/tag entry, selecting account/category, switching type, navigation/back, scroll, opening/closing sheets, keyboard show/hide; seed a fresh fixture SQLite database per scenario (no owner data). Steps name controls as the UI labels them or by stable test id, not brittle screen coordinates alone.
- **Time/sync control:** scenarios can simulate offline (no server configured) and a clock for date/relative-time assertions; timezone pinned in the scenario where dates matter.
- **Artifacts:** person-facing PNG/tree/contact sheets live beside (not inside) any runner output directory that gets cleared; logs go outside the checkout. Scenario specs are committed with the test; visual capture set is a bounded budget (see `captures.md`).
- **If Rune's headless API is immature or lacks a capability**, isolate it in a small test helper, record the gap and workaround in `PLAN.md`/kit README with the Rune version/date observed, and keep the principle (real rendered frames + tree + scripted input) rather than substituting a web browser or browser automation.

## The two-halves sync harness — what it must cover

Use a real local stack (Docker Compose for server + PostgreSQL; mobile Rust test binary/client using real store/sync code; optionally reverse-proxy for TLS route checks). Dedicated test tokens/device ids, ephemeral DB volume or per-run schema.

1. Offline create/update/delete in mobile store → outbox rows present in same SQLite transaction.
2. Push batch (≤500) topological order accounts → root categories → child categories → transactions; server returns applied/noop/superseded/rejected as specified; client clears outbox only for applied/noop/superseded not re-modified in flight.
3. Pull since last `server_seq` applies pages in order, saves cursor; changes from another client/agent pull correctly; draft vs confirmed states preserved; origin badges data available.
4. Conflict: two updates with different `updated_at` → LWW winner; losing full version saved in `audit_log` with `conflict_superseded`; both sides converge after pull.
5. Bootstrap: phone with existing offline DB connects to VPS → push all + `Pull(since_seq=0)`; matching UUIDv7 (e.g. same snapshot import) collapses as `noop` without duplicates.
6. Kill/restart mid-journey: kill server or client during push; restart; retry with same outbox/idempotency identity; exactly one applied effect, no lost note/tag, outbox eventually clean.
7. Clock skew: server_time differs >60s from device → client warns; below threshold no warning.
8. Compatibility: old protocol message set against new server / new client sends nothing old server drops; new affordance hides when server lacks data, feature works when present.
9. Public surface: reverse-proxy exposes only `/api/v1/health` and `/api/v1/sync/*`; TLS valid where testing proxy; agent endpoints/MCP not reachable externally.

## RuneCash gate receipts and what to record

- Per suite: command, exit code, counts as printed, log path, tree/commit, skipped tests by name, whether Docker/headless Rune was available.
- Headless scenario run: scenario list, frames/tree output count, pass/fail per scenario, exit code from log.
- Visual run: release set rows, image count, `VISUAL_EXIT` from log.
- Two-halves sync: both track commits, Compose/services used, kill point, assertions, exit code.
- Smoke: URL, `/api/v1/health` response fields (status, schema version, `server_time`), route-allowlist probe results, exit code; never include tokens/secrets.
