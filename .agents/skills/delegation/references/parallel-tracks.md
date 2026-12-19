# Parallel tracks: isolation, shared files and review snapshots

RuneCash develops two tracks that must not step on each other's working tree while sharing frozen contracts.

## Working rules

- **One writer per working tree.** `git worktree list` shows taken checkouts. Never run two builders in the same checkout.
- **Track A (`mobile/`) and Track B (`server/`) build in separate branches/worktrees.** Suggested branch prefixes (not mandatory): `track/a-<stage>`, `track/b-<stage>`. Use `git worktree add ../runecash-a-<stage> -b track/a-<stage> <base>` and similarly for B if the coordinator is not switching branches in the main tree.
- **Shared files are coordinator-owned:** `contracts/`, `AGENTS.md`, `PLAN.md`, `docs/`, root `justfile`. Builders propose edits in their handoff; the coordinator applies them. This avoids merge conflicts in the files every task reads.
- **Contracts stay frozen during a stage.** If a builder finds a contract ambiguity, stop and record the question in the handoff and `docs/decisions.md`; do not edit `contracts/` locally. A contract change is its own task: decision, both tracks updated, reference scenarios updated, both gates green.
- **Shared sequence numbers reserved up front.** If two briefs touch server migrations (or snapshot/test fixture ids), the coordinator assigns migration numbers/timestamp floors in the brief and records which migrations are only written vs applied to development.
- **Backend-first / compatibility:** when mobile relies on new server behaviour, ship server first per `release-gate`; protocol changes are additive and old clients keep working. Do not rely on a server capability mobile hasn't received; degrade or gate on received data, not a version number where possible.
- **Parallel sessions share external resources.** Use separate dev databases/test data where possible, or serialize heavy/gate runs. A background worker/server must be scoped away from test fixtures and development fixtures used by a suite. Only one agent runs the full gate on shared development data at a time.

## Merging

- Merge each track branch into the integration/product branch through the coordinator (or open a review-ready branch if the owner prefers). The coordinator reads the diff, applies router rows, and runs touched/new tests; after both tracks merge, run `just gate` on the integrated result.
- If both tracks changed shared docs/ledgers, resolve by keeping both sides' entries; never silently discard one side.
- The phase series reviews the integrated snapshot; clean rounds per stage are not required, but a stage's tests and touched suites must be checked.

## Review snapshot (clean session, clean checkout)

For a serial review round, keep the checkout still (no edits while the reviewer reads). For a phase or advisory round that overlaps the next build, isolate the snapshot in a worktree so the reviewer sees exactly the reviewed state and the builder keeps working:

```sh
# 1. tests green on the coordinator's run, then freeze the subject
git add -A && git commit -F - <<'EOF'
<message>
EOF
SNAP=$(git rev-parse HEAD)

# 2. give the reviewer its own checkout of that commit (name not already in use)
git worktree add ../runecash-review-<phase> "$SNAP"

# 3. review there while the next build proceeds in its own tree.
#    Range ends at the snapshot, never at a moving branch tip.
#    Prepare a brief file and the diff/range artifacts outside the repo:
#    - task brief (goal, binding files, usage model, what stays serious)
#    - git diff/range summary + full diff (or provide the range and read-only access)
#    - .agents/skills/independent-review/SKILL.md
# 4. A round clears only when there is no INTRODUCED finding above Low and no
#    High/Critical of any age (see independent-review Triage). Push the exact
#    snapshot the clean round reviewed, never the moving branch tip.
SNAP=$(git -C ../runecash-review-<phase> rev-parse --verify HEAD)
git push --no-follow-tags origin "${SNAP:?}:refs/heads/<branch>"

# 5. remove the review worktree after it is no longer needed
git worktree remove ../runecash-review-<phase>
```

- **Push the snapshot, not the branch tip.** Once pushes deploy, a branch tip can carry unreviewed commits made during review.
- **The worktree is the load-bearing part.** Pointing the reviewer at the builder's tree produces findings about half-written code that no longer exists.
- **Keep briefs, reports and evidence outside the repository** (or in gitignored scratch locations), never committed with the code.
- **A whole-range release round must see everything together**; do not run a parallel structural review beside a build at the end of a release.

## Model-agnostic reviewer handoff

1. Choose the reviewer model from `AGENTS.md` § Model Routing; prefer a **different model family** from the builder. If the preferred is unavailable, use the recorded fallback; if no other family can run, use a fresh clean session of the builder's family and record why. Never resume/fork the builder's session.
2. Start a fresh session with no builder conversation, memory off where possible, read-only tools, no MCP/connectors, high reasoning effort where configurable. Switch off project/user instructions where the environment allows; if something cannot be switched off, name it in the round report.
3. Give it only: the task brief, the `git diff`/range (or read-only checkout at the snapshot with the range), and `.agents/skills/independent-review/SKILL.md`. Do not include earlier findings, suspected files, or your design argument.
4. Require the report to name what it read, what it expected to find, findings with `file:line` evidence, claim, fix and INTRODUCED/PRE-EXISTING labels. A short clean answer with no read evidence is a failed round; retry with a fresh session. Record the reviewer model/family and anything left enabled.
