# Clean-session reviewer protocol (no CLI bindings)

This reference defines the observable requirements for an independent review round. Any fresh-session or subagent mechanism can implement it; no specific CLI, vendor or model is required.

## What the reviewer must be

- **A fresh clean session** with no builder conversation, no inherited memory of the build, and no access to the builder's scratch reasoning. Never resume, fork or spawn a subagent of the builder session.
- **Preferably another model family** from the builder, chosen from `AGENTS.md` § Model Routing. If unavailable, use the recorded fallback. If no other family can run, a fresh clean session of the builder's family is allowed; record the reason. Every role has a fallback; a review round is never skipped. Final stop if no fresh session can be started at all: report blocked to the owner.
- **Read-only**: read/search/navigation and git read commands only; no writes, no package installs, no state-changing commands, no MCP servers/connectors, memory off where configurable. Project/user instruction files are switched off where the environment allows; if not, record exactly what still loads. `AGENTS.md`/`DESIGN.md`/`contracts/` named in the brief are binding specs, not hidden context.
- **High reasoning effort** or the highest practical setting for the chosen model where configurable.
- **Isolated input:** only (1) the task brief, (2) the `git diff`/range (and working-tree snapshot if uncommitted) or read-only checkout of the frozen snapshot with the range, (3) `.agents/skills/independent-review/SKILL.md`. No earlier findings, suspected files, design arguments, builder notes or owner signals about approval.

## What the reviewer receives

The brief follows `SKILL.md` § Writing the brief, five parts in order:

1. two-sentence product description + binding spec files + how pieces fit/trust boundaries;
2. subject from git (range and diff; or exact commands on the read-only snapshot);
3. usage model and what stays serious however rare, plus what does not block;
4. request: what would block/break this release; label findings `INTRODUCED` / `PRE-EXISTING`; require literal trigger sequence and actor; read-only code review (no building requests against a running system unless explicitly asked and safe);
5. numbered list format: claim, `file:line` evidence, what to change; terse, no praise, ranked; if no findings, explain what was read, what it expected to find and why it holds.

Keep the brief, diff artifacts, report and read evidence outside the repository (scratch directory). Never commit build/review artifacts with the code.

## What counts as a valid round

A round is valid only when all hold:

1. **Read evidence exists:** saved logs/transcript or event record show successful read/search/git commands that printed the subject's content, or the report explicitly names files and lines it opened/read with enough detail to confirm. Refused reads without any successful reads fail the round. A refused write is fine (read-only isolation working).
2. **Substantive output:** a genuinely empty round argues its way there over paragraphs. Accept a short round only if saved read evidence shows the subject's content was printed and the report names what it read and why it holds; otherwise treat as failed (roughly <800 characters or no reasoning = failed).
3. **Reviewer identity recorded:** model/name/family, session isolation, whether another family ran, what instructions/tools/memory/MCP could not be switched off, round number, range/snapshot commit, brief/report/evidence paths.
4. **No steering:** the inputs did not contain earlier findings, suspected files, builder argument or an approval request.

## Failed or blocked rounds

- **Short/empty without read evidence:** failed; retry with a fresh clean session (optionally another model/fallback). Do not count it as a clean round.
- **Reviewer could not open files or was blocked by policy:** failed; fix environment/access or split subject; never clear on it.
- **Reviewer hit a safety filter mid-round:** record failure; treat partial output as unusable review evidence; clarify authorized defensive read-only source inspection scope in a fresh round if possible; keep safety controls; stop if blocked.
- **Reviewer ran out of context/room:** preserve any findings emitted before failure and verify them; split the subject by commits/area (`subject-scope.md`), never shorten the range.
- **Reviewer attempted a write or used disallowed connector:** discard the round if the tree changed or context was contaminated; verify tree unchanged, reset clean snapshot, retry.
- **No fresh session available:** stop; tell the owner the review is blocked. Do not self-clear or skip.

## Manual acceptance of findings

1. Read the report and read evidence; check tree unchanged (`git status`).
2. Verify each cited `file:line` against the snapshot/released text by hand. Confirm INTRODUCED vs PRE-EXISTING with `git show <release>:<file>` when needed.
3. Triage severity/frequency per `SKILL.md` § Triage; write a one-sentence harm and verdict for each. Record disproved findings as wrong.
4. Fix what the bar names; run regression and touched tests; re-snapshot; start a fresh round on the changed state (narrowed to commits since previous round, whole unreleased range as context).
5. Stop only when a valid round has no INTRODUCED finding above Low and no High/Critical of any age remains; list accepted Lows for the owner; final acceptance is the owner's.

## Model-family fallback

Default preference: another family → recorded fallback in another family → recorded fallback in builder's family → fresh clean session of builder's family (recorded). Never: builder session/subagent/fork, skip review, accept failed round. A repository may rank reviewers but cannot rule out a review; if a named reviewer cannot meet isolation, use fallback and record the gap.
