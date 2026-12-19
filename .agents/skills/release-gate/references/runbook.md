# Any release as one logged checklist

How to run a release that is more than one server deploy — a mobile app build/install, the migration utility, containers/MCP instances, a client and backend together — as one ordered list with evidence at every step. The server/VPS promotion (`checklist.md`) is one instance of this shape; here is the general one.

## One list, run with a log

- **The procedure is one ordered list in one place.** Each step names its command, what counts as a pass, and the evidence it leaves — a SHA, exit code, report path, build id. Reasons live elsewhere and are followed when a step surprises you, not instead of the step. A procedure spread across five files gets run from memory; keep the release list in `docs/release.md` or the release plan and route it from `AGENTS.md`.
- **Run it with a log.** Copy step numbers into a `Release run — <version>` section of the release plan (`PLAN.md` or linked doc) and tick each with evidence. **A skipped step is written down as skipped, with reason.** Close the log with versions, SHAs, evidence paths and every skip.
- **When a step proves wrong or missing, fix the list in the same pass.** That keeps it current.
- **If a script exists for a step, use the script.** A script encodes procedure; an agent who reinvents a step gets it subtly wrong. A guard that makes the wrong artifact unbuildable is the backstop, not the rule.
- **A script the release calls refuses what it does not read.** Each command accepts only options it reads — its own list, not one shared by every command — and refuses the rest before doing anything; a dry run is a command of its own, never a flag a command might ignore. A configuration that names no target is refused, never defaulted to production. A refusal names a bare flag and never echoes its value. A status command reads a not-ready answer (non-zero/503 body) rather than failing on it, because not ready is when it is needed.
- **Who decides.** The owner decides *that* a release happens — explicitly; an authorization is spent by the release it authorizes — and any version beyond a patch. Everything else in the list is procedure and runs without asking. **Never infer a go** from an ambiguous reply ("ok", a thumbs-up, silence); when unclear, ask, even for "it's only the server/mobile".
- **The version is a patch unless the owner said otherwise.** Test for minor: users gain something they could not do before, not how large/visible the diff is. (`2026-08-24`, a minor was spent on a refinement making the next real one say less.)

### Scripts

Reinventing a step can change what ships. On the first manual release, record commands and evidence in the release doc. On the second, script them and route the command from `AGENTS.md`/`justfile`; apply `agent-instructions`. Run the script only after the owner's clear go authorizing that release. The doc names the steps the owner keeps.

- **A release script refuses every option it does not read.** Name no target by default. Never echo a flag's value. An ignored `--dry-run` deploys for real.
- **Read exit codes from logs**, never background notifications.

## A. The candidate is finished

1. **Trees clean and pushed, read rather than assumed.** Read `git status --short` and `git ls-files --others --exclude-standard` before staging; never `git add -A` blind. Anything machine-specific or agent-local not ignored (local tool permissions, agent scratch output, `.env`, build artifacts, `reports/`) goes into `.gitignore` in same commit — in a public repo a stray file is published, not just committed. A generated/vendored copy is compared with source by hash, never by eye.
2. **Live checks at the candidate commit**, when the product drives a real external system/model/CLI (e.g. optional Hermes agent live check against test API/MCP, migration utility against a real export fixture, real VPS smoke). They may cost time/money or need real services, so they sit outside the gate (`test-harness`):
   - Name the cheap models/scenarios up front; a guard refusing an unnamed model makes capability read not exercised — the guard working, not product failing.
   - The pass is exit code plus a person's reading. Every unhandled entry in report explained; every render report read/judged. "The model did not do the thing" is a re-run of that scenario, never a pass.
   - A finding triaged as pre-existing accepted inside the check's own table, marked as accepted gap with backlog entry; stays visible in reports and stops failing runs. Accept only a product's own limit, and only where its scenario still runs assertions after it. Anything not accepted blocks release at its gate, including known false failure: fix check and rerun before release (`test-harness`).
   - When the vendor tool/framework version the product drives changed since last release, run the full live suite, not partial.
3. **The full-range independent review**, every area the release touches, ranges computed from git off the last release (`independent-review`). Fresh clean session, preferably another model family, given brief + diff/range + `independent-review/SKILL.md`; no builder context; successful read evidence; record reviewer model/family/what couldn't be switched off. **A round that ran out of room/turns and reported nothing is a failed round, not clean**: split subject/give a fresh session a fitting scope. Re-run after fixes.
   - **Before hardening anything a round calls a security boundary, write one sentence: if this is wrong, who can do what, and the damage is what.** When the actor is the user themselves on their own single-owner data, it is a scoping/presentation rule, not a security boundary: build the cheapest thing right in steady state. A rule that partly applies itself (idle timer/heuristic/derived timestamp) cannot be a boundary because access changes with nobody acting. Repeated findings in one mechanism are evidence about requirement, not code. Compare where complexity lands against what it prevents: machinery in the path deciding whether core action runs costs more than a cosmetic outcome is worth. (`2026-08-10` remote-control: "archived projects unreachable remotely" treated as permission against owner's own signed-in device; seven implementations/six rounds produced thirteen findings, seven High, each introduced by previous fix; replacement filter removing 331 lines.) Rest of triage is `independent-review` § Triage.
   - **A product's first release then runs the applicable audits** (`SKILL.md` § Checks and audits): security/performance checks, dependency advisories; fixes get a fresh round; records committed before pins/publish. Full raw reports gitignored.
4. **Pins, by kind.** A version pin that is only comparison point ("an update available") takes version live checks ran against. A pin that selects what an installer/image downloads is a change of its own with its installer tests, never a release-day bump. Record both in the log. Server images/dependencies pinned by digest/lockfile as appropriate; mobile release builds pinned to reviewed tag/commit.

## B. Docs and bookkeeping — one pass, then one review

5. **Docs-staleness, every release-facing document:** README, `AGENTS.md`, `DESIGN.md`/`docs/` architecture/flows/permissions/variables/coverage, `PLAN.md`, `docs/release.md`, `docs/automation.md`/agent card, package manifests' description/metadata. **When release changes a state every doc describes** (production exists, service moved, capability live), grep for phrases of old state and fix them in one pass, not line by line as reviewers name them (`checklist.md § 1`). Generated docs are regenerated, never hand-edited; a test holds committed file equal to generator output where practical. Re-read user-facing copy/agent instructions against what ships; a drifted promise/false agent claim is worse than missing text.
   - **Then one independent docs round, with one question: which sentences assert behaviour the code does not have?** Name the range, say it is documentation only, exclude prose you would have written differently and omissions that do not mislead. A document is a promise; a confidently wrong sentence is worse than a missing one. A rewrite inherits claims it does not examine — check restated sentences too.
6. **Changelog/release notes and version**, terse (what shipped, what DB/config changed, what's pending/impossible, rollback notes).
7. **Backlog/plan sweep: close every entry the release resolved.** Strike heading with version it shipped in, say what shipped and where it lives, keep original diagnosis underneath, never delete entry. **Check its premises, not only status**: stale premise survives fix and sends next reader to plan against a world that no longer exists. Close entry in commit that fixes it; sweep is backstop. **Entry whose revisit trigger this release fires is acted on, or re-set with new trigger and reason** — a trigger left firing is a deferral nobody decided.

### Publishing copy and authorship

- **A leak check runs on the outgoing ref.** When public repository must exclude content (secrets, private info, real owner data, unrelated agent scratch), check whole ref rather than bare diff. Then read what you push. Never push `.env`, real database dumps, tokens, personal financial data.
- **A generated listing/artifact is never hand-edited.** Change generator, test equality.
- **A contributor's commits keep their authorship.** Preserve through release.

## C. The backend/server first, whenever the mobile client needs anything new from it

- **A mobile build relying on new server behaviour is not published/installed as a release until the server carrying it is in production** — not merely on main or a dev deploy. A server predating a new message drops it silently: no error, data never arrives.
- **The other direction is a contract: every server release stays usable against the last published mobile client.** Protocol changes (`contracts/sync-protocol.md`, domain/snapshot) are additive; the client gates a new affordance on having received what feeds it (capability detection), never on a version number, and degrades rather than rendering a control the other side cannot answer. Do not bump a protocol version to protect an ordering you control: **order the release, don't break the contract.** The compatibility harness is in `test-harness` (`references/harnesses.md`, frozen-fixture compatibility suite).
- **The order:** server gate → dev/local Compose verification → smoke → production promotion → every server runtime the push does not build brought current (containers/MCP instances) → production smoke → mobile release tests → mobile tag/build/install → record. Record both tracks' commits with any cross-track result.
- **Promote by fast-forward, never through a merge commit on the deploy branch.** A merge commit on prod branch breaks fast-forward invariant, next promotion can no longer fast-forward.
- **An unauthenticated smoke cannot see the authenticated mile.** After a deploy touching sync auth/token/origin/device admission, run an authenticated canary using dedicated test token/device, write-free/safe. Never real owner credentials in a smoke script. A dev environment with different identity/token setup is not evidence about production's auth — say so rather than implying green dev means green prod.
- **Shared contracts across tracks:** keep `contracts/` canonical; a contract change bumps the agreed version and requires both tracks' agreement before builds start. Probe existing mobile parser before widening a server response; if client would reject it, ship client tolerance (ignore unknown fields where contract allows) before server widens. Both tracks' contract tests run in `just gate`.

## D. The client mobile release (Rust/Rune)

- **Leak/secret check on outgoing range/artifact.** Check secrets/tokens not bundled, no owner real data in fixtures/screenshots, no debug build leftovers; read what you push/publish.
- **Run suites CI does not run before release script, not inside it.** A broken harness found there costs a harness fix; mid-release costs a half-run release.
- **Release script/build** runs the gate (`just gate`, headless scenarios/visual release set where applicable), builds mobile artifact from the reviewed tag/commit, embeds verifiable version/build id, tags, attaches/publishes artifact this run produced, never leftover. Build release artifacts **from the tag**; test branch-built artifacts before tagging — tag build isn't substitute for testing.
- **A release with several artifacts is finished only when every one is attached/installed.** Read the release asset list and installed surface identity; a dispatched build that "read like done" is not evidence.
- **Publishing/install is not availability.** A store/install pipeline may scan/delay. Poll for version/build id; never infer from timestamp; never announce as live/ready until it serves/installs the version. If distributing to owner's phone, provide exact install steps and expected build id and confirm owner device carries it before calling ready.
- **Mobile SQLite migration safety** per `migrations.md`: tested on populated previous schema, additive/compatible, snapshot round-trip; if rollback is impractical, state forward-fix plan and backup/export path (snapshot export) before update.

## E. After the release

- **Deferred deletions only once installed artifacts no longer depend on them.** A published listing/guide can reference repo files/URLs; deleting/renaming breaks live docs after release with nothing local noticing. A test fails on dangling image/file reference in release docs/listing sources where practical.
- **When the product updates installations already in the field (owner phone/VPS), getting release onto them is part of release — verified by reading the installation, never the rollout tool's summary.** "Scheduled" is not "done". Grep installed bundle/container image/health build id for a string the release deleted: absence proves new code installed, which a version file alone doesn't (same probe as `SKILL.md § Verify`).
- **A machine set up by hand is not evidence about the image you ship.** When a release adds something the shipped image/installer must contain, the release changes the image; dev machines installed by hand pass every test while shipped image lacks it. Verify inside the container/image.
- **A public comment/issue describes nothing unreleased in present tense.** Committed is not done; say "will be in <version>", future tense. If issue tracking is used, sweep open ones, read threads, credit fixed ones appropriately; an issue is done only once fix is installable/servable on the surface reporter uses. Never `Fixes #N` if that closes on merge before release.
- **A reopened issue means the fix addressed a different cause.** Confirm diagnosis against reporter's configuration, not only your reproduction.
- **A contributor stays visible as contributor.** Merge so their commit survives identity; adjust with commits on top; if history must be collapsed, carry `Co-authored-by:` with their address; never re-implement a PR as your own change. **When merging a contributor branch, read the diff — never take `--theirs` wholesale on shared docs.**
- **Close the log.**

## The marketplace/public skill-source branch

Not currently used by RuneCash; if repository skills under `.agents/skills/` are ever served from a branch or published, treat that served branch as production: keep next-release work elsewhere, move served branch to reviewed commit only at go, tag its head. No harness-specific manifests are added by this repo.
