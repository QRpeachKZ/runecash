---
name: retro
description: "Build a session's learnings into the setup: its friction, what went wrong and why, then an improved instruction, route, script or test, verified, or 'no setup change warranted'. Use for 'retro', 'ретро', 'разбери сессию', or names retro."
---

# Retro — a session's learnings, built into the setup

**Build the session's learnings into the setup before its context goes.** At the end of a session, find what slowed it down or went wrong, why, and what setup change stops it happening again. The output is fixes made and checked, not a list of lessons.

## Steps

### 1. List what actually happened

**List only this session's friction, with the moment each item happened.**

- the owner corrected the agent (quote the correction);
- the agent missed a rule it had;
- work was done twice, or undone;
- an assumption turned out wrong;
- a tool, script or command failed, or needed a workaround;
- the owner waited on something the agent could have done.

**Leave out successes and guesses about the future.** List evidence, not new rules: an item with no moment behind it is not one.

### 2. Find the cause of each

| Cause | What it looks like | The fix goes in |
|---|---|---|
| Missing | nothing told the agent | `AGENTS.md` when every session needs it; otherwise the file the agent reads at the moment the rule must change a decision, with a router row for that moment |
| Present but not met | the rule existed and the agent didn't apply it when it mattered | the route to it (the router / instructions index), or code |
| A tool gap | a script, check or command was missing or wrong | the tool, `justfile` recipe, or a test |
| A skill's advice | a skill in `.agents/skills/` said something wrong, or left a step out | update the skill's `SKILL.md` or `references/` with a dated receipt; record a process decision in `docs/decisions.md` if standing |
| A one-off | it won't recur | nowhere: say so |

### 3. Fix it, code first

**Prefer code, then an improved instruction or route, then a new rule.** Use this order:

1. **Hold the fix in code wherever code can hold it.** Use a test, script, validator, required argument or `just gate` check. Prose loses when compliance depends on an agent remembering a sentence at the moment it matters. For RuneCash examples: a contract validator in both tracks, an env schema that refuses to boot, a gate recipe that cannot omit a suite, a review-brief check.
2. **Improve an existing instruction or route before adding another rule.** Reword the misread rule, or move it where the agent will see it when it applies. Replace or tighten before adding. Removing a rule's text is the owner's decision. Tighten wording without dropping a condition, exception or receipt, or move the rule to its fire point with a pointer left behind. A move is not a removal. Apply `.agents/skills/agent-instructions/SKILL.md` for how instruction files are shaped.
3. **Add a new rule only when this session gave it a receipt.** Include the date and what happened.

**Put each learning where it must change a decision.** `AGENTS.md` holds what every session needs. Put the rest at its fire point, not its topic home — usually the doc or skill read when that task happens. Add a router row in `AGENTS.md` saying when to read it.

**Re-read an area's file at the start of every task touching it.** The router must require this, not once a session. After compaction or a long session, the earlier read is gone.

**Make reversible repository fixes and verify each where it applies.** Run the script or test; for a new gate check, confirm it fails on a known bad input and passes on the good one. Never run a real one-way door (production deploy, migration, secret change) to test it. Open the route where the agent will read it. Report an unchecked fix as unchecked. Changes outside the repository (user-level config, global instructions) are proposed with exact text, not applied unless the owner says so.

**RuneCash skills are vendored in this repository.** An improvement to `.agents/skills/<name>/SKILL.md` belongs in the same change as the receipt; keep them harness-agnostic (no slash commands, no client-specific frontmatter, no hardcoded CLI/model bindings in delegation or review rules).

**Draft an upstream issue only when the owner requests one.** Include what the skill says, the receipt and replacement text, naming products by kind and omitting session names, ids, hostnames, paths, accounts and values. Leave submission to the owner unless authorized.

### 4. Report

**Report each item's incident, cause, fix and verification in one line.** When nothing deserves a change, "no setup change warranted" is valid and better than a rule that will never fire.

**Don't gate what the owner wouldn't want to click for.** A guard that asks too often trains a reflexive yes.

## How you can tell it worked

Each fix names the moment it came from and was checked where it applies, and the next session doesn't hit the same friction.
