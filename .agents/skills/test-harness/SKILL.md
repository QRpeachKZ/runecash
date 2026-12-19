---
name: test-harness
description: "Writing or running tests, proving a fix, a red or flaky run, a fix that didn't land, 'это проверено?', 'прогони gate': tests where green means something. Adapted to RuneCash Rust/SQLite/Rune + Python/FastAPI/PostgreSQL/Docker/MCP; uses headless Rune instead of a web browser."
---

# Test harness — so a green gate means something

**Make each harness prove something real before trusting its green result.** A suite can pass against the wrong database, fixture branch, developer's `.env` or stale build and prove nothing. This skill arranges the harnesses, defines gate runs and reporting, and keeps green runs honest with rules learned from bugs.

**On another stack, keep the principle and swap the mechanism.** RuneCash mechanisms: Rust (`runecash-domain`, `runecash-store` SQLite WAL, `runecash-sync`, `runecash-app` on `anomalyco/rune`), Python FastAPI (`runecash_api`), PostgreSQL via Docker Compose, `runecash_mcp`, shared `contracts/` scenarios, headless Rune (PNG frames + element tree + scripted input). No web-browser harness is used for the mobile app.

**The product's own instructions come first** — where `AGENTS.md`, `PLAN.md` or `justfile` name scripts, folders or the coverage map, follow them. `just gate` is the single gate entry point once M0 creates `justfile`.

## The one question: what does each harness fake?

**A bug survives exactly where every harness fakes the same side.** Coverage of surfaces is not coverage of journeys. Before adding a suite, write down what it makes real. If everything else already fakes the same side, it mostly re-covers ground.

| Harness | Makes real | Fakes | Runs |
|---|---|---|---|
| Unit (Rust + Python) | pure modules: domain validation, UUIDv7, 2-level categories, integer minor units, snapshot serialization, token-registry origin/permission resolution, env schema, source guards | database, filesystem services, network, UI | `just gate` |
| Property / round-trip | invariants across generated inputs: snapshot round-trip, money arithmetic, sync merge idempotency/LWW, SQLite↔PostgreSQL parity of domain rules | external services | `just gate` (bounded run count) |
| Integration — mobile store | real SQLite in WAL mode, migrations, CRUD, local report engine, `sync_outbox`/`sync_state` transactionality, soft delete/tombstones | sync network | `just gate` (`just mobile-gate`) |
| Integration — server API | real development PostgreSQL via Compose: applied schema, constraints (2-level categories, positive integer minor units), `server_seq`, `audit_log`, LWW `conflict_superseded`, token/origin enforcement, analytics grouped per currency, SQL aggregates | external agent frontends, real VPS | `just gate` (`just server-gate`) |
| Contract / conformance | each track against shared `contracts/` rules and reference scenarios (domain, sync, snapshot); strict API response/request parsing; MCP tool schemas | each other's internals | `just gate` (`just contracts-test`, once M0/M1 fixtures exist) |
| MCP integration | real `runecash_mcp` process with a test API token/instance config: fail-fast `origin`, `origin` absent from tool parameters, `read_only` omits write tools, writes default `confirmed`, `draft` only explicit flag, idempotency key replay | Hermes model frontend (optional live test outside gate) | `just gate` (`just server-gate` or `just mcp-test` once implemented) |
| Headless Rune scenarios | real Rune app via `runecash-store` with scripted input: Quick Add, Feed, Accounts, Reports, Settings journeys; element-tree assertions for content/geometry/roles; PNG frames | device OS chrome/keyboard (unless supported by headless harness), network (offline-first means local store is enough) | core journey scenarios in `just gate` (`just mobile-scenario`), release visual captures outside (`just mobile-visual`) |
| Two-halves sync | real mobile store/sync client + real FastAPI + PostgreSQL in local Compose; process kill mid-journey; restart, retry, bootstrap after offline; old-client compatibility against frozen protocol fixture | external network/TLS (local HTTPS can be real through reverse-proxy or test directly) | local `just gate` once M2 exists (or explicit `just sync-e2e` required by gate) |
| Visual captures (headless Rune) | bounded release set of PNG frames + element-tree dumps for changed screens/states; on request a full sweep | device OS chrome; data fixture is fake | `just mobile-visual` — outside gate on purpose: at phase end when a screen changes, and release set before release |
| Live agent (optional) | real LLM via Hermes/agent frontend against `runecash_mcp` with test data — costs time/money, non-deterministic | — | outside gate on purpose; before release if agent instructions/tools change |
| Smoke | deployed VPS URL, write-free: `/api/v1/health` (status, schema version, `server_time`), TLS/reverse-proxy route allowlist probes | — | `just server-smoke <url>` after every deploy, **last** |

Every row in full, including script contract and two-halves harness details, is in `references/harnesses.md`. RuneCash has two halves (`mobile/` and `server/`) joined by `contracts/` — the two-halves sync harness is mandatory at M2 and local gate.

## The gate

**Run the full local gate at phase end and before deploying pushes.** On this stack `just gate` should run the applicable contract:

- mobile: format/lint/typecheck (`cargo fmt --check`, `cargo clippy -- -D warnings`), unit + property + SQLite integration tests, headless Rune core journey scenarios;
- server: lint/typecheck (`ruff`/`mypy` or project equivalents once chosen), unit + property tests, PostgreSQL integration + MCP integration tests (local Compose, dedicated test DB/data);
- contracts: shared contract/reference-scenario tests across both tracks;
- two-halves sync + compatibility suite once M2 code exists.

Compare the actual `justfile` recipes with `references/harnesses.md`'s script contract; a green recipe can silently omit a whole suite. The owner decides any narrower gate; record that choice in `PLAN.md`, with its reason and revisit trigger. `just mobile-visual`, live-agent checks and `just server-smoke <url>` run outside the gate on purpose. There is no hosted CI unless wired as its own change (`release-gate`). If wired, it runs the gate minus checks needing local/sibling checks (record what it leaves out); the local gate covers the gap — never skip it silently, and name any suite that did not run.

**Run touched tests at stage end; reserve full gates for phases.** The coordinator runs new and touched tests itself, or checks a builder's evidence of them (`delegation` § When it comes back), and checks changed journeys' headless scenarios. Run the full gate on the finished phase before visual checks, any newcomer pass, the docs check and fresh review. Rerun it on the cleared state if a fix followed its last full run, before the closing push. Apply `release-gate` § Stage and phase close for the full sequence. Time one full run and write it in `PLAN.md`. Phase estimates count required runs. A gate of a couple of minutes can run on every piece.

## Tests and docs are part of the change, not a later step

- **Budget integration tests in round trips to the real database.** Include fixture setup/cleanup at measured latency. A test needing more than 30 seconds states why and sets its own limit from measured duration on the slowest machine running the gate, plus headroom. Don't raise the whole suite's timeout. When the builder cannot reach the database or headless Rune, budget one integration-fix pass by the session agent after its first real run. Put that budget in both brief and stage plan.
- **A bug fix lands with a regression test run against broken behaviour.** It must fail on the broken behaviour and pass with the fix; run the failing half, don't assume it. Run the new test on the tree before the fix: the parent commit, or the fix reverted. If it passes there, the bug was not what the finding said: revert the fix and keep the assertion. Prove a review finding's fix the same way.
- **Any other behaviour change lands with the tests it owes** (below and in references). Put each new test in the harness whose *Runs* column says where it runs: in `just gate`, outside it, or by hand. **Say which in the summary.**
- **When a rule must hold for every input, test it as a property.** Examples: snapshot round-trip, money arithmetic never float/drift, category depth ≤ 2, sync push/pull idempotency, LWW convergence, `origin` immutability, per-currency grouping. Use proptest (Rust) / Hypothesis (Python) with bounded run count in the gate. Commit each counterexample as a regression test.
- **When a rewrite must not change behaviour, run old and new on the same inputs.** Every difference is a bug or an approved change. Normalize what doesn't matter and list approved differences. Inputs come from generators, fixtures or a corpus, never production data.
- **Each stage lands end-to-end tests of journeys it adds or changes.** For mobile journeys, that means committed headless Rune scenarios (scripted input + element-tree assertions; visuals part of release captures). For server/agent journeys, committed integration tests through real API/MCP. Write each flow's test once and commit it with the change; the gate reruns older journeys. A scratchpad script or exploratory click-through leaves no durable regression check. A mocked session tests data rules, not the real sync/agent journey. Steps costing money or touching real VPS stay in operator/manual suites; the gate covers surrounding steps. The owner decides exceptions, recorded in `PLAN.md` with a revisit trigger.
- **The builder runs its tests and fixes failures before handoff.** Give it development test access and serialize suites on shared data. Apply `delegation` for boundaries. Where the tool/platform cannot run them, name the concrete blocker and the session agent's checks; budget the fix pass above. A test changed to make it pass is named in the handoff with why: a loosened assertion or added fallback can turn a real failure green. The handoff gives each suite's command, counts and full log. The coordinator checks that evidence at stage end, reruns what it does not cover, and runs the full gate at phase end.
- **Every change updates doc lines it made false.** If a doc disagrees with code you did not change, say so in the summary and let the owner decide which side moves (AGENTS.md § 3). When instructions are silent, skills' defaults apply. When those are silent too, decide and say so in the summary. When a library default conflicts with the product's instructions, instructions win.

## When a fix doesn't land

**After two fixes that pass their checks and leave the reported symptom unchanged, stop fixing.** Green checks with an unchanged symptom mean the model of the problem is wrong: tests exercise a sequence the person never meets. Write down the explanations still standing. Get one observation whose outcome tells them apart: a headless Rune frame/tree, a log line from the owner's run, or a question answerable in a minute. Ask after the second fix that didn't land, not the fifth.

- **First check that the person is running your build.** A fix tested against an older build/install fails twice for no reason in the code.
- **Reproduce the original symptom before the next fix**, in a test or by hand, and keep that reproduction. It is the regression test the fix lands with.

The fix that lands comes with a test that reproduced the symptom before it, and the person confirms the symptom is gone in their own run.

## Boundary tests for RuneCash features that touch data

**Every feature that touches data gets the boundary and integrity tests its mechanisms need.** These establish:

- **Domain invariants hold at the data layer too:** `amount_minor` is a positive integer, no float storage/rounding; UUIDv7 format/creation side; category depth strictly ≤ 2 and parent invariants; timestamps UTC RFC 3339 ms; soft delete leaves tombstones; `Transaction.origin` immutable after create; transfer pair shares `transfer_group_id` and has `transfer_out`/`transfer_in`; drafts excluded from confirmed balance.
- **Per-currency separation:** reports and balances never sum across currencies; grouping is strictly by account currency; a multi-currency test asserts separate totals/headings.
- **Origin and token binding:** API derives `origin`/`actor` and permissions strictly from the token registry; a request claiming another origin is rejected; `origin` is absent from MCP tool parameter schemas; a `read_only` MCP schema registers no write tools; revoking or switching a token to `read_only` takes effect without touching other actors.
- **Agent write defaults:** `add_transaction`/update default to `confirmed`; `draft` only with explicit flag; all mutations write `audit_log`; repeated write with same `idempotency_key`/UUIDv7 creates one transaction, two calls act once.
- **SQL determinism (server):** every new SQL function/query/migration runs end-to-end once against the applied PostgreSQL schema with representative rows; a migration applying does not prove its body works. Analytics aggregates computed in SQL match expected values.
- **Local-first and offline:** core flows work with server unreachable; local write + outbox insert happen in one SQLite transaction; snapshot import/export round-trips; `offline_only` works without sync config.
- **Sync protocol:** push applies batch in topological order (accounts → root categories → child categories → transactions); statuses applied/noop/superseded/rejected behave as specified; LWW conflict saves losing version whole in `audit_log` (`conflict_superseded`); pull applies pages by `server_seq` and advances cursor; bootstrap after offline collapses duplicate UUIDv7 as `noop`; server_time clock skew warning triggers >60s; old client works against new server and new side sends nothing old side would drop.
- **Public surface:** reverse-proxy exposes only `/api/v1/health` and `/api/v1/sync/*`; agent endpoints and MCP are not public; sync/agent routes refuse missing/wrong token (fail closed); health reports schema version and `server_time`; env schema refuses to boot on missing/malformed variables and on MCP `origin` missing/invalid or mismatched with token.
- **Snapshot/migration utility:** `mk_to_runecash` uses exact decimal arithmetic to minor units, verifies `Opening balance → Closing balance` chain per sheet and aborts with row on mismatch, generates UUIDv7, sets `origin = migration`; golden fixture produces expected `runecash_snapshot.json`.
- **Headless Rune UI invariants:** core journeys render frames, element tree contains accessible roles/labels and correct money/currency/status/origin text, no cross-currency total on Reports, draft clearly labelled, layout geometry asserts at supported widths.

The full security/authorization reasoning lives in `docs/permissions.md` / `docs/flows.md` (once created) and `shipping-artifacts`.

## Reporting a run

- **Read every exit code from the log, never the notification.** A background wrapper can report exit 0 while the command inside it failed.
- **The gate is the exit code, never the printed counts.** A run can print every test passed and exit 1 on an unhandled rejection/panic. Counts without exit code establish nothing (`references/rules-from-bugs.md § Reading a red run`).
- **An inherited report is a claim, not evidence.** Re-run the gate yourself before repeating a count.
- **Copy a red run's failure artifacts out of the output directory before rerunning.** A runner can erase them on startup.
- **Every preview and go message names each suite that did not run.** Counts alone can read as full coverage. Example: "Mobile unit/integration and headless scenarios passed; PostgreSQL integration did not run: Docker Compose unavailable. Sync e2e not yet implemented (M2)." Include the reason and what unblocks each missing run.
- **The coverage map is written by whoever ran the gate, and by nobody else.** A builder records only what it actually ran, including blocked/partial suites. Read every line it adds. Keep a builder's line, red or green, once you checked its log (`delegation` § When it comes back), and write the full gate's evidence from your own run, never by editing its numbers. Use `references/coverage-map.md` for format.
- **A green run that flakes is not a pass.** Judge a suite on a series. Record both a red run and the green one after it. A flake goes in the backlog/plan on first appearance; its second makes the fix due (`references/rules-from-bugs.md § Reading a red run`). Never cure one with a sleep, a retry until green or a skip: each hides the cause. A suite that has never been green reports nothing and hides the next real red.
- **A failure whose duration equals the budget is a hang until shown otherwise.** Read trace, network, and whole log body before the failure list (`references/rules-from-bugs.md § Reading a red run`).

## The rules most often missed

Each rule's receipt is in the references; these cost the most when skipped.

- **A fallback in a test is a bug in disguise.** "Try the new way, else the old way" passes exactly when the thing under test is absent. Assert the one true path.
- **A pin must not pass against a dead branch.** A substring assertion is satisfied by `if (false && …)`. Assert the whole conditional and watch it fail under that mutation.
- **A new precondition breaks harnesses CI does not run.** If a change adds something a person must do before the product starts, every harness launching a real instance must seed it. Run suites outside CI before release, not inside it.
- **Test sign-in/token flow the way a new actor meets it**, with no saved credential; pin missing/wrong token, revoked token and `read_only` refusal.
- **A reused server can be a build from before your change.** Browser-like/headless and integration suites never reuse a server already on the port; when an assertion disagrees with source you just edited, check what answers the port before changing code.
- **The developer's `.env` is a harness default.** Pin every optional configuration a suite's meaning depends on in the shared test harness/config. Otherwise one assertion means different things on different machines. Tests use `.env.example`-derived/dedicated test config, never the owner's `.env` or production secrets.
- **A DOM/element-tree assertion cannot see layout.** Claims about layout need geometry from the element tree, and a person/coordinator looks at PNG captures.
- **A check that covers a class names who can reach the state.** Before a width, state or timing goes into every scene, write down who can reach it. A check of states nobody reaches fails on non-defects.
- **Nothing else touches the gate's data while it runs.** Run integration/headless suites one at a time on shared data: they share a database/server/fixtures and reset what tests own. That includes a parallel agent driving the same dev database and a background worker acting on fixture rows. Heavy suites also run one at a time on one machine: a failure from overlapping runs is rerun alone before it counts as failure or flake. A deployed worker never stops: before first deploy running one against development's database, scope it away from fixtures or give suites their own database; until then suites' setup must fail loudly if anything outside them claimed a fixture.
- **Never test against production data or with production credentials.** Use development Compose/databases, dedicated test data/accounts and temp SQLite files. Only `just server-smoke <url>` touches production, and it writes nothing (health/read-only probes). No authenticated smoke with a real user's credentials.
- **A generated file can arrive rewritten by the tooling that wrote it.** Backtick inside `git commit -m "…"` is command substitution; commit messages go through heredoc (`git commit -F -`). A test written through a shell into an interpreter is rewritten the same way. Generate through the fewest layers, using the file-write tool, and read bytes produced.
- **A suite outside the gate rots silently.** A screen's captures/scenarios are part of its surface. Update visual specs in the same stage, and run `just mobile-visual` at phase end when screens changed.

## How you can tell it worked

Your own run, or a builder's run whose log you checked, covered tests the piece touches; the full `just gate` at phase end was your own run; you read each exit code. Each new test sits in the harness whose *Runs* column says where it runs. The coverage map was updated from the full gate's run, and every missing suite is named in preview/go messages.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/harnesses.md` | every harness in full; RuneCash script contract for `just`; two-halves sync harness; headless Rune harness; fixture/test-data rules | adding a suite or recipe; changing mobile↔server sync; setting up headless Rune scenarios |
| `references/rules-from-bugs.md` | gate and harness rules grouped by moment: reading a red run, assertions, fixtures, database, servers/builds/worktrees, headless Rune/layout, environment, generated files | writing or running tests; red/flaky/hanging run; creating/removing worktrees |
| `references/captures.md` | headless Rune capture harness and exploratory pass: release set budget, where artifacts live, sweeps | phase end that changes a screen; before release visual pass |
| `references/coverage-map.md` | coverage map sections and who writes it, RuneCash-specific gate/evidence rows | after a gate run; at release; when a stage adds tests |

**Use related skills for screen claims, coverage documents and release mechanics.** What a screen may claim and what to verify visually: `.agents/skills/ui-design/SKILL.md` (`references/screens.md`). Coverage map as a document: `shipping-artifacts`. Release checklist: `release-gate`. Docs-vs-code: `document-app` and `intended-vs-implemented`.

**Suggested layout (call yours what the project's instructions name):**

- Rust tests in `mobile/crates/<crate>/tests/` and unit tests beside modules; headless Rune scenarios under `mobile/tests/scenarios/` or `mobile/crates/runecash-app/tests/`; visual captures output under `reports/visual/` (gitignored) or repo convention.
- Server tests in `server/tests/` (`unit/`, `integration/`, `mcp/`, `contracts/`), shared reference fixtures in `contracts/` (e.g. `contracts/scenarios/`).
- `just` recipes (names are a suggested contract until M0 fixes them): `mobile-gate`, `server-gate`, `contracts-test`, `gate`, `mobile-headless`, `mobile-visual`, `server-smoke <url>`, optional `sync-e2e`, `agents-live`.

The coverage map is the product's record of what was verified, by which run (`references/coverage-map.md`). The variables doc lists every environment variable the code reads. The kit is the product's design system in `mobile/design/` (`ui-design`).
