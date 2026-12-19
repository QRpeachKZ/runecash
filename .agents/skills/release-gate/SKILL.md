---
name: release-gate
description: "Before 'push it', 'ship it', a VPS deploy, release or 'готово?', or calling a stage/phase done: the gate, the owner's preview, go/no-go, promote, prove it serves, roll back. RuneCash stack: Rust/Rune headless + FastAPI/PostgreSQL/Docker Compose/MCP; uses root just runner."
---

# Release gate — how a change ships

A release is a decision: **the owner says go; the agent supplies the evidence.** This skill defines the evidence needed at each shipping step, the promotion procedure and how to prove the reviewed build serves.

**The product's own instructions come first.** Use `AGENTS.md`, `PLAN.md`, `docs/decisions.md` and the repository's actual `justfile` recipes, taking these rules as defaults where they say nothing. **Human-only boundaries from `AGENTS.md` § 6 always apply:** secrets/`.env`, Docker deploy on VPS, production DB migrations, final acceptance of review findings, and owner go/no-go.

**On another stack, keep the principle and swap the mechanism.** RuneCash mechanisms: `mobile/` (Rust, SQLite WAL, Rune UI verified via headless Rune), `server/` (FastAPI `runecash_api`, PostgreSQL, `runecash_mcp`, Docker Compose, reverse-proxy on VPS), shared `contracts/`, root `justfile` (`just gate`). No web-browser deploy pipeline or hosted preview service is assumed.

## Two branches, named once

**Name the product and deployment branches in a release doc** (e.g. `docs/release.md` created at the first release, or `PLAN.md`/`docs/decisions.md` until then). Write their real names there at the first push, and nowhere else.

- **Land stage work on the product branch.** Default name: `main` (or the repository's actual default branch).
- **Move the deployment/production branch only by fast-forward after release approval.** Default name: `prod` (the VPS updates only from a reviewed, approved commit on this branch or a release tag; if the project instead deploys from tags, name the exact tag scheme in the release doc). Require the local gate, independent review and owner's go first.
- **Treat product-branch pushes as deploys until the deployment branch exists** — i.e. avoid shipping from an unreviewed tip; keep stage commits local or on a non-deploying branch until the phase clears. A push to the deployment branch or a VPS update is a release.

When uploading a working tree or running a local scheduled job that code serves, open `references/runbook.md`.

## The product's records

**Keep the release's evidence in the product's existing records:** `PLAN.md` (status/release history), `docs/decisions.md` (accepted risks/decisions), `docs/test-coverage.md` (coverage map), `docs/handover.md` during session work, and `docs/release.md` once branches/commands are fixed. See `references/records-and-audits.md` for formats.

## Stage and phase close

**Phase ends and deploying pushes require the full applicable gate.** Apply `.agents/skills/test-harness/SKILL.md` to compare `justfile` recipes with the suite contract. `just gate` is the single entry point once M0 creates it. The owner decides any narrower gate; record the choice in `PLAN.md` with its reason and revisit trigger.

**Close stages with coordinator checks, reserving the full process for phases.** The coordinator runs touched and new tests, or checks a builder's evidence of them (`delegation` § When it comes back), and confirms changed journeys' headless Rune/API scenarios. Tests and corrected docs land with the change. Read the diff and run the router rows it matches (apply `agent-instructions` for those checks). An edited test, gate recipe or instruction file needs its reason, so a change cannot loosen the check that judges it. For mobile screens, the coordinator inspects rendered headless Rune frames and element tree at supported phone widths and themes; the builder never substitutes for that look. A stage owes no mandatory full gate, fresh review or full docs regeneration, but its done-when must hold from coordinator evidence or the plan states what keeps it open.

**A change confined to wording, labels or links may skip the round, with the owner's agreement.** Propose it for a phase or deploying push only when logic, data, permissions and contracts stay the same. Copy that makes a factual claim keeps its round: what the product does, a threshold, a citation, how a method works, legal/financial wording. Apply `independent-review` for the author's checks of copy pins, lint/typecheck, and rendered text (headless Rune element tree + frame for mobile; response body for server). The full applicable gate and production promotion review still run.

**Finish phase checks in order before closing with a push and preview.**

1. The coordinator runs the full applicable gate (`just gate`) on the finished phase, reading exit codes from logs.
2. The coordinator explores added/changed mobile journeys and affected screens as rendered via headless Rune (PNG frames + element-tree geometry), and checks server/agent journeys through real API/MCP tests. Apply `.agents/skills/ui-design/SKILL.md` § Visual and scenario checks. For a new or materially changed journey, a kit change or owner request, also run the screenshot critique and scored audit. Fix visual defects before the review series.
3. For each new or materially changed journey, apply the newcomer pass (`ui-design/references/review.md`). Fix findings above Low before the review series and list Lows.
4. Apply `.agents/skills/document-app/SKILL.md` in check mode. It reports disagreements without rewriting docs. Also check `intended-vs-implemented` where docs define boundaries/permissions/agents.
5. Apply `.agents/skills/independent-review/SKILL.md` to the whole phase and run fresh clean-session rounds until the bar holds, subject to the wording exception. Use a fresh clean session, preferably another model family, given brief + git diff/range + `independent-review/SKILL.md`. List Lows for the owner. If a fix followed the last full gate, rerun the full gate on the cleared state. A resulting fix needs another fresh round. Earlier phase series never replace the first release's whole-product review.
6. Where the branch deploys, push the cleared state to close any series. Before hosting, keep the state local or on a branch that does not deploy. From the first deploying push onward, keep stage commits local or on a non-deploying branch until the phase's closing push. An advisory stage round can overlap the next build in a separate worktree for sync/migration/origin/permission risks and clears nothing.
7. Offer the owner a closing preview (§ The owner's preview): headless Rune PNG frames + element-tree dumps + scripted flows with expected results for mobile; local Compose instructions + API/smoke checks for server/MCP. Name the state it shows and how it cleared the gate. Record whether the owner tried each visible phase separately from its completion.

## Deploying pushes and production promotions

| Moment | What it owes |
|---|---|
| A push to a branch that deploys (or a VPS update rollout) | The full applicable gate (`just gate`) and a clean independent review round covering everything the push adds, subject to the wording exception. **The push closes that round.** Pending migrations are applied to development first (production only at promotion after go). **"Just push it" is a go for the push it names**: name back, in one line, any of these still open rather than pushing past it. |
| **A promotion to production (VPS deploy / mobile release)** | Every precondition (`references/checklist.md`), then owner go/no-go, promote/update, verify serving. **Going live is the first promotion** (`references/go-live.md`). |

## What counts as evidence

- **Read the exit code from the log, never the notification.** A background wrapper can report exit 0 while the inner command failed, so read the command's code from its log rather than the notification.
- **An inherited report is a claim, not evidence.** Run the gate yourself before repeating a count, and take the release subject from git.
- **The coverage map is written by whoever ran the gate, and by nobody else.** A builder records actual runs and limits. Read every line it adds. Keep a builder's line, red or green, once you checked its log (`delegation` § When it comes back), and write the full gate's evidence from your own run, rather than editing its numbers. Apply `test-harness` for the map's format.
- **A delegated diff is unreviewed code.** Read what comes back before believing it; nothing delegated ships or deploys without independent review, the wording exception aside. Keep product decisions, review-finding acceptance (owner's final call) and stage-completion judgement with the coordinator. Keep operational changes too: deploys, applied migrations, pushes, workers, provider/VPS settings, secrets, including development operational changes, plus production credentials. Builders run development suites within their brief's boundary. Apply `delegation` for boundaries and parallel track isolation.
- **What was left out is stated, not hidden.** Record preconditions the owner waives as waived, never ticked as completed.
- **A caveat is a claim about the world, and gets checked like one.** Before saying something has not happened, was not tested or still needs doing, find where its evidence would live and look. Caveats can sound humble enough to escape verification, yet wrong ones still cost the owner's time.
- **The gate is the exit code, not printed counts.** Printed passing counts can accompany exit 1 (`test-harness`).

## The independent review — mandatory at every release

**Review before every deploying push and again before production promotion.** Apply this however small the change and however green the gate; only the wording exception skips a deploying push's round. Before every round, apply `.agents/skills/independent-review/SKILL.md` § Reviewer selection and isolation and § Running it for the clean-session protocol, model-family preference/fallback, failed-round evidence and triage.

**Use a fresh clean session, preferably another model family.** Follow `AGENTS.md` § Model Routing for reviewer primary/fallback. The reviewer receives only the brief, `git diff`/range and `.agents/skills/independent-review/SKILL.md`, with read-only tools and no builder context. Use the recorded fallback without asking if the preferred model is unavailable; a fresh session of the builder's family can serve when no other family can run (record why). Never skip review. Record reviewer model/family, why it ran, and anything left enabled.

When no fresh clean session can be started, open `references/checklist.md` § Manual review; if none can run, stop the release and tell the owner.

**Compute review subjects from git and repeat until the bar holds.** Cover the whole unreleased range in round one, then only changes since the last round, with everything else as context. Fix what the bar names, rerun the tests each fix touches yourself or check a builder's evidence of them (`delegation` § When it comes back), then review again. Apply `independent-review` for full gate timing and recording accepted Lows. Stop only when the round has no INTRODUCED finding above Low after `independent-review` § Triage, and no High or Critical of any age remains open. Put pre-existing findings in the backlog/decision log with reason and revisit trigger. Fix High and Critical now, regardless of age. **Final acceptance of findings is the owner's** — present triage and recommendation.

## Checks and audits (adapted)

**Before a release, run the checks that match the changed surfaces** — extra steps, never instead of independent review:

- **Security/trust-boundary and performance checks** using `.agents/skills/code-review/SKILL.md` with `dimensions=security` and/or `dimensions=performance` on the release range (or the whole repo at first release / after a large refactor). Trust-boundary map: public internet → reverse-proxy → API/internal network; token registry `(origin, permissions)`; MCP instance origin; `.env`/secrets; DB internal only; mobile sync tokens/snapshot input. Record findings and fixes; fixes get a fresh independent round.
- **Docs vs implementation:** `document-app` check mode and `intended-vs-implemented`; mismatches fixed on the side the owner chooses. A stale doc is never deferred.
- **Dependency/security advisory check** where the ecosystem provides it (`cargo audit` for Rust lockfile, `pip-audit`/project tool for Python): read reachability; a reachable critical/high in runtime is fixed before release; unreachable/dev-only are listed and scheduled. Record what was checked or why not available.
- **Migration check:** see `references/migrations.md` and `references/checklist.md`.
- **Records:** keep audit records dated in `docs/` (or `docs/audits/` once established) once no finding above Low remains; full raw reports can stay gitignored outside the repo. Open `references/records-and-audits.md` for record shapes. No payment, analytics-tag or terms-page checks exist for RuneCash.

## Migrations: never rely on a push to apply them, or not to

Before a deploying push or promotion for code with database migrations (PostgreSQL server; SQLite mobile migrations), open `references/migrations.md`. Check the integration, the ledger/schema, backup and what must be applied before the push. Production PostgreSQL migrations and any irreversible data change require the owner's explicit go and a current backup; agents never apply them unilaterally. Mobile SQLite migrations must be safe on existing local data and tested against a populated database + snapshot import; a mobile release should not silently corrupt existing data.

## The owner's preview

**Offer the owner a look as soon as a phase's screens/tests run.** Before offering any stage preview, apply `ui-design` § The newcomer pass to screens with new or rewritten first-run/teaching copy, even if the owner defers reviews/tests. A person catches unclear destinations, look-alike choices, matters of taste and gaps in how the product frames what it teaches. Fixes made before the series save a round. Offer it in one line ("Если посмотреть сейчас, можно ускорить"), with flows to try as actions and expected results. Keep working while the owner decides. For RuneCash, do not expose public preview URLs casually; use headless Rune PNG frames + element-tree dumps + scenario scripts for mobile, and local Docker Compose instructions/read-only checks for server/MCP. Open a tunnel or expose a public preview only if the owner explicitly agrees; never expose agent endpoints/MCP publicly. Apply `references/preview.md`.

**Send the owner a preview after phase checks and any closing deploy.** Name the reviewed state it shows, or the state cleared under the wording exception. Provide the artifact paths (PNG frames, element tree, coverage map) and a short list of what to try with expected results.

- **List changed flows as actions with their expected results.** Example: "Add expense 320 RUB from card: Feed shows it under today, balance decreases by 320 RUB, Reports shows 320 in RUB only." Then state missing or unverified work and unbuilt features, naming the stage that brings each.
- **Every preview and go message names each suite that did not run.** Counts alone can imply the running app and real sync were tested. Example: "Mobile unit/integration and headless scenarios passed; PostgreSQL integration did not run: Docker Compose unavailable. Sync e2e not yet implemented (M2)." Name the reason and what brings each run back, even when the coverage map already records the gap.
- **Mobile preview uses headless Rune frames/tree/scenarios and viewport-accurate screenshots; if the owner runs on their device, give exact build/install steps.** Server preview uses local Compose; do not share VPS development URL publicly without go. Apply `references/preview.md`.
- **Keep owner feedback in the phase currently in flight.** Fold feedback that arrives before the series into the phase before review starts. Make later feedback stages of the phase in flight and review fixes like any other change. Keep building while a preview is pending. Track whether each visible phase was tried.
- **Keep building while the owner decides whether to try a preview.** Design direction, artboards, options, financial copy and release go remain owner decisions. The release go message names every visible phase the owner has not tried.
- **"Ready to test" means installed on every surface the owner holds, with nothing for the owner to do first.** When a change reaches an installed mobile app or a running VPS service, give the exact build/install or update steps and say which surface carries which build and what needs restart/reload. Apply `references/preview.md` § Promotion and installed surfaces.
- **Explore changed screens and affected shared surfaces at promotion.** For a go-live or broad UI change, or a preview on an installed app, explore changed journeys at supported widths/themes and data states.

## Verify — the build serving is the one you reviewed

Commands and record are in `references/checklist.md § 4`.

- **First prove the new build is the one serving.** A failed build/update can leave the old deploy serving, letting checks pass against old code. Find something the diff adds and something it removes, then check both in the serving response/behavior. A cache holding two builds can serve an addition while a removal rules that out. For content probes or a build that changes no served bytes, open `references/checklist.md` / `runbook.md`.
- **Server/VPS:** verify `/api/v1/health` returns status, schema version, `server_time`; verify the running image/commit corresponds to the deployed snapshot (container image tag/digest or version endpoint built from the release commit; check `runecash-api`, `runecash-mcp-*`, `reverse-proxy` as applicable); verify DB schema/ledger matches migrations; verify `runecash-api` and MCP containers are healthy. When deploy serves code reading a database or changes Compose config, open `references/runbook.md`.
- **Mobile:** verify the built artifact comes from the reviewed tag/commit (version/build id embedded, install/publish only from clean release tip). If Rune headless tests/captures are part of release, rerun the release visual set on the release build and verify artifact paths/summary. For a manual device install, confirm the owner-visible build id/version changed.
- **Deploy/update only from a clean checkout at the release branch's tip.** Make every deploy/update/status command refuse any other tree or dirty state. A promotion does not move an operator's checkout, and "current" compares only with the tree running the check.
- **A deploy can change behaviour nothing in your diff touched.** Reverify hardening/security controls after every deploy: reverse-proxy route allowlist, TLS, token enforcement, MCP not public, DB not public. The local gate has no public edge. An unpinned dependency/image update is an untracked release input. When behavior changes without a diff, check versions/images before changing code. **A transient control is worse than an absent one.** Its passing run is the one you quote.
- **The smoke runs last:** `just server-smoke <url>` — `/api/v1/health` and edge/route checks, write-free. It refuses to run without explicit URL, never defaults to production.
- **Tag after the checks, never before.** Record results with the release.

## Any release, not only a server deploy

**Run each release as one ordered, logged checklist.** This includes mobile builds/installs, server containers, migration utility releases, packages, and clients with backends. Log each step's command, pass and evidence in the release plan (`references/runbook.md`). Record every skip with its reason; correct a faulty list in the same pass.

- **If a script exists for a step, use the script.** When running or writing a release script, open `references/runbook.md` § One list, run with a log.
- For a client with a backend, or shared contracts across tracks, open `references/runbook.md` § C (backend/server-first, additive compatibility, old client keeps working).
- **Nothing unreleased is described in the present tense.** Describe it as future work until it actually serves/installs.
- For a public repo/ref or contribution going out in the release, open `references/runbook.md` § D/§ E as relevant.
- **Backend/server first:** when `mobile/` relies on new `server/` sync/API behavior, do not publish/update the mobile build until the server carrying it is in production (or the contract compatibility rule applies). Protocol changes are additive; mobile gates new affordances on received data/capability rather than breaking old server; server stays usable with last published mobile client. Apply `references/runbook.md § C`.

## Never

Force-push the production/deployment branch · promote/deploy with an unapproved suite omission, a stale doc, or an unrun local gate · run any authenticated smoke/check with a real user's credentials · test against production data · apply a migration through an MCP server or agent tool · link the DB CLI to production incorrectly/default to production · deploy a runtime/container from a checkout that is not the release tip · hand-roll a step a release script encodes · infer a go from an ambiguous reply · deploy without the owner's explicit go · put secrets/`.env` into Git, chat, logs or artifacts · expose agent API/MCP/DB publicly via reverse-proxy · publish a mobile release reliant on server behavior not in production · announce an installed mobile build as ready without giving install/update steps and build identity · run unverified changes in production as a test.

## A promotion, in order

1. **Complete every precondition with evidence.** Use `references/checklist.md § 1`.
2. **Silence is not go.** Post the go/no-go with checklist, evidence and one paragraph (`§ 2`), and get the owner's answer explicitly in chat.
3. **Back up and migrate production before promoting by fast-forward** (for server DB changes): take/verify a backup, apply pending migrations with the named production connection/target and approved command, reread the ledger/schema (`§ 3`). Never let an automatic startup migration surprise the owner; if the API auto-runs migrations at start (DESIGN.md § 8), confirm this behavior is intended/controlled and back up first, or run migrations explicitly before starting new containers if the deploy design allows.
4. **Verify the serving build, schema and runtimes before tagging and recording.** Check every runtime/container and mobile build (`§ 4`).

When rolling back code, schema, a container/config or a key, or when adding guards or hosted CI, open `references/go-live.md`.

## How you can tell it worked

The reviewed commit serves on the VPS (and, if released, the reviewed mobile build is installable on owner surfaces), beyond the deploy log; the post-promotion checks passed; migrations/backup are recorded; the owner gave explicit go after the preview; coverage map/release record has evidence and every missing suite named.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/checklist.md` | § 1 preconditions, § 2 go/no-go, § 3 promote/migrate, § 4 verify, tag/record, release history format, manual review | before any promotion; posting go/no-go; after deploy/update |
| `references/runbook.md` | any release as one logged checklist: clean candidate, live checks, reviews, pins, docs/bookkeeping, backend first, client/mobile release, after release, release script rules | releasing server/mobile/migration utility; a release with more than one artifact; writing operator scripts |
| `references/migrations.md` | PostgreSQL server migrations + SQLite mobile migrations: ledger, dry-run, backup, forward-only, compatibility, snapshot; production go | before deploying a migration or mobile schema change |
| `references/go-live.md` | first VPS deployment/go-live, Docker Compose + `.env` secrets + reverse-proxy/TLS + backups, rollback, guards/hosted CI | making RuneCash live for the first time; rollback; adding guards/CI |
| `references/preview.md` | early owner preview with headless Rune artifacts/local Compose; installed surfaces; mobile build identity; no public exposure without owner go | offering a preview; owner tries a phase; release on owner's device |
| `references/records-and-audits.md` | release/audit records, coverage map linkage, branch/tag/command records, avoiding stale docs | setting up release records; before doc checks; acting on audit recommendations |

Related skills: `independent-review` (review loop), `test-harness` (gate/harnesses/coverage), `code-review` (security/performance dimensions), `document-app` + `intended-vs-implemented` (docs checks), `ui-design` (screens/headless Rune), `delegation` + parallel tracks, `agent-instructions` (release pass on AGENTS.md), `shipping-artifacts` (core docs), `handover` (session/context).
