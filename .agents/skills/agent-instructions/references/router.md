# The router — what opens when

The router in `AGENTS.md` is what makes progressive disclosure work. The entry file is what every session reads; the router opens the next layer only when the task needs it; docs, contracts and skills hold the depth. Without it a repository has two bad options: put everything in `AGENTS.md`, which grows until no session reads it with attention, or put depth in docs where it is never opened at the moment it applies.

## Anatomy of a row

| When you are… | The rule that applies | Open |
|---|---|---|
| **fixing a bug** | A regression test that fails before the fix; the doc that described the old behaviour, corrected | `.agents/skills/test-harness/SKILL.md` · the owning doc |
| **touching sync/contracts** | Contracts are frozen; changes need a decision and both tracks; phase-tested rules stay true on both sides | `contracts/` · `docs/decisions.md` · `.agents/skills/test-harness/SKILL.md` |

- **"When you are…"** is a moment, in the words a user would use or the action the agent is about to take. It is what the agent matches against, so it must look like the situation, not like a topic. Include Russian and English natural phrasing where the owner uses both.
- **"The rule that applies"** is the part that is easy to miss, in one or two lines: the thing that, missed, costs a release or a day. It is not a summary of the file in the next column; it is the sentence that must be met *now*.
- **"Open"** names the file to read before acting — the section too, when it is one section — or the skill by name. Several are fine. A conditional is fine.

Introduce the table by telling the agent: **at the start of every new task, find the moment you are in — several can hold at once — and open what its row names before you act, even a file read earlier in the session**; the rule column is the part that is easy to miss, the file holds the depth.

## Keying rows

- **One row per moment, not per document.** "Writing a migration" and "deploying to VPS" may open the same doc; they are different moments with different easy-to-miss rules.
- **Use the user's words and the agent's verbs.** *«сделай ревью»*, *«чиним баг»*, *«пушим на VPS»*, *adding an environment variable*, *reading a doc that disagrees with the code*. Not topic labels like "Testing" or "Docs".
- **Name the moment, not the area, when the trap is in the moment.** *starting a parallel track* or *touching an agent token/origin* deserves its own row when a specific rule applies.
- **Bold the rows where a mistake is public or irreversible** — deploying to VPS, applying a production migration, changing secrets — so they stand out when scanning.

Worked rows for RuneCash:

| When you are… | The rule that applies | Open |
|---|---|---|
| fixing a bug | A regression test that fails before the fix; the doc that described the old behaviour corrected | `.agents/skills/test-harness/SKILL.md` · owning doc |
| touching `origin`, token registry, MCP tools or permissions | `origin` never comes from a tool argument; token determines `(origin, permissions)`; `read_only` registers no write tools; records default `confirmed` | `DESIGN.md` § 8–9 · `contracts/domain-rules.md` · `docs/permissions.md` · `docs/flows.md` |
| writing a migration | Schema is the source, not memory; migrations are explicit files; production migrations need human go | migrations dir (newest first) · `.agents/skills/release-gate/references/migrations.md` |
| running mobile visual/scenario checks | Headless Rune PNG frames + element-tree dump + scripted input; no web browser | `.agents/skills/ui-design/SKILL.md` · `.agents/skills/test-harness/SKILL.md` |
| delegating a track or reviewing a change | Fresh clean session for review, preferably another model family; isolate parallel tracks with branches/worktrees | `.agents/skills/delegation/SKILL.md` · `.agents/skills/independent-review/SKILL.md` |
| deferring anything, or asked what remains | Every deferral has a reason and a revisit trigger | `PLAN.md` · `docs/decisions.md` |
| adding a fail-closed guard or hosted CI | Never in the same change as the product it guards | `.agents/skills/release-gate/SKILL.md` |

## What gets a row

- **Every rule placed in a doc gets a row**, keyed by what the agent is doing when it applies — unless the rule lives in the file the agent is already editing at that moment.
- **Skills get rows for their moments; product scripts get their commands in those rows.** Skills teach method; the repository owns its release, review, gate and artifact commands (eventually in `justfile`). A procedure run by hand a second time becomes a script, routed from `AGENTS.md`.
- **File at the fire point, not at the topic home.** A rule lands in the chain of the task where it must change a decision; the topically natural file keeps the durable record and a pointer.
- **What has no moment** — worked examples, release history, case studies — is indexed in the docs' own index, not the router.

## Reading the router

`AGENTS.md` tells the agent:

- **Classify the request before substantive work, and read every matching row's files top to bottom, as hard constraints.**
- **Several rows match → read all of them.** No row matches but the task touches repository knowledge → start at the docs index.
- **Do not substitute memory, a summary, or a read from a previous session.** Reload at the start of every new task, after compaction and at session start. A quick self-test: *can I quote, right now, the rule that applies to what I am about to do?* If not, the file has not been read in this context.

## When a row failed

When a mistake happens, ask which row should have fired:

- **No row matched the moment** → add the row, keyed by what the agent was doing, in the words it would have used.
- **A row matched but the agent acted before opening the file** → the rule column did not carry the part that was easy to miss; put that sentence there.
- **The row fired, the file was read, and the rule was still missed at the decisive moment** → prose has lost; make it a code path (`prose-vs-code.md`).

Write the fix with its receipt — the date and what happened — so the row carries its reason.
