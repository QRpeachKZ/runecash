---
name: delegation
description: "'Заделегируй', 'спавни субагента', 'делегируй сборку, ревью или исследование', 'можно ли доверять его отчёту?', 'параллельные треки mobile/server': choose and brief a delegate, isolate tracks, verify the handoff. Tool- and model-agnostic."
---

# Delegation — a delegate is a partner

**A delegate knows only what you hand it, so brief the goal.** Say what you are trying to achieve and for whom. Name the constraints that bind, the traps a smart newcomer would walk into, and how the result will be proved.

**A brief with the goal in it comes back with judgement.** "Change X to Y" gets Y, even when Y is wrong. A delegate that knows the goal can answer "this step is redundant, here is why", and that answer often changes what ships. That is the return on a brief's length: not compliance, judgement.

**Manage a delegate the way a good owner manages you.** Give it the goal and context, then trust its judgement on the means instead of prescribing steps. Push back where you disagree; its view doesn't bind you.

**This skill is harness- and model-agnostic.** No specific CLI, vendor, or model is assumed. Use whatever fresh-session or subagent capability the current environment provides; a delegate must never silently share your context. For independent review, apply `.agents/skills/independent-review/SKILL.md`: a **fresh clean session with no builder context**, preferably on a **different model family**, receives the brief, the `git diff`/range and `.agents/skills/independent-review/SKILL.md`. Never review from the building session or a fork/resume of it.

**Choose models from `AGENTS.md` § Model Routing and `docs/decisions.md`.** If routing is not filled, pick an available model with judgement for the job and record the choice in the handoff/report; do not hardcode vendor CLIs or partner models in procedures.

## What never delegates

- **Decide what the product should do yourself.** Keep the thesis, scope, taste and interpretation of the owner's wishes with you.
- **Accept or reject review findings yourself.** Treat the finding and its severity as claims (`independent-review` § Triage); final acceptance is the owner's per `AGENTS.md` § 6, with your triage recommendation.
- **Keep operational changes and production credentials with the session agent.** Keep deploys, promotions, pushes, applied production migrations, persistent servers, workers, provider settings, secrets and drills with you, including development operational changes. Ask the delegate to make each step one command and name those commands; you run them. Development suite runs, including their test server and fixtures, are builder work within the brief's boundary.
- **Perform final verification yourself.** Run `just gate` and smoke, inspecting results, and check the delegate's other test runs by their evidence (§ When it comes back).
- **Judge whether a stage is done yourself.** A delegate's handoff supplies evidence for that judgement.

## When it is worth handing off: size, not time

**If the brief would be nearly as long as the diff, write the diff.** A delegate must rediscover the file, conventions and surrounding code before changing anything.

| Situation | Who |
|---|---|
| You know the file and the line, and the change is mechanical | **you, directly** — no brief, no round trip |
| It needs exploration, or you are unsure of the mechanism | a delegate |
| It needs real test coverage | a delegate, or one focused test you write yourself |
| A naive fix would walk into a trap | a delegate, **with the trap in the brief** — this is where a long brief earns out |

- **A build round that has made no writes on a small change is stopped.** Kill its leftover process and write the change in-session, keeping your responsibilities and the requirement for independent review.
- **Use the parallelism or don't pay for it.** Work while a background delegate runs. Waiting pays delegation's latency without gaining its throughput.
- **Keep work whose reasoning you need yourself.** Also keep synthesis that needs everything held in one head.

## Parallel tracks and isolation (`mobile/` / `server/`)

RuneCash has two independent product tracks and one shared contract boundary:

- **Track A (`mobile/`)** — Rust, SQLite WAL, Rune UI, `runecash-sync`.
- **Track B (`server/`)** — Python FastAPI, PostgreSQL, Docker Compose, `runecash_mcp`.
- **Shared:** `contracts/`, `AGENTS.md`, `PLAN.md`, `docs/`, `justfile`.

Rules:

- **Never two writers in one working tree.** Concurrent builders get separate branches and separate `git worktree` checkouts (details in `references/parallel-tracks.md`). Without separate worktrees, run them one at a time.
- **Isolate by track area.** Track A builder edits `mobile/`; Track B builder edits `server/`. Shared files (`contracts/`, `AGENTS.md`, `PLAN.md`, `docs/`) are coordinator-owned: a builder proposes exact edits in its handoff; the coordinator applies them. If a stage genuinely requires both tracks' code, split by track or give one writer the shared contract change first and freeze it.
- **Contracts are frozen.** Do not change `contracts/*` inside a builder brief. A contract change requires a decision in `docs/decisions.md`, updating both tracks and shared scenarios; apply `release-gate`'s backend-first / contract-compatibility rule when a mobile client depends on new server behaviour.
- **Merge through an integration branch or coordinator review.** The coordinator reads each diff and runs touched/new tests after merging; resolve shared-ledger conflicts by keeping both sides' entries (plan, decision log, docs). Concurrent briefs reserve shared numbers (migration numbers/timestamps, if any) explicitly. Keep review rounds sequential within a branch.
- **Model and workspace selection:** choose the builder model from `AGENTS.md` § Model Routing for the track; if unavailable, use the recorded fallback. The reviewer is a clean session, preferably another family — see `.agents/skills/independent-review/SKILL.md`.

## The brief

Three things, and the first is the one most often skipped:

1. **Explain what you are trying to achieve and why.** Name the decision this handoff feeds. In the owner's terms, "we are choosing between A and B" lets a delegate suggest a third option or challenge the question.
2. **State the constraints that bind, including the do-nots.** Explain traps that would make a plausible local fix wrong in the larger system. For RuneCash: invariants from `AGENTS.md` § 2 / `DESIGN.md` (Local-First, UUIDv7, `amount_minor > 0` integer minor units, 2-level categories, per-currency separation, `origin` from token/instance config never a tool argument, agent default `confirmed`), frozen contracts, track boundaries, what may not be touched (commits/pushes/production migrations/deploy/secrets), and any `mobile/`- or `server/`-specific test commands. For screens: name `.agents/skills/ui-design/SKILL.md` and the jobs map rows; for tests: name `.agents/skills/test-harness/SKILL.md` and `just gate`.
3. **Define proof for this handoff, including checks you must run.** The builder runs its tests and fixes failures before handoff; name its development test access and serialize suites on shared data. The session agent applies new development migrations before the builder runs dependent tests. Keep the handoff's done-when narrower than the stage's; final verification and stage judgement stay with you. If a tool or platform blocks a check, name the concrete limit and who runs it: "Write it; I run it." Report those checks as "written, not run", rather than inventing counts or marking the stage done. Use `references/brief-template.md` to plan test access and handback.

**Ask it to exercise every existing screen/API/function the stage touches, not only its own.** Ask for this explicitly in the brief, including code the delegate did not write and existing tests that read a file it moves or splits.

- **Compress the evidence, not the context.** Three log lines beat twenty lines explaining how you reached your conclusion. Keep the goal, binding constraints and traps at full length. A terse brief can produce a locally correct change that fails in the larger system.
- **The brief is the delegate's entire reality.** Ask it to confirm or refute every consequential claim against primary sources. Treat absence claims as extraordinary. When a fact changes mid-build, append a dated "Added while you build" section to the brief file. Keep that file complete rather than relying on a side message.
- **Prescribe means only when they are hard requirements.** Leave paths, filenames, libraries, structure and presentation choices to the delegate's judgement. "The existing system uses X" gives context; a choice you disagree with is something to discuss.
- **Long briefs go in a file.** Pass them by path or content, rather than as a long inline argument, to avoid quoting/permission traps.
- **Name ranges, not pinned commits, in a reusable brief.** Use `git log --oneline <last-reviewed>..HEAD` to fail loudly when a range is stale.
- **Use the brief template and request its handoff.** Start from `references/brief-template.md`, asking for what it built, choices where the brief was silent, spec corrections, blockers and validation actually run. It also names commands for you and what must be redeployed after the push.

For a contract shared by tracks, apply the backend-first / compatibility rule in `.agents/skills/release-gate/SKILL.md` before handing off a build.

## Peer discussion

**Bring a peer in while it can still change the framing.** Use a fresh session, preferably another model family, to test an angle, load-bearing claim or unvoiced critique. Keep routine drafting and mechanical work in the session.

**State the goal once and give the peer enough context to challenge it.** Explain the reasoning behind non-obvious decisions. Give the peer room to choose format, libraries and steps unless binding.

| Give it | Example |
|---|---|
| Target and audience | "A choice about whether retries belong in the sync client or the server outbox" |
| Established facts | Logs, measurements, contract quotes, the owner's words, prior attempts |
| Actual draft | The artifact and alternatives already considered |
| Reasoning and uncertainty | What you rejected and why, what still binds the decision and how you'll prove it |

**Iterate in the same conversation with specific reactions.** Agree where it is right, push back on surprising choices and name missed constraints. Three to eight turns is normal. Keep iterating while a critique, disputed choice or option remains untested. Converge before surfacing; if a real deadlock remains, state the disagreement plainly and ask the owner when intent would change the work or only the owner knows a fact or constraint that would reshape it.

## Model and effort (general)

- **Set the model explicitly on every spawn.** Inheriting the parent's model is never a routing decision; it is the absence of one. Choose from `AGENTS.md` Model Routing for the role; if unavailable, use the recorded fallback or choose the best available and report it.
- **Route by the job, not by how important it feels.** Use cheaper/smaller tiers for bulk mechanics without judgement (renames, parsing, log scans); mid tier for scoped research, code exploration and building to a written spec; top tiers for multi-step reasoning and judgement bottlenecks (architecture, adversarial review, taste).
- **Use the top tier adversarially.** For example, ask "refute this audit" to test your own conclusions against the reviewer's reasoning.
- **Consult up.** A cheaper parent running a plan spawns one top-tier child for a judgement-heavy step, packs the brief with full context, the why and the specific decision, then treats its answer as the ruling on that step.
- **Pull down, decide up.** For data work, the child pulls and reduces to a table; the parent decides what it means.
- **Check the effort actually used where the environment exposes it.** If a child's answer looks shallow for the tier, rerun the step a tier/effort up rather than trusting it.

## Several agents at once

- **Parallelise on evidence, not impatience.** Measure file overlap before deciding which changes can run together (`git show --stat --name-only --format= <ref>` per planned change).
- **Never two writers in one tree.** Give concurrent writers separate worktrees and branches. Two writers in one tree can silently overwrite each other's work.
- **Worktrees carry their own dependencies.** Remove links to shared dependency directories before removing a worktree; never remove a worktree whose dependency link points to another checkout. For Rune Cash's Rust/Python, each worktree builds its own target/venv or uses a safe isolated cache.
- **Parallel stages merge through an integration branch.** Give each stage its own branch and worktree. The coordinator reads each diff and runs touched and new tests after merging. The phase series reviews the integrated result before its deploying push; no clean round per stage is required. Two passing branches can fail together when one changes a fixture's required fields. Resolve shared-ledger conflicts by keeping both sides' entries: plan, decision log, docs/coverage. Concurrent briefs reserve shared sequence numbers, including each migration number and timestamp floor; state which migrations are applied and which are only written.
- **Every merge checks new migrations' timestamps against the ledger.** Run the migration listing/check on the database that will receive them.
- **Parallel sessions share more than a tree.** Give concurrent sessions separate test databases/accounts or run them sequentially; scope background workers away from test fixtures/development data.
- **The binding constraint is usually review, not build.** Keep review rounds sequential within a branch. Each round needs a stable account of changes since the last. Findings arrive only when a round runs, and fix commits produce the worst defects. Parallel building cannot shorten that chain.

## While it runs

- **Don't edit a tree a delegate is building in.** Wait or use another worktree.
- **Never `git checkout -- <file>` (or `git restore`) on a tree carrying uncommitted work.** Either destroys everything uncommitted in the file, a delegate's whole build included. Undo a probe by re-editing the exact change back, or use `git stash push -- <file>` around it. Commit a build before deliberately breaking it to verify a test.
- **Long runs go detached, with a completion marker.** Watch the marker for completion. Shell timeouts kill process trees. Keep state in files that survive your context window.
- **When a build runs late, measure where the time went before changing the model.** Split elapsed time into model time, gate runs, review rounds and waiting on a person. Read logs and timestamps rather than trusting impressions.

## When it comes back

- **A delegated diff is unreviewed code.** Read it before believing it. Its independent review comes before anything ships or deploys; in staged work it is the phase's series (`independent-review` § When).
- **Check the disk before believing a round happened.** Inspect `git status`, `git diff`, file times, and worktree state, since a run without write access can return a convincing report with no changes.
- **Check its test evidence, and rerun what that evidence does not cover.** A builder's passing report remains a claim; the runner's own log is evidence. Rerunning suites it just ran costs minutes and catches nothing a checked log misses. Per suite, the handoff gives the command, runner's counts and the path of its full log. The builder opens that log at launch with the time, checkout and command as typed, never with a secret expanded; runner output and exit code follow; the log stays outside the checkout. Check the run started in the diff's checkout after its last edit, and its log ends with those counts and a passing exit code. Rerun tests the change added or changed, any it touches that the command left out or skipped, and every suite whose log is missing, stale, mismatched or from another environment. A run that reports skips without naming them counts as skipping every test the change touches. Full gates stay your own runs (`release-gate` § Stage and phase close). Read every line it adds to a coverage map or status file; take stage-completion evidence from runs you checked, never invented counts.
- **Compare the test inventory before and after each delegated turn.** Check specs, cases and captured states. Send back cuts the brief did not ask for.
- **Before passing a delegate's "commands for the owner" up, do every one you can.** Use an API/command/key you hold and reread the result. Escalate only what needs a person: a dashboard-only click, a secret, money or taste.
- **A builder's objection that is a product decision goes to the owner.** Give it its own handoff section, separate from corrections you can accept yourself.
- **When you take a handoff over, put a dated status line at its top.** Say whether it is merged, which rounds reviewed it, where deployed, what still waits. Keep your changes in their own section, leaving the delegate's text as written.
- **Audits record `HEAD` and `git status --short` at the start and again before delivering.** Put this in the audit brief. Reverify findings about deleted, moved or renamed files against current `HEAD`.
- **Repeated correct fixes that don't work mean the model of the problem is wrong.** Stop fixing after the second failed fix and distinguish two mechanisms with an observation (headless Rune frame/tree, log line, or an owner-answerable question). Green tests that exercise a sequence the user never receives turn "I don't understand this" into "this is fixed".
- **"Ready to test" means testable with nothing to do first.** Build/install/deploy on the surface the owner uses and say what needs reloading or reinstalling. Complete the handoff, or state remaining edges plainly.

## How you can tell it worked

You can verify the delegate's report without asking it anything, and you repeat no result of its that you have not run yourself or checked in the runner's own log. Parallel tracks stayed isolated, shared contracts stayed frozen, and the reviewer has no builder context.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/brief-template.md` | a brief's skeleton, with what each part is for, and the handoff the delegate writes back | writing any brief longer than a paragraph; reading a handoff |
| `references/parallel-tracks.md` | branch/worktree isolation for `mobile/` and `server/`, shared-file ownership, merge and review snapshots, model-agnostic reviewer handoff | delegating parallel work, merging tracks, or setting up a review worktree |
