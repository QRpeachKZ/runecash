---
name: agent-instructions
description: "Writing or restructuring AGENTS.md, adding a rule ('запомни это'), or after an agent ignored a rule it had: make each rule get met at the moment it applies. Use for 'обнови инструкции', 'добавь правило', 'agent-instructions'."
---

# Agent instructions — rules met at the moment they apply

**Meet each rule at the moment it applies.** A rule written down is not yet a rule an agent follows. This skill writes and maintains RuneCash's instruction file as the product grows, independent of any agent harness.

**Use the entry file to route every session's context.** `AGENTS.md` at the repository root is the canonical entry file. Any secondary pointer file (for example `CLAUDE.md`) must contain only a redirect to `AGENTS.md`, never a second copy of rules.

## Core principles

1. **The entry file routes; the depth lives where the moment sends you.** A rule the agent is not looking at when it acts does not exist for that act.
2. **Make rules that depend on memory at decisive moments into code paths.** Use a test, script, validator or required argument, because prose loses that contest. For RuneCash, `just gate` and contract tests are the natural code paths.
3. **Maintain the file at every release and fix every mistake with its receipt.** Maintain rather than accumulate rules.

## The shape: a chain, not a manual

Root routes to entry points; entry points route to operative files; operative files link to evidence. Each layer points down; none restates the layer below.

```
AGENTS.md (loaded every session)      — routes; holds only what every session needs
 └─ router rows: "when you are…"      — the rule that is easy to miss, and what to open
     └─ docs/, contracts/, skills      — procedures, domain depth, gotchas
         └─ evidence                   — test logs, measurements, decision records
```

- **Route, don't summarize.** Carry the one sentence that must be met at the moment and its pointer. A summary in `AGENTS.md` drifts from its source.
- **No workflow content duplicates upward.** When a procedure appears in two layers, the upper copy is wrong within a month.
- **Make every file reachable from the entry file the day it is created.** Route it from the matching moment or from the file that owns that moment.

## What RuneCash's AGENTS.md carries

`AGENTS.md` has these sections (see the current file):

- repository map (`DESIGN.md`, `contracts/`, `mobile/`, `server/`, `tools/`, `docs/`);
- non-negotiable domain invariants from `DESIGN.md` (Local-First, UUIDv7, integer minor units `amount_minor > 0`, strictly two category levels, per-currency accounting, open `origin` bound to token in the API registry, agent records `confirmed` by default);
- precedence: code/Git is truth over docs; docs are updated separately;
- routing table: natural trigger/intent → `.agents/skills/<name>/SKILL.md`;
- human responsibility boundary: secrets/`.env`, Docker deploy on VPS, production DB migrations, final acceptance of review findings;
- `## Model Routing` filled from the QA session and `docs/decisions.md`;
- at most three status lines pointing to `PLAN.md`.

**Keep the router keyed by the task the agent is doing**, using words a user would use (*«сделай ревью»*, *«чиним баг»*, *«пушим на VPS»*, *fixing a bug*, *touching sync/contracts*). The rule column holds the easy-to-miss rule in one or two lines; the Open column names the file or skill to read **before acting**. Several rows can hold at once; every new task opens its rows again, even a file read earlier in the session.

## Where each thing goes

| What | Where it lives |
|---|---|
| needed in every session, with no trigger that would send the agent looking | `AGENTS.md` |
| needed only when touching one area | that area's doc, routed from `AGENTS.md` on the day it is created; re-read at the start of every task that touches it |
| reusable method | `.agents/skills/<name>/SKILL.md` (agent-agnostic) |
| product facts, procedures, gotchas | `docs/`, `DESIGN.md`, `contracts/` |
| current status | `PLAN.md` (at most three lines in `AGENTS.md`) |
| decisions with options | `docs/decisions.md` (dated: options, choice, by whom, why, revisit trigger) |
| handover between sessions | `docs/handover.md` |
| receipts, measurements, test evidence | test logs outside the checkout; summary in `docs/test-coverage.md` or `docs/decisions.md` |
| repair whose compliance depends on memory | test, script, required argument, or `just gate` check |

**Script repeated product work and route each command from the entry file.** Procedures run by hand twice become scripts whose command sits in the matching router row. `just gate` is the single gate entry point once M0 creates `justfile`; do not invent parallel command sets.

## Always-on rules: an admission test and a cap

Admit only rules that must fire across every task after classification. Most rules wait for their router row. Each always-on entry passes every admission test:

- it fires after task classification, so no router row would catch it;
- missing it does material harm;
- there is evidence it was missed repeatedly;
- it fits in two lines;
- nothing mechanical can enforce it — if something can, it becomes code instead.

Keep the always-on list short (cap around ten bullets worked); a new entry replaces one.

## Budgets: every file short enough to read in full

- Keep instruction and area files short enough for a fresh session to read in full. Start with a word budget in mind; when a file grows, move depth to a routed doc or tighten wording without dropping conditions, exceptions or receipts.
- **One in, one out.** Every edit replaces or tightens before adding. Only the owner removes a rule's text. A move is not a removal — leave a pointer.
- **Give every added rule a receipt.** Record the date and what happened (or the owner's words and date) in the rule's comment or the owning doc. At release, put stale rules to the owner to keep or remove. Never retire a rule guarding secrets, production or an irreversible/outward-facing step for want of a new incident.
- If RuneCash later adds `budgets.json` and `scripts/check_budgets.py`, run it from `just gate`. Until then, apply the budget manually.

## Prose vs. code

**Ask whether compliance depends on memory at the decisive moment before encoding a rule.** If yes, prose will lose. Use a test, script, validation or required argument that runs. Read `references/prose-vs-code.md` for the test, evidence and RuneCash code-path examples (contract validators, env schema, gate scripts, review protocol checks).

## The working rules every RuneCash session carries

Each has a reason in `references/working-rules.md`:

- **Read `AGENTS.md` before the first plan.**
- **Apply skill defaults without asking.** Ask only when a choice needs an owner-only fact or when an irreversible/outward-facing action is involved. Questions about what the product should do are the owner's.
- **No play-by-play.** Plan, build, summarize once.
- **Commit messages go through a heredoc (`git commit -F -`), never `-m "…"`.**
- **A fix that carries an exclusion says in its comment why the excluded case does not need it.**
- **A comment stating an invariant about a value protects only its file.** List every route that can receive the value and check each.
- **When a flag's meaning widens, rename it to what it does.**
- **When the files are silent, apply skill defaults, then decide and report.**
- **Report a doc's disagreement with code you did not change.** The owner picks which side moves.
- **Include tests and doc lines in the change, never a later step.**
- **Code and Git are truth over docs; docs are updated separately.**

## The two passes

**Manage `AGENTS.md` without asking, except for removing a rule's text.** Propose removal; the owner decides.

- **Release pass:** read `AGENTS.md` top to bottom. Ask of each part: is it obsolete now code exists (name the test/doc that now holds it)? Does it belong in a doc with a pointer here? Is it needed every session, or only in one area whose router row should hold it? What did this phase teach the next session? Move status to `PLAN.md`, release narrative to release history. Route orphan files.
- **Mistake pass:** when missing or poor wording in this file caused a mistake, fix it immediately and include the receipt (date and what went wrong). Then ask whether the fix should be code.

**Keep status in `PLAN.md` and at most three lines in `AGENTS.md`.** Name the current stage, what is in production and what waits on whom, never the story.

## Writing a rule

- **Cite the violation before adding a rule.** A rule earns its place with evidence of a real failure.
- **Keep each receipt's date and what happened.** The reason is the sentence a later reader can check and find false.
- **Prefer replacing or generalizing a rule to adding one.**
- **Choose deliberately between a codifiable rule and a judgment principle.** Codify only when "is X present? yes/no" gives a useful answer.
- **Date platform-dependent facts** ("verified on", "observed") and correct the old line when it changes.

## When RuneCash writes its own skills

Keep repository skills general and harness-agnostic: no slash commands, no client-specific frontmatter fields beyond portable `name`/`description`, no vendor CLI names in cross-references. Product-only facts belong in this repository, not in shared skills. Update `.agents/skills/<name>/SKILL.md` directly and record the change in `docs/decisions.md` if it changes a standing rule.

## How you can tell it worked

A fresh session given only `AGENTS.md` — and the files its matching router rows open — meets each rule at the moment it applies. Every rule the file carries has a reason.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/router.md` | the router pattern, how to key and word rows, a starter router for RuneCash | writing or changing the router; a rule that was missed at its moment |
| `references/working-rules.md` | the working rules with their reasons and receipts | writing `AGENTS.md`; a rule here was broken |
| `references/maintenance.md` | the release pass and mistake pass, progressive disclosure, filing rules, memory graduation, orphans | a release; after a mistake; the file has grown; adding a doc |
| `references/prose-vs-code.md` | the test, evidence, receipts, and code-path forms for RuneCash | about to write a rule to prevent a recurrence |
| `references/agents-md-skeleton.md` | a RuneCash-shaped starter `AGENTS.md` | creating the file for a new repository |
