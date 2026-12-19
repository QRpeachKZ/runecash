# The proposal artifact

**What it is for:** the evidence, hypotheses, alternatives, recommendation and experiment behind what RuneCash should do next. This HTML page is the one record of why; `docs/decisions.md` records accepted choices, and `PLAN.md` holds delivery status.

**Rules**

- **Every claim has a kind and source** (`SKILL.md` § 3). A claim with no source is labelled as the agent's inference or an assumption.
- **Hypotheses keep their IDs for life.** Observations attach to an ID; a refuted hypothesis stays in the record.
- **One current recommendation.** Rewrite it when evidence changes; history lives in the observation log on the page.
- **Each key screen labels its realistic sample data** and displays its matching job number.
- **Estimate work in agent-builder hours from measured turns on comparable work.** Label the unit and say when the estimate is an assumption. Show any wall-clock estimate separately, including review rounds, coordinator checks and owner waits. After the first real phase, calibrate from measured turns.

## Page sections, in order

Use these sections inside the self-contained HTML file, with the table shapes below rendered as HTML tables. These are page contents, not a second proposal document.

```text
# Proposal: <the idea, in a line>

Updated <YYYY-MM-DD>. Status: <draft | reviewed by the owner on <date> | accepted on <date>>.

## Research

<What the owner shared and what research found, each claim with kind, source and date read.>

| # | Claim | Kind | Source, date read |
|---|---|---|---|
| E1 | <observed fact from logs/export> | observed | <path or url>, <date> |
| E2 | <"только офлайн"> | owner preference | the owner, <date> |
| E3 | <agent inference from E1/E2> | agent inference | — |
| E4 | <untested outcome claim> | assumption | — |

## Alternatives

<Up to five alternatives actually used or available, including substitutes and doing nothing. Keep direct tools distinct; give each one's benefit, shortfall and source.>

## Context and users

<For whom this matters: the owner as sole user + technical actors (mobile app, MCP agents, sync server, migration CLI). No invented market segments or payer claims.>

## Value and what changes

<What improves in daily use, compared with the alternatives. If a comparison table/score is used, give scales and sources. For RuneCash, state effects on offline use, data integrity, entry speed and maintenance burden.>

## Recommendation

<One direction, or two or three when the choice is real: for whom, what the first version does and deliberately doesn't do, trade-offs, rough size in builder hours, and what it adds to run (crates, containers, jobs, agent tokens, migrations, maintenance). Then the one recommended, and why. Rewritten, never appended to.>

<For each agent/automation in the recommended direction, its card: job, who talks to it, what it sees; tools marked reads/shows/writes/proposes; what it must never do; what code enforces vs what instructions ask; what waits for a person's confirmation; limits. For MCP agents: origin fixed by instance config and token, read_only omits write tools, writes default confirmed. Leave out when there is no agent.>

<The first version's parts and next builds on a labelled 3×3 impact-and-effort grid with a legend, "do first" marked. Keep domain invariants (Local-First, UUIDv7, integer minor units, 2-level categories, per-currency separation, origin binding, confirmed default) outside the grid — they are constraints, not options.>

## Jobs map

| # | Job, in the user's words | Screen | Its one question | Primary action |
|---|---|---|---|---|
| 1 | <quickly record a coffee expense> | <Quick Add> | <what did I just spend and from where?> | <save transaction> |

<For RuneCash mobile, align jobs with DESIGN.md § 6 screens: Quick Add, Feed, Accounts, Reports, Settings.>

## Key screens

<One high-fidelity screen per key job, with matching job number and realistic sample data labelled. Show two or three key journeys in interactive HTML, one screen at a time, advancing through the screen's own controls. Embed them here or link their HTML page beside this one. Apply .agents/skills/ui-design/SKILL.md. For each key journey, name the headless Rune scenario that will prove frames + element tree + scripted input later.>

**The owner's preview:** <each key screen and what to inspect on it, before any plan>.

## Constraints and contract impact

<Which DESIGN.md invariants apply; which contracts/ file changes; effect on mobile/ and server/ tracks; offline behavior; migration/snapshot compatibility; agent permission/origin impact.>

## Open decisions

<Each question: options, each with rough size in builder hours and what it adds to run; recommendation and reason. Support copying choices as text for chat. Record answers in the HTML and docs/decisions.md immediately.>

## Hypotheses and tests in real use

| ID | Hypothesis | Rests on | Status | Last evidence |
|---|---|---|---|---|
| H1 | <this workflow becomes noticeably faster without extra steps> | E1, E2 | untested | — |

<The weakest consequential assumption's ID and what changes in the recommendation if it is wrong.>

| Test | How it is observed | What result changes the recommendation |
|---|---|---|
| H1 | <headless Rune scenario timing, manual count, log of real entries> | <no improvement after N real uses> |

**Observation log on the page:** <dated, appended observations: what actually happened, the source and the hypothesis IDs they bear on.>

## The plan

<For a complex change that alters what people see or leaves choices open: key assumptions first, then high-fidelity clickable prototypes of key journeys that change, then open choices, picked as SKILL.md § 6 says. >

<The builder's plan stays in the repository: phases, files per phase, tests and acceptance criteria. Tests touching real VPS data or production credentials need the owner's go.>
```
