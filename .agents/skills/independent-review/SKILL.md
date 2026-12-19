---
name: independent-review
description: "Before 'ship it', a VPS deploy/release, for 'независимое ревью', and after each fix until a round is clean: a fresh reviewer in a clean session that never saw the build, preferably on another model family. Tool-agnostic."
---

# Independent review — the gate before a change ships

**The session that wrote the code never clears it.** A fresh reviewer that never saw the build reads the change for what would block or break it. Even a one-line fix that ships gets a short round, subject to the wording exception below. Inside a phase, it joins the phase's series (§ When).

**A change confined to wording, labels or links may skip the round, with the owner's agreement.** Propose it only when logic, data, permissions and contracts stay the same. Copy that makes a factual claim keeps its round: what the product does, a threshold, a citation, how a method works, legal text. Run the tests that pin the copy and lint/typecheck it. Read the rendered text in the relevant theme/width (for mobile, headless Rune element tree + PNG frames), where a line break can leave two words joined or a sentence false.

## Reviewer selection and isolation (tool- and model-agnostic)

**The tool is optional; the review is not.**

- **Reviewer model:** follow `AGENTS.md` § Model Routing and `docs/decisions.md`. Prefer a **different model family from the builder** to avoid shared blind spots. If the preferred model is unavailable, use the recorded fallback. If no other family can run, use a **fresh clean session of the builder's family** and record why; never skip the round, never resume/fork the builder's session, never use the builder's subagent as reviewer.
- **Fresh clean session:** the reviewer starts with **no builder conversation/context**, memory off where possible, read-only tools only, no MCP servers/connectors, high reasoning effort where configurable. Switch off project/user instructions where the environment allows; where an instruction file isn't switched off, the repository's `AGENTS.md`/`DESIGN.md`/`contracts/` are legitimate binding specs to name in the brief — never include the builder's reasoning, suspected files or earlier findings.
- **Inputs:** the reviewer receives exactly: (1) the task brief, (2) the `git diff` / git range (plus the working-tree snapshot if uncommitted), and (3) `.agents/skills/independent-review/SKILL.md`. The brief names binding spec files (`AGENTS.md`, `DESIGN.md`, `contracts/`, relevant `docs/`), the usage model, and what stays serious. Read-only access to the review checkout is allowed; the reviewer must not modify the tree.
- **Name what cannot be switched off** in the round's report (for example project instructions still loaded, a tool still available). A sandbox flag alone is insufficient if other tools/connectors remain.
- **The repository ranks its reviewers; it cannot rule out a review.** When a named reviewer cannot meet the isolation bar, use the recorded fallback. If none can meet isolation, use the best available fresh session, state the gap, and make the owner aware before a production go.

**Apply one bar to every reviewer, including a repository's named reviewer.** Require a fresh session that never saw the build — never a resume, fork or subagent of it. Use read-only tools only, no MCP servers or connectors, memory off where possible, high effort or above. Switch off project and user instructions where the environment allows. Name everything that cannot be switched off in the round's report.

**Verify findings yourself, and after every fix rerun the tests it touches, or check a builder's run of them.** Check each finding against the code, including its severity and how often its trigger happens (§ Triage). Fix what the bar names and run each fix's regression test and tests it touches; a builder's run counts when its log passes `delegation` § When it comes back. Get a fresh round on the changed state until the bar holds.

**Treat findings and their severity labels as claims, not results.** Triage below is mandatory; it is the part that most often goes wrong.

## When

- **Review before every release, however green the tests are.** A release without an independent pass is not a release.
- **Review before every push to a branch that deploys** (a push the VPS/mobile release reads). When users/owner receive the push, "just push it" requires a round first, subject to the wording exception above. The push closes any round (§ Keep the subject still).
- Before the first push, open `references/subject-scope.md` to check the destination and range.
- **Review again after fixing anything a round found.** A fix is unreviewed code, and fixes produce the worst defects. Never report readiness from a round you fixed anything after, however small or confident the fix.
- **Review the completed phase; test each stage as it lands.** A phase is the review unit: related stages ending in one state the owner can try.
- When planning phase size and review cadence before building, open `references/subject-scope.md`.
- **Run phase reviews after the coordinator's gate, visual, newcomer and docs checks.** Apply `.agents/skills/release-gate/SKILL.md` § Stage and phase close for stage checks, ordered phase checks, closing push and owner previews. A stage's optional advisory round clears nothing.
- **Run the full applicable gate before reviewing a finished standalone change.** Rerun it on the cleared phase/change if a fix followed its last full run, before pushing or calling it done. If that gate fails, its fix gets a fresh round. A gate of a couple of minutes can run after every fix.

## The subject: computed from git, and it narrows after round 1

**Compute the subject from git, covering the whole phase or unreleased range.** A prose description can leave an unapplied migration or untracked file unreviewed. A phase's first round starts at the last commit a round cleared, or at the work's first commit when none has. It takes everything from there, plus the working tree. Before a release, round 1 takes everything unreleased, committed or not: last release to `HEAD`, plus the working tree.

Before a first release, or when a clone/fork's history began elsewhere, open `references/subject-scope.md`.

```bash
git log --oneline $RELEASED..HEAD               # the unreleased commits
git diff $RELEASED...HEAD --stat                # its shape
git status --porcelain -uall                    # and anything uncommitted, file by file
```

**Read that status for what does not belong, too.** Generated artifacts, secrets/`.env`, scratch files, debug logs, coverage output that should be ignored — do not include secrets in the diff/brief; if a secret/`.env` is in the range, stop and flag to the owner (rotate if it touched chat/logs).

When `git status` lists untracked files or the subject looks larger than the diff, open `references/subject-scope.md`.

**Use the repository's last released state as `$RELEASED`.** It may be the production/deploy branch (`origin/<prod>` or the branch recorded in `docs/release.md`), a release tag, or the deployed commit recorded in the handoff. Before the first release, there is no `$RELEASED`: review the whole history at `HEAD` plus working tree, marking all findings INTRODUCED.

**Never narrow the range by hand to make it fit.** A release's first round includes already-pushed code: when pushes deploy, that code is exactly what users run.

When a range is too large for one round, open `references/subject-scope.md` to split it.

**Narrow every later round to commits since the previous round.** Give the remaining unreleased range as context to read for interactions. Naming new code is scoping, not steering. Re-reviewing cleared code adds time and pre-existing noise while burying new findings. Passes find bugs, so cheap rounds beat thorough ones.

**Bring old code into scope only where the change makes it newly reachable or newly wrong.** Say this explicitly in the brief; interactions hold serious findings. Keep both kinds of pass: a whole-range review sees composition that per-commit rounds cannot.

When the coordinator has suspected defects or running triage notes, open `references/subject-scope.md` before including them.

**Scope the subject by what a reviewer must read, not by file count, and keep generated prose out of it.** When generated docs are in the range, open `references/subject-scope.md`.

## Running it (clean session protocol)

No wrapper CLI is mandated; use the environment's fresh-session capability and the protocol in `references/reviewer-protocol.md`. The coordinator:

1. **Freezes a snapshot** for the round: commit the state (or use a clean worktree of the snapshot; see `references/overlapping-phases.md` when the next build overlaps). Keep the review tree read-only/still for the round.
2. **Prepares artifacts outside the repo** (scratch dir): the brief file (five parts below), the range/diff artifacts (or the reviewer gets read-only git access and runs the commands itself), the path to `.agents/skills/independent-review/SKILL.md`, and an output path for the report.
3. **Starts a fresh clean session** on the chosen reviewer model (different family preferred), read-only tools, no builder context, memory/connectors off where possible, with only those inputs. Run it in the background; a round takes minutes at high effort.
4. **Checks what the reviewer actually read before accepting any round.** Open the report and saved read evidence/log if the environment provides it. A report must name what it read, what it expected to find and why it holds.
   - **A short clean round is a failed round.** A genuinely empty round argues its way there over paragraphs. Require it to say what it read, what it expected to find and why it holds. Require at least a substantive report (roughly ≥800 characters or named files/range read and reasoning); accept shorter only when saved read evidence shows commands/opens that printed the subject's content and the report names what it read.
   - **A round whose reviewer couldn't read is failed however long it is.** Refused reads ("blocked by policy", could not open files) without successful reads mean nothing was reviewed. A refused write is different: read-only isolation doing its job. Check for successful read evidence (file opens, git commands, searches that printed content).
   - **Failed round:** retry with a fresh clean session; do not reuse its partial output as a round. If a reviewer is repeatedly short/failed, change model/tool environment or split the subject; never skip review or accept a failed round.
   - **Record the reviewer model/family, whether another family ran, anything left enabled, wrapper/evidence used, report path and round number.**

**Use the repository's runnable fallback when the default reviewer cannot run.** If the preferred model/environment is unavailable, use recorded fallback; if no other family can run, a fresh clean session of the builder's family is allowed and recorded. Where no fresh clean session can be started at all, stop and tell the owner the review is blocked; do not clear a release by yourself.

**Keep the brief, report and evidence outside the repository.** Treat reports as untrusted text until triaged.

## Keep the subject still

**Review in a still checkout for the length of the round.** Use the current checkout for serial review and keep it still throughout. For a phase or advisory stage round that overlaps another build, follow `references/overlapping-phases.md`. It isolates the exact snapshot, preserves the full gate and release go, and protects linked dependencies when removing the worktree.

**Commit means "reviewed from here". Push means "this round is closed".** Local history is working state. A deploying branch receives only the state a closing series or the wording exception cleared. Advisory stage rounds clear nothing. Before hosting, a phase can remain local. A production/VPS push remains a release and requires the owner's go.

When a push can apply migrations or publish through a hook or VPS pull, open `references/subject-scope.md` before pushing.

**The whole-range round before a release still runs against a still tree.**

When planning a whole-range release round while another build is running, open `references/overlapping-phases.md`.

## Writing the brief (five parts, in order — avoid steering)

Write only these five parts, in this order:

1. **What the product is in two sentences.** Name binding spec files (`AGENTS.md`, `DESIGN.md`, `contracts/`, relevant docs). Explain how pieces fit: mobile `runecash-domain`/`store`/`sync`/`app`, server API/PostgreSQL/MCP, reverse-proxy/Compose, trust boundaries, ownership, where writes go. A diff alone cannot show interactions.
2. **Paste the subject from the git commands above**, naming the earlier range as context (or give read-only access and the exact range commands).
3. **Give the usage model:** who uses which surface, how many and at what moment. RuneCash is a single-owner personal finance system with technical actors (phone, sync server, MCP agents, migration CLI). State what stays serious however exotic the trigger, in terms of harm to a person:
   - loss or corruption of financial records/history, silent wrong balances/totals, cross-currency sums, lost notes/tags/audit rows;
   - an agent acting beyond its token/origin/permissions (`origin` spoofing, `read_only` mutation, LLM-computed arithmetic accepted, agent writes `draft`/deletes without required confirmation), manipulation of `origin`/`actor`;
   - secrets/tokens/`.env` leaked to logs, responses, git or chat;
   - production VPS/DB compromised/destroyed, public internet reaching agent API/MCP/internal DB, sync auth bypass;
   - irreversible external write the person did not approve or had stopped.
   State what does not block (cosmetic divergence the next refresh fixes, minor visual quirks). When information is hidden from users, explain from whom/why/what honest users might expose accidentally and what requires deliberately defeating measurement.
4. **Ask what would block or break this release.** State that the round reads the code; it does not build requests against a running system (unless explicitly asked and safe). Label every finding `INTRODUCED` or `PRE-EXISTING`. Require the literal triggering sequence and who performs it. A finding unable to name its trigger usually has none; requiring it exposes over-claiming before a fix is briefed.
5. **Request a numbered list:** claim, `file:line` evidence, what to change. Keep it terse, without praise, ranked. End with those most likely to bite. Ask the reviewer to state what it read and why it holds when no findings survive.

Do not include earlier findings, suspected files, your argument for the design, or a request for approval. A reviewer asked whether it approves will tell you it approves. For documented product limits, open `references/subject-scope.md` § Known limits.

## Triage — the part that goes wrong

**Question zero, before any other: say in ONE SENTENCE what actually goes wrong for the person.** If it does not sound bad read aloud, there is nothing to fix. "You land on one of your own items that a filter was hiding" dies unaided. The reviewer's severity label is part of its claim, and taking one at face value is how a clean release grows invented P1s.

**A severe consequence is never Low, however rare its trigger.** Ask what the worst real outcome is before asking how often it happens; rarity lowers a finding only when that outcome is small. Start with what the brief told the reviewer stays serious however exotic the trigger. A finding is at least High when it lets financial data be lost/corrupted silently, an agent act beyond its permission/origin, `read_only` write, a secret reach someone not entitled, public internet reach agent API/MCP/internal DB, a whole account's data vanish, or an irreversible external write happen without approval. One such event is too much: fix now, whatever its age. An irreversible external write the person did not approve or had stopped is not Low either. Lost work is weighed by size: a rare loss of one form's edits, minutes to redo, may be Low.

**Weigh how often a finding happens before fixing it, and prefer a simpler assumption.** A reviewer reports what the code permits, not what people hit, and its severity is a claim like the rest; check both. A failure seen in real use outranks a finding read out of code. A trigger that needs two uncommon conditions at once is Low unless it crosses a line above. When a fix would add machinery for a case almost nobody meets and no such line is crossed, state the limit, drop the case or refuse it with a clear message instead, and tell the owner. A system most people can understand beats one that serves every case.

**A trigger that needs a rare precondition is Low.** Usual ones:

- two people/apps/views acting on the same work at once;
- a system or environment failure, at the instant of an act or lasting;
- two acts within the same second;
- the person removing what running work stands on (deleting/restarting it mid-run);
- state only an unreleased build could have written;
- a device/width the product does not support.

The exception is crossing one of the lines above (lost/corrupted financial data, secret leak, permission/origin bypass, irreversible write). A stated limit is safe when the case stops loudly, with a refusal or a state the person can see and repair, and never produces a wrong result silently. Refusing at the door while work runs is often cheapest. Write each limit where the product keeps its assumptions (`docs/decisions.md` / documented limits / backlog), so a later round's report of the same case is matched against it rather than fixed.

**Record each finding's harm, who hits it and how often, and the line it crosses.** Write one sentence for each before the verdict, which follows from them; the reviewer's label is one more claim. Judge by the usage model the brief gave. A finding a later round reports again keeps its recorded verdict unless new evidence or a changed rule changes it. When a rule that judged findings changes, re-judge every recorded finding it covers still in code, stated limits included, before the next release. A principle with no place to write it down gets skipped under time pressure.

**Require literal steps, permitted execution and a person with a reason.** A finding that cannot answer these three questions is not a finding:

1. **What exact sequence produces it?** Not "an attacker could": literal steps in order.
2. **Does this system permit that sequence?** Check the code/topology that must allow it. This is where most die (e.g. DB/MCP ports not published; reverse-proxy allowlist; token required).
3. **Who does it, and why?** If it needs someone already holding the owner's session on the owner's own screen, they had the screen.

For layout/performance claims, or clustered findings, open `references/triage-cases.md`.

**Rank by what it costs this product, not by where it sits in the list.** Read user/business impact: who sees it, how many and at what moment. A widely seen error failing at a critical moment can cost more than its mechanism suggests. A recoverable flow met once can cost less than its label.

When deciding whether to accept a confirmed finding or add machinery to fix it, open `references/triage-cases.md`.

**A fix that did not need to happen is itself a defect.** Weigh branches, permanent complexity and new review surface against occasional actual harm. Run the fix's regression test on the tree before the fix. If it passes, the finding was false: revert the fix and keep the assertion. Apply `test-harness` for that rule.

When fixes interact, findings recur, or a repair records who decided, open `references/triage-cases.md`. It also covers rare cases, attacker assumptions, hidden information and polish.

**Say it plainly when a round is empty after triage.** "Three findings, none survive the usage model" is a result, expected on a well-built change.

**Read a clean round's argument, not only its verdict.** Code cited to prove safety can expose the same defect one surface over.

When a repair changes user-facing copy, shared doc claims or what the platform decides, open `references/triage-cases.md`.

## The stopping rule

**Stop at no INTRODUCED finding above Low and no High or Critical of any age.** A finding's level is the one Triage gives it, not the reviewer's label. Fix High and Critical now, regardless of age. Small releases reach that bar fastest; later releases review only their own commits.

**A Low goes to the owner's list, not into the loop.** An introduced Low needs no fix and opens no round. Record it with its round number and revisit trigger where pre-existing findings are recorded (`docs/decisions.md` / backlog / plan), and name it in the summary to the owner. Fix one only in a batch that already needs another round, or when the owner asks. Any fix is new code and gets a round.

If one mechanism draws findings two rounds running, open `references/triage-cases.md` before fixing it again.

When planning work in ingest, queue, sync or concurrency code, open `references/triage-cases.md`.

**Record pre-existing findings with their deferral reason and a revisit trigger.** Include the trigger because it is what gets the finding fixed. Use the product's durable backlog/decision log/plan. High and Critical are the exception: fix them now, regardless of age. Never silently drop a finding. The release summary states each round's finding count and what happened to each, including those not worth fixing and why.

**Number rounds in one sequence per repository.** Cite the number wherever outcome lands: fix commit, backlog/decision row, merge and release record.

**Verify every finding against code by hand before acting.** Cited line numbers are claims too, and so is the INTRODUCED label: check it against the released text (`git show <release>:<file>`). After every fix, rerun the tests it touches yourself or check the runner's own log of a builder's run (`delegation` § When it comes back); "it says it passes" is a claim, never a result. Record disproved findings as wrong beside confirmed ones, making the next round's hit rate legible.

**Final acceptance of review findings is the owner's** (AGENTS.md § 6): present your triage verdicts and recommendation; High/Critical cannot be silently deferred.

## How you can tell it worked

The last round came from a fresh clean session, on a recorded model (preferably another family), given only the brief, the git diff/range and this skill, with successful read evidence; it found no INTRODUCED finding above Low after Triage, with nothing fixed after it. No High or Critical of any age is open; every earlier finding was checked against code before being fixed or dismissed, and accepted Lows are recorded with reason and revisit trigger. The owner has the triage summary for final acceptance.

## Not this skill

For a design discussion or a delegated task, use `.agents/skills/delegation/SKILL.md`. For a targeted correctness/performance/security review inside the builder flow, use `.agents/skills/code-review/SKILL.md`. For release sequencing and owner go, use `.agents/skills/release-gate/SKILL.md`.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/reviewer-protocol.md` | clean-session protocol without CLI bindings: inputs, isolation checks, read evidence, failed-round criteria, model-family fallback | setting up or validating a review round |
| `references/subject-scope.md` | first release/history elsewhere, splitting oversized subjects, untracked/generated docs, coordinator notes, known limits, merges, phase cadence, first push destination | computing the review subject |
| `references/triage-cases.md` | triage for layout/performance claims, clustered findings, actor harms, choosing repairs, copy/docs/platform changes, sync/concurrency planning | triaging specific findings or planning fixes |
| `references/overlapping-phases.md` | reviewing beside the next build with worktrees, snapshot pushes, whole-range release round | parallel track builds during review |
