---
name: start-here
description: "Where the work stands and what comes next in RuneCash: from a new idea, an agreed change, a bug, a stage or a release to the next step and skill. Use when the user says 'с чего начать', 'где мы', 'что дальше', 'start here', or names start-here."
---

# Start here — where the work stands and its next step

**Find where RuneCash stands and name the next step and the skill that does it.** This skill is started by name or by a natural phrase like *«с чего начать» / «что дальше» / «start here»*. Other skills in `.agents/skills/<name>/SKILL.md` start themselves when the work matches their description. The repository is harness-agnostic: no slash commands exist; name the skill and state what you have.

## Find what you have

### Establish the repository

Run `git rev-parse --show-prefix`. If this folder is the repository root, work here. If it is nested inside another repository, confirm with the owner before reading history or writing anything. Never initialize a repository in the home folder or over unrelated work.

### Read the current record

Read the user's request, then the repository record:

- `AGENTS.md` — entry rules, invariants, routing, human responsibility boundary;
- `DESIGN.md` — architecture, domain invariants, M0–M3 plan;
- `PLAN.md` — current stage, done-when, status and open questions;
- `docs/handover.md` — what the previous session left (if filled);
- `docs/decisions.md` — accepted and open decisions;
- `contracts/` — frozen specifications, if present (M0);
- `git status`, branch, recent commits.

A status line that disagrees with code is a claim; **code and Git win** (AGENTS.md § 3). Fetch remote state if a remote exists; show `git log --oneline HEAD..@{u}` (or `HEAD..origin/HEAD`) without pulling when the tree is dirty or has local commits. Pull only with listed remote commits, a clean tree, no local commits, and `--ff-only`.

### Choose the next step

| You have | Next step | Where the how lives |
|---|---|---|
| A new idea or product question | Research it and propose, interface first, with sources and decisions | `.agents/skills/propose/SKILL.md` |
| Product in use and new evidence (real usage, pain, missing workflow) | Propose again with observed evidence; update the existing record | `.agents/skills/propose/SKILL.md` |
| An agreed small change (say it in a sentence and check it in a minute) | Build it and verify it; no proposal or plan needed | `.agents/skills/test-harness/SKILL.md` |
| An agreed complex change, or a contract change | Write a short plan first (assumptions, phases, files, tests, acceptance); build after review | This skill § Plan; then `.agents/skills/delegation/SKILL.md` if another session builds |
| A bug | Reproduce it, fix it with a test that failed before the fix; after two fixes that pass and leave the symptom, stop and get one observation | `.agents/skills/test-harness/SKILL.md` |
| Delegating an independent track (`mobile/` / `server/`) or a task | Isolate branches/worktrees, write a goal-first brief, check evidence on return | `.agents/skills/delegation/SKILL.md` |
| A review request before a deploy/release, or after a fix | Fresh clean reviewer, no builder context, preferably another model family | `.agents/skills/independent-review/SKILL.md` |
| A release, VPS deploy, or "is this stage done?" | Gate, preview, go/no-go, migrations, verify serving; owner gives go | `.agents/skills/release-gate/SKILL.md` |
| The end of a session | Write a handover or build the session's learnings into the setup | `.agents/skills/handover/SKILL.md` · `.agents/skills/retro/SKILL.md` |
| An empty repository or first setup | Treat like a new idea; confirm `AGENTS.md`, `PLAN.md`, `contracts/` first | `.agents/skills/propose/SKILL.md` |

**Small changes stay small.** A copy tweak, a one-line fix with a regression test, or a straightforward mechanical edit goes straight to build and verification — do not route it through a proposal and a plan.

### Wire the process once

If `.agents/skills/` or `AGENTS.md` was just added or changed, apply `.agents/skills/agent-instructions/SKILL.md` once to verify routing, budgets and reachability. Check that RuneCash's invariants from `AGENTS.md` § 2 and `DESIGN.md` remain present and that no skill contradicts them.

## The lifecycle

### 1. Start
State what you have. Read the record above and name the next step using the table.

### 2. Proposal
For a new idea or a genuinely open product question, produce one durable proposal artifact (`propose`): evidence with sources and claim kinds, alternatives, jobs map, key screens, recommendation, open decisions and the weakest consequential assumption. For RuneCash, respect Local-First, single-owner operation and the existing domain invariants. Apply `.agents/skills/ui-design/SKILL.md` for any screen shown in the proposal.

### 3. Plan — complex changes only
Write a plan when the change is complex, touches `contracts/`, spans `mobile/` and `server/`, or changes data/permissions/sync. Open with key assumptions the owner should review:

- what the ask means in RuneCash and in this track;
- where a number, term or invariant in the ask is wrong or conflicts with `DESIGN.md`;
- what needs an owner decision;
- what to implement, each part with rough builder-hour size and whether it was seen in use, asked for, or assumed;
- any new mechanism (scheduler, timer, state machine, queue, migration, new agent token/origin) with its assumptions and a simpler version that still tests them;
- phases, when full gate/review run, the earliest point the owner can use it;
- how to test it, noting any test touching real VPS data or production credentials (runs only with the owner's go);
- acceptance criteria.

Keep the plan in `PLAN.md` or a linked doc so the next session can read it. Put phases, files/modules each changes, tests and acceptance in the repository; use the proposal artifact for visible screens or open choices.

If the plan shows the proposal was wrong, update the proposal first, then plan again.

### 4. Build
One session coordinates; another session may build when appropriate. **No session reviews its own work.** Tests and doc lines land with the change. At the end of a stage, the coordinator checks touched/new tests and the diff against the router rows. Apply `delegation`, `test-harness`, `code-review` and `independent-review` as applicable. Parallel tracks `mobile/` and `server/` stay isolated by branch/worktree (`delegation`).

Never put production secrets in the development checkout or an agent's environment. Secrets come from the owner; a secret that touched chat is rotated.

### 5. Review
A fresh reviewer in a clean session (preferably another model family) checks each finished phase and every deploying push/release. It never saw the build. Inputs: the task brief, the git diff/range, and `.agents/skills/independent-review/SKILL.md`. Apply `independent-review` for the round protocol, triage and stopping rule. Review again after every fix. Stop only when a round finds nothing introduced above Low and no High/Critical of any age remains; the Lows go to the owner without a line-by-line read.

### 6. Preview
Offer the owner a look as soon as a visible phase's checks pass. For `mobile/`, a preview is a set of headless Rune PNG frames plus element-tree dumps and scripted flow results (`.agents/skills/ui-design/SKILL.md`); for `server/`, local Compose plus a short list of API/smoke checks. Name what state is shown and which checks have not run. Keep building while the owner decides. Owner feedback before review joins the phase; later feedback becomes stages reviewed like any other change.

### 7. Release
Release only at the points the plan marks, following `.agents/skills/release-gate/SKILL.md`. Before a release the agent proposes optional checks; the owner chooses. Required evidence includes the full applicable `just gate`, clean independent review over everything unreleased, docs check (`document-app` check mode) and `intended-vs-implemented`, plus visual checks for changed screens. The owner gives explicit go in chat. Human-only boundaries from `AGENTS.md` § 6 always apply: secrets/`.env`, Docker deploy on VPS, production DB migrations, final acceptance of review findings.

### 8. Real use and the next round
Bring what actually happened in daily use back to step 1: what worked, what was abandoned, what took too long. Update the proposal/plan with dated observations. Do not invent metrics; observe real use.

## Sessions

- A new stage starts a fresh builder session; the coordinating session stays with the plan, decisions and contracts.
- Hand over when work moves to another session or agent: `.agents/skills/handover/SKILL.md` updates `docs/handover.md`.
- When the same friction appears twice in a session, run `.agents/skills/retro/SKILL.md` before closing.
- Standing model choices live in `AGENTS.md` § Model Routing; never assume another agent shares your model or context.

## How you can tell it worked

The owner knows where the work stands, which skill runs next and what they will be asked to check. Nothing was proposed or planned for a change that could be verified in a minute, and no secret or production action crossed the human boundary.
