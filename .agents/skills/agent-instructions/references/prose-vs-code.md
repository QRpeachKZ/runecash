# Prose vs. code — where a rule actually belongs

**The test, before encoding any rule:** does compliance depend on an agent holding this sentence in working memory at the decisive moment? If yes, prose will lose — it is competing with everything else the agent has read — and the rule belongs in a **code path**: a required argument, a script, a validation, a check that runs.

## The evidence

An audit of an agent-run repository found that everything implemented as **code** worked and everything implemented as **prose obligation** decayed:

| Implemented as | Outcome |
|---|---|
| a reconcile script | backfilled faithfully, every time |
| a script that writes each item's record | recorded failures as diligently as successes |
| a *rule* to emit a record at ship time | failed 26 of 43 ships; a reconcile job silently covered for it |
| hit/miss verdicts, an obligation no script computed | blank on 28 of 46 rows |
| a retirement convention (move retired files to a folder) | zero such folders anywhere; never executed |
| an experiment tag, written into doctrine | seven weeks with zero treatment rows |
| required metadata fields on each record | 56 filled in one month, 1 the next |

The sharpest instance: a two-line code defect silently discarded arguments in non-interactive containers. The response was a *convention* in agent instructions telling future agents to pipe the message through stdin. The convention decayed; five weeks later the exact bug killed a scheduled job for five days, invisibly, because job failure alerts went through the broken path. **A confirmed code bug was answered with prose.** The patch was two lines.

**Writing it down feels like fixing it.** That is why the reflex is invisible from inside: the artifact looks like diligence — dated, well argued, filed correctly, and inert.

## So

- **Prefer the code path.** When catching yourself writing a rule to prevent a recurrence, ask what would make the recurrence *impossible* instead.
- **A confirmed code bug is fixed in code**, never answered with a convention for working around it.
- **When prose is genuinely the only option** — taste, judgment, priorities — keep it short, route to it rather than restating it, and expect it to need reinforcement.
- **A rule a test or script can hold gets one**, and the instruction file says what asserts it, so a reader knows the rule is held and where.

## What a code path looks like in RuneCash

Each example is a rule that used to be (or would have been) a sentence:

- **Domain invariant pinned in tests.** `amount_minor > 0` integer-only, UUIDv7 format, two-level category depth, forbidding cross-currency sums — validation in `runecash-domain`, SQLite/PostgreSQL constraints, and property/contract tests in `just gate`. The instruction file states the invariant and names the tests that hold it.
- **Origin and permission boundary held by code.** `runecash_mcp` sets `origin` from instance config with fail-fast validation and never exposes it as a tool argument; `runecash_api` derives `(origin, permissions)` from the presented token and rejects mismatches; `read_only` omits write tools from the MCP schema. Tests cover every path.
- **Agent status default in code.** Write tools default to `confirmed`; `draft` requires an explicit flag. Tests assert the default without the flag.
- **Snapshot and sync validation.** A validator in both tracks checks `contracts/` rules; golden scenarios in `contracts/` run through the gate; a test fails if either track changes a shared contract without bumping the agreed version and updating fixtures.
- **Environment schema.** Every variable the server reads has a placeholder in `.env.example`, a row in `docs/variables.md`, and a startup/build validation that fails when missing or malformed (and refuses to start if an agent token's configured origin disagrees with the token registry entry). The schema never prints secret values.
- **A gate that cannot silently omit a suite.** A `justfile` recipe or test checks that `just gate` invokes every required suite (mobile unit/integration, server unit/integration, contract scenarios, headless Rune scenario tests) and fails if a recipe stops calling one. Compare actual commands, including aliases, not comments.
- **Refusing wrappers.** Scripts refuse options they do not read, name no target by default (never default to production), and never echo a refused secret value. A dry run is its own command, not a flag a command might ignore.
- **A test that pins documented intent.** Tests assert that public exposure is limited to `/api/v1/health` and `/api/v1/sync/*`, that `reverse-proxy` routes nothing else, and that an MCP `read_only` schema has no write tools. Docs are checked against code by `document-app` check mode and `intended-vs-implemented`.
- **Instruction checks.** A small check can verify every skill referenced by `AGENTS.md` exists, frontmatter contains only portable `name`/`description`, and no forbidden slash-command or harness-specific fields slipped in.

When `AGENTS.md` states such a rule, it says what holds it: "the schema runs at boot; a contract test asserts it". The sentence then documents a guarantee instead of asking for one.
