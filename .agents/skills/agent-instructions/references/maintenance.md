# Keeping the instructions working

`AGENTS.md` is the agent's to manage: it edits it without asking, the way it edits code, except removing a rule's text, which it proposes and the owner decides. What keeps a file edited by every session from rotting is two passes, a few filing rules, and a check that runs.

## The release pass

At every release, read `AGENTS.md` top to bottom and ask of each part:

1. **Is it obsolete now that the code exists?** A rule written to steer a build that has since landed: name the test or doc line that now holds it, adding one if none does, then propose its text to the owner for removal.
2. **Does it belong in a doc, with a pointer here?** Depth that only one area needs moves out, and the router gets the row.
3. **Is it needed in *every* session, or only when touching one area?** Only one area → the router is its home.
4. **What did this phase teach that the next session must know?** Add it, with its receipt.

Then, in the same pass:

- **Move the status out.** `PLAN.md` holds the status; `AGENTS.md` keeps at most three lines — the current stage, what is in production, what is waiting on whom — with a link.
- **Move the release narrative to release history** (or a dated section in the plan while the project is tiny). Only the rules it taught stay in `AGENTS.md`.
- **Check reachability:** every doc in `docs/` and `contracts/` is referenced from `AGENTS.md` or from a file a router row opens. List orphans and route them; what has nowhere to go, propose retiring.
- **Check budgets:** each instruction/area file stays short enough to read in full; if a budget file exists, run its checker from `just gate`. Put rules past their review date to the owner.

## The mistake pass

When a mistake happens, ask: should `AGENTS.md` have prevented it? If the cause is missing or poor wording, fix the file in the moment, with the receipt: date and what went wrong, so the rule carries its reason. Then ask whether the fix should be code (a test, script, validator, gate check).

## Progressive disclosure and filing rules

- **`AGENTS.md` routes; it does not summarize.** Keep only what every session needs and what has no moment that would send the agent looking.
- **A rule placed in a doc gets a router row**, keyed by the moment it applies, unless it lives in the file the agent is already editing when it applies.
- **File at the fire point, not the topic home.** A rule lands in the chain of the task where it must change a decision; the topically natural file keeps the durable record and a pointer.
- **A new file rarely needs a row of its own.** Reference it from the right file in an existing row's chain.
- **Index material with no moment** (worked examples, release history) in the docs' own index, not the router.
- **Working docs stay in the repository.** Agent memory is not shared across model families or tools; standing choices go into `AGENTS.md` or `docs/decisions.md` immediately.

## Evidence vs. rules

Keep the rule short and the evidence in a referenced doc or receipt. The rule says what must hold; the evidence says why a later reader should trust it. A rule with no receipt and no incident is a preference — record it as an owner decision, not as an invariant.

## Memory → instructions: when a correction graduates

An agent's memory holds behavior corrections and facts that vary by conversation. The instruction file holds rules that apply to all future work.

**Promote a memory into the instruction file (or the doc its row opens) when:**

- it states a factual rule that applies to every future task of a type, not just a preference for today;
- it has been confirmed twice, or survived a postmortem;
- losing it would cause a repeatable mistake, not just mild friction.

**When promoting**, move the rule text into the file where the router already finds it, and delete the memory — two copies drift.

**Keep in memory, don't promote:** conversation-specific facts about the user's role or preferences rather than standing owner choices; project-state facts that decay; pointers to external systems; tactical workarounds for ephemeral bugs.

## Orphans — the check that holds reachability

There is no bundled script required. Manually or with a small repository script:

1. Start at `AGENTS.md` (and the pointer file).
2. Follow `docs/`, `.agents/skills/`, `contracts/` names it mentions.
3. List markdown files in `docs/` and `contracts/` that no chain reaches.
4. Route each orphan or propose retiring it.

**Fix each orphan by routing it to the parent that owns its moment:**

| Orphan | Route it from |
|---|---|
| a doc holding a rule | a router row keyed by the moment it applies, or a link from the file that row opens |
| an evidence file | the rule file it supports |
| a worked example | the docs' catalog (it has no moment) |
| a tool or script | the tools index, or the doc that tells the agent to run it |
| a new area of docs | its index, plus the entry chain — a router row only for a genuinely new task class |
| none of these | propose retiring it to the owner: deleted, or moved to history |

A file nothing reaches is a rule nobody follows. Routing it is the fix; noting it is not.

## The chain, drawn

```
AGENTS.md (always loaded, a few KB — a dispatcher)
├── router → operative files per task class
│   ├── building or changing behaviour → test-harness, owning doc, contracts
│   ├── reviewing/releasing → independent-review, release-gate, delegation
│   └── maintaining instructions → agent-instructions references
├── always-on rules (capped) → the files they route to
└── precedence → which file wins when two disagree

docs/decisions.md = decision log; docs/handover.md = current session handoff
```

## When the repository writes its own skills

Keep repository skills general, with products as examples named by kind. Product-only facts belong in this repository. Date what a platform or dependency required, since it changes. RuneCash skills are vendored in `.agents/skills/` and are edited directly; keep them free of harness-specific invocation syntax and frontmatter.
