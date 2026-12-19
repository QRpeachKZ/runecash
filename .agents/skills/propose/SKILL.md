---
name: propose
description: "'У меня идея', 'стоит ли это делать', 'что дальше по продукту', 'propose': research the idea and propose what to build, with sources, key screens and decisions to review. Not for agreed changes or bugs."
---

# Propose — research an idea, then propose what to build

**Research the idea, then propose what to build, interface first.** The owner has an idea, or RuneCash in use needs its next step. Read what the owner shared, find what is missing, set the idea against that evidence and against the existing design, and propose something the owner reviews. This is a Local-First personal/OSS project: value is proven by real use and reduced friction, not by market claims or monetization.

**Every claim is a hypothesis with a source until observed in real use.** What comes out is informed hypotheses, never findings.

**This is not an interview.** Questions come last, and only the ones the evidence cannot decide.

**Not for an agreed change, a bug or a small UI change.** Those go straight to a plan or build, as does anything the owner has already decided and asks to have built.

**The owner decides; the agent owns the evidence.** The owner owns the thesis, scope, what gets built and when. The agent owns the evidence and the proposal artifact, and says plainly where the evidence and the owner's idea disagree.

## Steps

### 1. Read what was shared, then what already exists

Read all supplied notes, research, data, links, screenshots and alternatives, then `DESIGN.md`, `AGENTS.md`, `PLAN.md`, `docs/decisions.md`, earlier proposals and any real-usage notes.

**Use the repository's existing equivalent of a proposal.** Duplicated proposals lose decisions between them. Default location: a self-contained HTML file under `docs/product/` (for example `docs/product/proposal.html`); keep one durable record. On a rerun, start from the existing proposal (§ Running it again).

**Respect RuneCash's existing invariants and architecture.** Local-First offline behavior, UUIDv7, integer minor units, 2-level categories, per-currency separation, open `origin` bound to token registry, agent records `confirmed` by default, single server write point `runecash_api`, mobile track on Rust/Rune + SQLite, server track on FastAPI + PostgreSQL + Docker Compose + MCP. If the idea challenges one, name it as an explicit decision with consequences, not a silent change.

### 2. Research what is missing

- **Research up to five alternatives the owner actually uses or could use, including doing nothing.** Include substitutes such as spreadsheets, manual workarounds or existing trackers, keeping them distinct from direct tools. Record each alternative's benefit and shortfall with a source.
- **Gather evidence from real use when available.** Owner observations, logs, exported data, prior attempts, issues. Each quote or observation has a source and date. Do not infer willingness to pay or prevalence from anecdotes.
- **Every source gets its address and the date it was read.** A claim without a source is your own inference.
- **Check feasibility before drawing screens.** Verify what may not exist or may not be allowed — platform/API limits of `anomalyco/rune`, SQLite/PostgreSQL constraints, snapshot format compatibility, token/origin security model, Docker/VPS constraints. Say what you checked.
- **Check the shared-contract impact.** If the idea changes data shapes, sync, snapshot or MCP tools, say which `contracts/` file and both tracks are affected.

### 3. Mark every claim by kind

| Kind | Example | Used as |
|---|---|---|
| Observed fact or reported behavior | measured offline latency; a log line; a real export showing rows | evidence, with source and date |
| Owner constraint or preference | "только офлайн", "без веб-версии", "хочу ввод за 5 секунд" | a decision: recorded, not argued with |
| Agent inference | "users will prefer X because Y" | marked as the agent's, with the evidence it rests on |
| Unsupported assumption | "this will halve entry time without practice" | named, and tested before anything rests on it |

- The owner's preference is a decision; the owner's assertion about outcomes is a hypothesis. Say so.
- A competitor's marketing is evidence of positioning, not capabilities or outcomes.

### 4. Propose

- **One direction when the evidence clearly favors it; two or three with trade-offs when the choice is real.** Inventing alternatives hides the recommendation.
- **Show rough builder-hour size and lasting obligations beside every option.** Label size as an estimate. Name what it adds to run: each crate, container, store, job, agent token/origin or maintenance burden. Put this beside directions and open decisions so the owner sees the cost while choosing. Use the measured-turn guidance in `references/proposal.md`.
- **Explain each direction's user, value, scope and advantage over alternatives.** State what its first version does and deliberately leaves out.
- **Optimize time to learn, not completeness.** Build the fewest jobs that make the value true, polish their common path, and put them in front of real use as soon as they work.
- **Mark every requirement by its evidence: seen in use, asked for by a named person, or assumed.** Assumed requirements beyond the first version go on the leave-out list with the trigger that brings them back.
- **For RuneCash, put invariants and offline behavior in the first version.** A feature that only works online, breaks currency separation, invents a third category level, or lets an agent forge `origin` is not an acceptable shortcut; say so if the idea implies one.
- **Show each agent or automation the direction includes as a card, never as one word.** The card names the agent's job, each tool by what it does, what it must never do, what code enforces versus what instructions ask, and what waits for a person's confirmation. For MCP agents, `origin` is fixed by instance config and bound to the token, never a tool argument; `read_only` omits write tools; writes default to `confirmed`. Any irreversible action (delete, mass update, production change) waits for a human click/confirmation.
- **Name the weakest consequential assumption.** Choose the one that, if wrong, changes the recommendation. A shaky detail that changes nothing can wait.
- **Recommend one direction and give the reason.** Make the choice explicit in the artifact.

### 5. Build what the owner reviews, interface first

**Build one self-contained HTML page with research, decisions and key screens.** It opens from its file without a server or build, with sections in this order:

1. Research, marking every claim by kind and source.
2. Alternatives.
3. Who it is for / context of use (owner workflows and technical actors, not market segments).
4. Value and what changes in daily use, with a simple comparison against alternatives.
5. Recommendation, with each agent's card and an impact-and-effort grid if useful.
6. Jobs map.
7. Key screens.
8. Open decisions.
9. Hypotheses, including the weakest consequential assumption and how real use will test it.

- **Map jobs before drawing one high-fidelity screen per key job.** Number each job in the user's words, naming its screen, the question that screen answers and its primary action. Each screen shows its job's number and realistic sample data labelled as such. For RuneCash's mobile screens, align with the existing screen map in `DESIGN.md` § 6 (Quick Add, Feed, Accounts, Reports, Settings) and apply `.agents/skills/ui-design/SKILL.md` for tokens, kit and visual checks.
- **Show key journeys as clickable prototypes where useful.** One screen at a time advanced by the screen's own controls; skip screen pickers. Keep prototyping inside the HTML (or link a page beside it when large). For a mobile journey, also note the corresponding headless Rune scenario (frames + element tree + scripted input) that will verify it later.
- **Charts follow simple honest rules:** the form first (sometimes a number is better than a chart); one axis; legend for two or more series; color follows the entity and status colors only for status; text in text colors; look at the render. Never mix currencies in one total or one chart series.
- **Fresh eyes before the owner: a fresh session reads the page first.** It gets only the page's screenshots (or rendered frames), never the brief or the code. Ask what the page is, what the reader would decide from it and what is unclear; fix what they cannot explain.
- **Name key screens and what to inspect before any plan.** Give the owner that preview.

### 6. Ask only what the evidence can't decide

**Keep questions in the artifact and record every answer durably.** Ask only the few questions evidence cannot decide, about the owner's values, scope or data. Put each in open decisions with options, a recommendation and its reason; each option shows rough builder-hour estimate and what it adds to run.

Support choices copied into chat. For local files without saved picks, provide a button that copies choices as text for chat; direct chat answers also work. **Write each answer into the HTML and `docs/decisions.md` immediately** in the same turn, whichever way it arrives.

### 7. Write the record

**Keep the HTML file as the one durable proposal record.** Use the repository's existing location, else `docs/product/proposal.html`, and read `references/proposal.md` for its sections. Keep key screens in the record and link any large prototype beside it. Create no Markdown duplicate, since restating the record elsewhere loses decisions. Record accepted outcomes also in `docs/decisions.md` and update `PLAN.md`.

**After the owner accepts, plan complex changes next, opening with assumptions the owner must review.** Explain what the ask means in RuneCash, any wrong number or term the owner supplied, and what needs their decision. For any new mechanism (scheduler, timer, state machine, sync queue, new agent token/origin, migration), name its assumptions and evidence, and offer one or two simpler versions that still test them, with size, what they measure and what would bring the mechanism back. Recommend one and say why. The owner decides.

**Put visible changes and open choices on the review page.** Keep phases, files each changes, tests and acceptance criteria in the repository's plan (`PLAN.md` or linked doc). Name tests touching production or real VPS data; they run only with the owner's go.

## Running it again, once there is real use

**Rerun the proposal using what actually happened in real use.** Collect what the owner used, abandoned, worked around or found slow, and record its source (observation, logs, exported data, issue).

- **Update the same HTML file.** Append evidence, update conclusions, and place each dated observation under the hypothesis it bears on, by ID. Update each hypothesis's status: supported, weakened, refuted or untested. Replace the recommendation; keeping old and new together leaves the builder choosing between them.
- **What the owner did counts; what they say they would do is a hypothesis again.**
- **Do not invent metrics.** If usage was not measured, say so and propose a simple way to observe it (for example a headless Rune scenario, a local log, or a manual count).

## How you can tell it worked

The owner can trace every claim, saw key screens before planning, made decisions on the page or in chat, and answered only questions requiring their judgment. They know which assumption real use will test and what result changes the plan.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/proposal.md` | the proposal's sections, hypothesis table and observation log, as HTML page sections | writing or updating the record |
