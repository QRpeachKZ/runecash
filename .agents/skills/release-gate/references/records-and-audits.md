# Release records, audits and document linkage

## What gets recorded where

| Record | Location | Holds |
|---|---|---|
| Plan & status | `PLAN.md` | Milestone M0–M3 status, current stage/phase, done-when, evidence, next steps; at most three status lines mirrored in `AGENTS.md` |
| Decision log | `docs/decisions.md` | Architectural/process decisions, accepted risks/limits with revisit triggers, open questions; dated |
| Handover | `docs/handover.md` | Current-session objective/evidence/left/open/next; rewritten in place |
| Release doc | `docs/release.md` (create at first release; or `PLAN.md` until then) | Branch/tag/deploy mechanism, release scripts/recipes, owner-kept steps, VPS update procedure, rollback outline |
| Coverage map | `docs/test-coverage.md` | Existing coverage, proposed tests, gaps, gate run records, post-deploy checks, journeys mapping, headless Rune visual/two-halves evidence (`test-harness/references/coverage-map.md`) |
| Release history | `PLAN.md` section or `docs/release-history.md` once long | One dated section per release, newest first, headed `## Release <tag>`; receipt, never rewritten |
| Audit/check records | `docs/audits/<date>-<scope>.md` (or README/decision log while no dedicated dir) | What was checked (security/performance/docs checks/dependency advisories/restore drill), scope/commit, findings & disposition, accepted risks (dated), evidence paths. Full raw reports may stay in gitignored `reports/`/outside repo |
| System docs | `docs/architecture.md`, `flows.md`, `permissions.md`, `variables.md`, `automation.md`, `cron.md` | Current intended/actual system state produced by `shipping-artifacts`/`document-app` |
| Agent instructions | `AGENTS.md` | Entry rules/router/model routing/human boundaries; short |
| Release log / environment events | `docs/release-history.md` or `docs/environments.md` if created | Migrations applied to production, rotations, each container/runtime deployed outside main update with commit/image built from, backup/restore drills |

## Release history format

One section per release, newest first:

```markdown
## Release <tag> — <YYYY-MM-DD>

**Shipped:** <sentence or two: what owner received in server/mobile/migration utility.>

**Database:** <migrations applied to production, target/command evidence, backup/restore check, migration window. "none".>

**Rounds and gates:** <just gate exit/counts with log paths; independent review round numbers, reviewer model/family/isolation caveats, findings fixed/accepted with disposition; accepted Lows/backlog entries; owner acceptance; docs/audit/advisory records.>

**Rules it taught:** <each already moved into AGENTS.md/docs/skills with pointer, or "none".>

**Evidence:** <coverage-map section/run records; commits/build identities for server containers, mobile build, MCP configs/token registry changes; smoke output; code-and-schema probe route/status.>
```

A receipt, not a summary: dated, with refs, never rewritten. A correction goes in as a dated correction beside the sentence it corrects. History exists so a session needing the story goes looking and one that does not never pays for it.

At each release, move previous release narrative out of `PLAN.md`/`AGENTS.md`, keep only the rules it taught in `AGENTS.md`/docs; read `AGENTS.md` top to bottom (`agent-instructions` § The release pass) and route obsolete parts for owner removal.

## Audits and checks — how to record

- **First release / whole-repo audit:** run `.agents/skills/code-review/SKILL.md` with correctness/performance/security dimensions as appropriate on the whole repository; run `document-app` check mode + `intended-vs-implemented`; check dependency advisories (`cargo audit`, `pip-audit`/lockfile audit); inspect reverse-proxy/Compose/secrets/.env.example/permissions/agent origin & read_only surfaces; inspect backup/restore posture. These are extra steps, never replacement for independent review; audit fixes get fresh independent review round.
- **Later releases:** check changed surfaces; propose full audit after large refactor/contract change or on owner request. Record declined passes as declined.
- **Record each check's scope (commit/range), date, method, findings and disposition.** A finding above Low must be fixed or explicitly owner-accepted (security / data-loss / origin-permission findings cannot be accepted as Low forever; critical/high fixed before release). Low findings go to backlog/decision log with revisit trigger.
- **No inapplicable compliance checks:** RuneCash has no public sign-up, multi-tenant workspaces, payment or subscription flow, analytics tracking, email marketing, SEO pages or separate terms-of-service deliverable. Do not invent those boxes; if a doc mentions a non-goal from `DESIGN.md` § 1, treat as out of scope. The applicable operational concern is data protection of the owner's financial records, backup/restore, secrets and VPS exposure.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/checklist.md` | promotion preconditions, go/no-go, promote/migrate, verify, tag/record, release-history format, manual review | before any promotion; posting go/no-go; after deploy/update |
| `references/runbook.md` | any release as one logged checklist: scripts, clean candidate, live checks, review, pins, docs/bookkeeping, backend first, mobile release, after release | releasing multi-artifact/mobile/server/migration utility; writing operator scripts |
| `references/migrations.md` | server PostgreSQL + mobile SQLite migration rules/test evidence/invariants | before migration or mobile schema change |

Related skills: `independent-review`, `test-harness`, `code-review`, `document-app`, `intended-vs-implemented`, `ui-design`, `delegation`, `agent-instructions`, `shipping-artifacts`, `handover`.
