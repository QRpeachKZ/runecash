---
name: code-review
description: "'Сделай ревью', 'найди баги', 'is this fix safe', 'review this': review code for defects that matter, correctness first, each finding refuted before it's reported. Supports correctness, performance and security dimensions."
---

# Code Review

## Purpose

**Review for supported defects with concrete consequences and checked counterarguments.** Most review output is noise: unranked suspicions that cannot be acted on. Each finding here needs required behaviour, a feasible trigger, a concrete contradiction, an observable consequence and the strongest counterargument checked.

**The defects reviewers miss are rarely visible inside one file.** They are disagreements between participants that each look reasonable alone: caller and callee, producer and consumer, writer and later reader, mobile and server across a shared contract, agent and token registry, or branches that should establish the same state. A file-by-file checklist never holds both halves together. Review the agreement, not the file.

## Structure: one engine, three anchors

**Use correctness as the core, with performance and security as sub-cases.** Generic tooling covers correctness worst. Each sub-case uses the same engine, refutation discipline and report contract. Only its anchor and one or two extra rules differ.

| Sub-case | Anchor | Where its rules live |
|---|---|---|
| Correctness *(core, default)* | Agreements between participants across a boundary | This file + `references/correctness-taxonomy.md` |
| Performance | Workload → resource demand → growth or contention → consequence | `references/performance-review.md` |
| Security | Source → trust boundary → sink, with an attacker controlling the source | `references/security-review.md` |

**Read a sub-case's file only when that sub-case is selected.** Its short file states what differs; the rest of this file still applies. Sub-cases activate independently, not exclusively. Report one root cause once, with both impacts when it carries correctness and security impact.

## Selecting dimensions and scope

**State the selected dimensions, the scope and the comparison baseline before investigating.** State these in natural language in the task/brief; there is no slash-command syntax.

- Bare "review this" / "сделай ревью" / "find bugs" means **correctness only**.
- An explicit list selects exactly those sub-cases; `all` selects three. Never silently reinterpret an unknown or empty selection — ask.
- Use the scope asked for. Otherwise review working changes if present, else the repository. When reviewing changes, follow dependencies beyond changed lines. Distinguish defects the change introduced from defects it merely revealed.
- Review and report. Apply fixes only when asked (or when acting as builder after triage).
- For a fresh independent review round before deploy/release, use `.agents/skills/independent-review/SKILL.md`; this skill is for a targeted review the coordinator or owner asks for. If a fresh session is used, give it brief + diff + skill and no builder context.

## Shared engine

**Map the flow, establish an obligation and try to refute its violation.** Every sub-case uses this sequence; only its anchor and refutation rules differ:

Map a flow → identify an obligation → inspect every participant → construct a violating execution → trace the consequence → attempt refutation → report.

Build one minimal map first: inputs, major execution flows, state owners, external dependencies and observable effects. Enrich it for each selected sub-case. Do not build three maps or make a security-only run wait on correctness mapping.

## Correctness: the agreement engine

**Track consequential agreements across semantic boundaries, not just file splits.** A boundary separates caller and callee, callbacks, executions of one function, producer and consumer, mobile store and server sync, or a value written now and read later.

For each consequential agreement, hold these in working notes, not the report:

```
Participants:
Value, entity or effect exchanged:
Authority (who decides the real answer):
Identity and lifetime/version:
Required relationship:
Evidence for that relationship:
Relevant transitions or orderings:
Observable consumer or consequence:
```

**Establish the obligation without inventing intent.** Use specifications (`DESIGN.md`, `contracts/`), documented contracts, language/protocol semantics, tests encoding expectations, or a necessary producer/consumer relationship. A consumer's implementation alone does not prove the consumer is right. When participants disagree, explain why the outcome is wrong. The contradiction may be certain while which side should change remains open. Missing documentation is a limitation, not automatically a finding.

**Start where agreements are most likely to break.** Inspect transformed or negotiated values, reassigned identities, asynchronous work, persisted and reloaded state, and several effects that must agree. Then inspect ordinary local decisions, arithmetic, boundaries and error branches. The anchor must not discard plain bugs. RuneCash hotspots: money minor units and rounding; UUIDv7/idempotency; sync push/pull statuses and topological order; LWW/`updated_at` conflict and audit snapshots; `origin`/token binding; two-level category invariants; per-currency grouping; `draft` vs `confirmed` balance; SQLite/PostgreSQL parity; snapshot import/export; reverse-proxy exposure; MCP tool schemas/read_only; migration ledger.

### Force a violating execution

**Construct the execution that breaks a suspicion before calling it a finding.** Where the implementation permits:

- make a requested value differ from the accepted or effective one;
- keep two operations live at once and vary their completion order;
- change the relevant identity or generation between observation and use;
- compare distinct transitions that should end in equivalent state;
- inject failure between effects, and interruption before completion;
- exercise empty, exact-boundary and adjacent-boundary inputs.

Establish that each case is actually reachable. Do not assume it. For an external/non-idempotent create, check each write's durable state before/after and probe a rerun at each crash point (see `.agents/skills/test-harness/SKILL.md` and its references).

### Two lenses that need a forced probe, not a mention

**Probe authority reconciliation and identity correlation explicitly.** Strong agents almost never even report these two classes: they miss them at the look, not at the fix. Naming them in a checklist does not make agents inspect them.

1. **Authority reconciliation.** Follow a proposed value through validation, normalisation, negotiation or commit. Find downstream state still derived from the proposal where the authority can return something different. In RuneCash: client-supplied `origin` vs token-derived origin; local `updated_at` vs server LWW winner; requested category parent vs DB constraint; requested sync status vs server applied/noop/superseded/rejected; MCP instance origin config vs token registry. A requested value is not an applied value. Force them apart and ask what still reads the request.
2. **Identity and correlation.** Trace how an operation's result finds its originating entity. Establish that the key stays unique, stable and live long enough under overlap, reordering, removal and reuse. In RuneCash: UUIDv7/idempotency key across retries; `transfer_group_id` pairing; `sync_outbox` reference to entity; `server_seq` cursor across pages; actor vs origin in audit. A label, position or arrival order is suspicious exactly when those properties can fail. Run two operations concurrently and complete them out of order.

The full thirteen diagnostic lenses, each with a detection tell, are in `references/correctness-taxonomy.md`. They overlap; they are not a quota to fill.

## Refutation: the discipline that makes this worth running

**Require all five elements before promoting a candidate to a finding.** Each finding needs:

1. A supported obligation: what must hold, and on what evidence.
2. A feasible execution: inputs, state and ordering the real system permits.
3. A concrete contradiction: where the obligation fails.
4. An observable consequence: wrong output, state, effect, completion or progress.
5. An examined counterargument: the strongest mechanism that would prevent or repair it.

Actively hunt for the refutation. Look for an enclosing guarantee making the execution impossible, synchronisation excluding the interleaving, or reconciliation before any consequential read. Also check intentional contracts, input-excluding preconditions and a different responsible owner.

| Outcome | Rule |
|---|---|
| Keep | Evidence establishes the defect; the checked counterargument does not prevent it. |
| Drop | Cited evidence defeats the execution, obligation or consequence. |
| Unresolved | An essential contract or runtime fact is unknown. List it separately from findings. |

**A correctness defect can harm only the person who triggered it and still be serious.** Do not import security's attacker/victim test into correctness. "Keep unless disproved" is also too permissive: an ungrounded suspicion without a constructed execution is not a finding. When both sub-cases are active, apply each test only to its own dimension.

**Absorption is not prevention.** A cache that usually holds, retry that usually succeeds or default that is usually right can hide a defect downstream. That is a coincidence with good odds, not a guarantee. It fails when the absorber is cold, evicted or reconfigured. Drop only on a mechanism that makes the execution impossible, and name that mechanism.

**"It works nearly always" describes a race, not a refutation.** A timing window that usually resolves correctly is a finding. Having to reason about which side usually wins is the evidence.

**A rare finding is still a finding; its fix is a choice.** Say how often the trigger happens and who meets it. Then name the simplest way out: narrow an assumption, drop the case, or refuse it with a clear message, beside the fix. A fix that adds machinery for a case almost nobody meets costs more than it saves, unless the case crosses a line such as lost data, corrupted financial records, leaked secret, spoofed origin/permission or an irreversible write (`independent-review` § Triage).

**Deduplicate by violated agreement and root cause, never by file.** Passing tests, unfamiliar code, a suspicious name, a missing test and a sibling difference warrant investigation. None is proof, and none is refutation. There is no findings quota; zero supported findings is valid.

## Parallelism (where the environment supports it)

**Partition complete flows or connected agreement groups, never files or taxonomy classes.** File partitions hide the cross-boundary defects the review should find.

1. The coordinator builds the initial map and identifies shared state.
2. Each worker gets a bounded flow, its participants, selected sub-cases and open questions.
3. Workers inspect both sides of their agreements and may follow dependencies outside their list.
4. Workers return candidates, cited evidence, completed refutations and unresolved relationships.
5. The coordinator reconciles assumptions and relationships crossing assignments.
6. Strong candidates get a separate verification pass before reporting.

**Allow overlapping reads.** Reading the same authority twice costs less than either worker holding half its contract. Keep integration capacity in reserve: a relationship spanning assignments stays unexamined until someone closes it. Target one fan-out level. When delegation is unavailable or the scope is small, run the same procedure sequentially.

**Use the strongest available model for review workers and name it.** Recall comes first: a missed cross-boundary flow is the costly failure. Follow `AGENTS.md` Model Routing for reviewer role; report which workers were rerouted or downgraded; otherwise readers misjudge coverage.

**One model for the review's own workers unless the owner asked otherwise.** Pass the coordinator's model explicitly on each spawn; fan-out buys coverage, not a second opinion. "Inherit" is not a routing decision. Never mix models in the same code-review pass unless explicitly asked; mixing makes results unattributable. A separate clean-session independent review (possibly another family) is a different pass called by `independent-review` / `release-gate`; this skill doesn't silently introduce it.

**Tell workers they are reading, not editing.** They need read, search and navigation access, and must not modify the tree. State that in instructions rather than assuming host enforcement. Editing silently repairs what workers should report and prevents checking findings against the described code. Confirm the tree is unchanged when the run ends.

## Report

**Lead with supported findings ordered by impact, separating severity from evidential strength.** Use this contract:

```
Review scope:
Comparison baseline:
Selected dimensions:

[Severity] [Dimension] Concrete consequence
  Expectation:  required behaviour, and the evidence for it
  Trigger:      feasible preconditions and execution
  Defect:       the violated relationship
  Evidence:     source locations for EVERY participant
  Impact:       observable consequence and affected scope
  Refutation:   strongest counterargument checked, and why it fails
  Remedy:       minimal correction to the violated relationship
  Verification: what was executed, versus established from source

Coverage:
Unexamined areas and essential unknowns:
```

Cite both participants for a cross-boundary defect. Do not group findings only by file; that hides the relationship being reviewed.

**Coverage means work performed, not boxes ticked.** Report each selected sub-case as examined with supported findings; examined, none supported; not applicable, with reason; or not examined, with reason. Zero findings does not mean "not covered", and ticks are not completeness evidence. Say "no supported findings in the examined scope", never that the code is bug-free.

## How you can tell it worked

Every finding names an execution that breaks an agreement, survived its own refutation, and cites both sides with file and line; nothing reported is style.

## Notes

**State what is well built and the limits of static review.** A review that only accuses is easy to dismiss. Static review produces code-review findings, not confirmed exploits or measured regressions.

For the security audit of trust boundaries, sinks and injection classes, use `references/security-review.md` as a dimension; for performance, `references/performance-review.md`; for the doc-vs-code axis, apply `.agents/skills/intended-vs-implemented/SKILL.md`. Findings requiring independent release sign-off go through `.agents/skills/independent-review/SKILL.md`.
