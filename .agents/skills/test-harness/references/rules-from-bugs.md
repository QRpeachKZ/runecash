# Rules that came from bugs — the gate and the harness

Each rule is here because a green run lied once. Grouped by the moment you meet it. Principles are stack-agnostic; RuneCash mechanisms are Rust/SQLite/Rune headless, Python/FastAPI/PostgreSQL/Docker Compose, MCP and `just`.

## Reading a red run

- **The gate is the exit code, never the printed counts.** A run can print nothing but green and still be red. Reading the summary block is not a gate; `echo "EXIT=$?"`/log exit code is, and a report quoting counts without exit code has established nothing. Watch for unhandled errors/rejections/panics after passing counts.
- **A green run that flakes is not a pass.** Judge a suite on a series. A suite that has never been green reports nothing and hides the next real red. **Log a flake in the backlog/plan the first time it appears, naming the step; the second time, its fix is due** — not at the release that finally refuses it. Load from parallel work (a review round, another gate) exposes timing races, so a flake appearing only under load is still a race. Never cure one with a sleep, retry-until-green or skip.
- **A check nobody runs rots, and a check left red teaches everyone to stop reading.** Defining the gate is the cheap half; running it is the other. When a check is obsolete, delete it in its own commit with the reason recorded — never leave it red. A known false failure is fixed by the next release.
- **A failure whose duration equals the budget is a hang until shown otherwise.** Read trace, network and whole log body before the failure list. Search a red log for errors that reach code under test as data (an HTML error page, malformed JSON). **Record a cause only when a mechanism explains both hits and misses; one correlation is not a receipt.**
- **When many unrelated specs fail together, read one failure fully before the rest.** The count says how many journeys share a helper, not how much is broken.
- **A change that deliberately repaints/renames owns every assertion that named the old paint/name**: read the red run and update each on purpose; pin what still separates it. A failure byte-identical after a fix usually means a second copy of what you fixed — grep the assertion's own words and the fixed value.
- **Copy a red run's failure artifacts out of the output directory before rerunning**; runners can erase them at startup.

## Writing assertions

- **A fallback in a test is a bug in disguise.** "Try the new way, else the old way" passes exactly when the thing under test is absent. Assert the one true path.
- **Don't assert a control that only exists in some states.** Move coverage to a harness that has the state; don't guard it with a conditional, which reintroduces the fallback above.
- **A suite that skips must skip loudly** — print why, exit 0 locally; where a required flag is set, the skip becomes a failure. A required suite missing should fail the gate, not silently pass.
- **A pin must not pass against a dead branch.** A substring/source assertion looking for a snippet is satisfied by code that can never run: `if (false && …)`. Assert the whole conditional, then apply the dead-branch mutation and watch the pin fail.
- **When a product implements the same surface twice on purpose (SQLite and PostgreSQL reports, mobile and server domain validation), nothing asserts the two agree unless a test holds a table of them.** Write one shared table/scenario set; do not give each side an assertion of its own.
- **Drive the control a person sees, and wait for navigation/state before inspecting where it lands.** A hidden native input behind a styled control, or a selector matching the page you are leaving, waits out the timeout and blames the locator.
- **A driver finds an element by a stable identity, never by a presentational attribute.** For Rune UI, use stable test ids or role/visible name, not tooltip/title text that a deliberate UX change may remove. When presentational attributes change, grep scenario drivers for them in the same change.
- **A test that renders a stand-in for a component cannot see the container the real one sits in**; when the claim is about layout/nesting, render the real component/screen through headless Rune.
- **An absence is assertable only when the surface is independently proved present** — loaded root, expected rows, etc. — otherwise the assertion is vacuous.

## Fixtures

- **Record external API/MCP fixtures from the real service's development instance, never hand-write them in the code's expected shape.** A handmade fixture agrees by construction and can pass the defect. Capture real responses from development/test stack and commit as fixtures (with secrets scrubbed). Keep strict parsing tests walking the contract.
- **A count pinned to what a fixture happens to produce tests the fixture, not the screen.** Assert the rows the test made, by name.
- **Isolate test data and time.** Each integration/scenario uses its own SQLite file/temp dir or test schema/DB; time/timezone pinned or injected; IDs generated deterministically where starting make assertions readable. Never use the owner's real database, real balances or production dumps in gate tests.
- **Clean setup and teardown.** A run starts from nothing and leaves nothing; running the suite twice in a row as separate invocations is the check when setup/teardown is new/changed. Fixtures reset deterministically; no reliance on leftover rows from an earlier run.

## Irreversible identifiers and idempotency

- **An operation whose duplicate effect costs money/data loses must have an idempotency key with a pinned retry test.** RuneCash: `Transaction.id` UUIDv7 is the idempotency key; MCP `add_transaction` requires `idempotency_key`; sync push/outbox retries reuse identity. Test a repeated call after simulated network failure creates one row/effect. For any external create lacking an idempotency guarantee, map durable state before/after and test rerun at each crash point as if a crash lost the reply.
- **Replayable work runs twice and acts once.** Audit rows/duplicates/server_seq behave correctly under retry; conflict handling is idempotent (re-applying same state = `noop`).

## The database (SQLite and PostgreSQL)

- **The schema is the source, not memory.** Read migrations/constraints before writing queries/tests; test against the applied schema, not a hand-built partial schema that drifts.
- **Every new SQL function/query/migration runs end-to-end once** in integration tests against the applied real database with rows it will meet. A migration applying and a schema-catalog check prove nothing about a function body/query behavior. SQLite and PostgreSQL parity scenarios catch dialect drift; pin UTC millisecond timestamps, integer minor units, ordering and JSON serialization explicitly.
- **A migration test from zero and an upgrade test are different.** Keep migrations forward-only and tested on a realistic pre-existing dataset when altering data; never edit an applied migration. Production migrations require human go (`release-gate`).
- **Constraints enforce invariants:** 2-level category depth, `amount_minor` positive integer, unique id/UUID format checks, foreign keys, tombstones/soft delete rules. Test attempts that must be rejected (negative/zero/float amount, third-level category, cross-currency report grouping error, mismatched origin token).
- **Never link/point a test DB CLI at production.** Use explicit dev test connection config/env; production-like tests never run against production credentials/data. Tests must fail loudly if pointed at a non-test environment (guard on DB name/environment marker).
- **A catalog/invariant check must first assert the tables/objects exist**, otherwise "dangerous thing absent" passes vacuously.

## Servers, builds and worktrees

- **A reused server can be a build from before your change.** Integration/headless/sync suites start their own server/build on their own port/data dir, or fail if a foreign process answers the port. When an assertion disagrees with source you just edited, check what answers the port/build path before changing code.
- **Never two writers in one worktree.** Parallel builders use separate branches/worktrees (`delegation/references/parallel-tracks.md`). Use `git worktree list`; do not remove a worktree whose dependency link points at another checkout (remove link first). Rust target dir and Python venv per worktree or isolated shared cache; never accidentally clean the main checkout's build.
- **Long-running processes used by tests are owned and killed by the test** (Compose project name scoped, temp ports, temp data dirs); teardown kills leftovers and removes volumes unless explicitly reused for debugging. Check the process answering the port and its working directory.
- **Run heavy/serial suites one at a time on one machine.** A failure from overlapping runs is rerun alone before counting as failure/flake. Browser-like/headless suites share fixture files/database; tests reset what they own.

## Headless Rune and layout

- **An element-tree assertion cannot see a layout.** Claims about layout/text wrapping/overlap/contrast need geometry measurements from the tree and a person/coordinator looking at PNG frames. A green scenario run proves frames were produced, not that screens look right.
- **Pixel and geometry claims are settled by measuring the rendered frames/build**, not by reading source alone — in either direction. Measure visible text against neighbours in the same column, not the named container. For performance, measure both builds with the same script; record numbers before/after.
- **A capture/scenario that changes viewport/theme must actually set it in the scenario** and declare why; do not inherit a developer machine default. Test the relevant state deliberately (keyboard shown, offline, draft, multi-currency, long note).
- **A driver using coordinates only is brittle**; prefer stable test id/role/visible label plus layout-independent actions. When a scenario changes layout, verify driver steps still target the intended control (check element tree) rather than relying on old coordinates.
- **A test that pins a phrase has not pinned the claim.** Assert the claim/absence pair, and when two docs/screens carry it, pin their agreement. After a rename, grep old literals in tests/scenarios and re-point them.
- **A capture/suite outside the gate rots silently.** Update visual specs/scenarios in the same stage; run `just mobile-visual` at phase end when screens changed. Retiring a suite orphans coverage living only in it — move what matters into the gate and record the rest in gaps.

## The harness's environment

- **The developer's `.env` is a harness default, and an unset optional config decides what a test asserts.** Pin every optional configuration a suite's meaning depends on in the shared test config/module (server URL/port, test DB name, tokens with test origins, offline flag, timezone, theme). Tests read explicit test config/env, never the owner's `.env` or ambient shell secrets. A test suite that depends on a variable should fail clearly if missing, not silently switch behavior.
- **A new precondition breaks harnesses CI does not run.** If a change adds something a person must do before the product starts (a migration, a required env var, a token registry origin, a reverse-proxy route), every harness launching a real instance must seed it. Run suites outside CI before release, not inside it.
- **Test token/sign-in flows like a new actor**, with no saved credential. Cover missing token, wrong token, revoked/read_only token, mismatched origin, missing/invalid MCP origin fail-fast; a local machine with a valid dev token can pass a broken auth path. Use dedicated test tokens/config only.
- **Nothing else touches the gate's data while it runs.** Run DB/headless/sync suites one at a time: they share Compose services/test databases/fixtures and reset what tests own. That includes a parallel agent driving the same dev DB and a background worker acting on fixtures. Heavy suites one at a time; a failure from overlapping runs is rerun alone before counting as failure/flake. **A deployed worker never stops**: before first deploy running one against development's database, scope it away from fixtures or give suites their own database; until then suites' setup must fail loudly when anything outside claimed a fixture.
- **Never test against production data or with production credentials.** Use development Compose/dedicated test data/temp SQLite; only `just server-smoke <url>` touches production and writes nothing. No authenticated smoke with real user credentials.
- **A transient control is worse than an absent one because its passing run is the one you quote.** Re-verify hardening/route/token checks after every deploy; the local gate has no edge.

## Generated files

- **A generated file can arrive broken from the tooling that wrote it.** Each layer (shell heredoc, interpreter string, file) handles its own escapes/encoding and can rewrite silently (e.g. `\b` becoming backspace). Generate through the fewest layers that will do — the file-write tool, not a shell into an interpreter. Prefer pins whose natural form is positive (`toEqual([...])` fails loudly on `[]`). Read the bytes produced (`od -c` on the line) when suspicious.
- **Commit messages go through a heredoc (`git commit -F -`), never `git commit -m "…"`.** Backticks inside `-m` are command substitution: the shell runs the word and replaces it with output, usually nothing. The text vanishes silently and can't be fixed after push without rewriting history.
- **A generated or vendored copy is checked against its source by the build/suite** by hash, so a stale or hand-edited copy fails before a misleading green.

## Reporting and evidence

- **Read every exit code from the log, never the notification.** A background wrapper can report exit 0 while the inner command failed.
- **An inherited report is a claim, not evidence.** Re-run the gate yourself before repeating a count; take the release subject from git.
- **Every preview/go message names each suite that did not run** with reason and what unblocks it. Counts alone can read as full coverage.
- **The coverage map is written by whoever ran the gate, and by nobody else.** Builders record only actually-run suites with limits/logs; coordinator checks logs before keeping lines and writes full gate evidence from own run, never editing numbers.
