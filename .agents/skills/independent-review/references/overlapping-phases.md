# Running a round beside the next phase

When the next phase (or the other track) builds during review, separate the checkouts. For a serial round, keep one checkout still.

**Run the closing series beside the next phase in its own checkout.** An optional advisory stage round uses the same isolation and clears nothing. Their safe overlap depends on the checkout, not the commit.

**Commit means "reviewed from here". Push means "this round is closed".** Local history is working state. A deploying branch receives only the state a closing series or the wording exception in `SKILL.md` cleared. Advisory stage rounds clear nothing. Before hosting, a phase can remain local. A production/VPS push remains a release and requires the owner's go.

```sh
# 1. tests green on the coordinator's own run, then freeze the subject
git add -A && git commit -F - <<'EOF'
<message>
EOF
SNAP=$(git rev-parse HEAD)

# 2. give the reviewer its own checkout of that exact commit, under a name
#    no other session on this machine is using (git worktree list shows taken ones)
git worktree add ../runecash-review-<phase> "$SNAP"

# 3. review there while the next phase builds in another tree. In the worktree
#    the range ends at HEAD / the snapshot ($RELEASED..HEAD, <last round>..HEAD),
#    never at a moving branch name.
#    Prepare brief/diff artifacts outside the repo; give the clean-session reviewer:
#    - the task brief (goal, binding files, usage model, what stays serious)
#    - git range/diff (or read-only access to this worktree + exact commands)
#    - .agents/skills/independent-review/SKILL.md
# 4. when a round closes with no INTRODUCED finding above Low and no High or
#    Critical of any age, push the snapshot THAT round reviewed — never the branch
#    tip, which may hold the next phase's commits.
#    If a fix followed the last full gate run, the full gate passes on that snapshot
#    first, in a checkout of it when the main tree has moved on.
SNAP=$(git -C ../runecash-review-<phase> rev-parse --verify HEAD)
git push --no-follow-tags origin "${SNAP:?}:refs/heads/<branch>"

# 5. remove the review worktree when no longer needed
git worktree remove ../runecash-review-<phase>
```

- **If you linked shared dependencies into the worktree (e.g. Rust target or Python venv), remove the link first; never let `worktree remove --force` delete through it into another checkout.** On Windows, remove junctions with `cmd /c rmdir` (Git Bash `cmd //c rmdir`), not recursive delete. Alternatively give the worktree its own build/venv/target directory.
- **Push the snapshot, not the branch.** Once pushes deploy, the branch tip can ship unreviewed commits made by the next phase during review. Those commits belong to the next round's subject.
- **The worktree is the load-bearing part.** Committing alone isolates nothing. The reviewer deliberately reads the working tree and diff because a diff cannot show interactions. Pointing it at the builder's tree produces findings about half-written code that no longer exists that way.
- **The whole-range release round must see everything together.** Parallel review finds issues against code that has moved; fixes land on a changed tree. A structural finding can cost newer work. That trade is fair at a phase boundary with a settled foundation, never at the end.

## Parallel tracks `mobile/` and `server/`

Track A and Track B builders use separate branches/worktrees (`delegation/references/parallel-tracks.md`). A review round reads the integrated snapshot (after coordinator merges) or one track's snapshot with the other track's frozen contract as context; it does not point at two moving trees. Shared files (`contracts/`, `AGENTS.md`, `PLAN.md`, `docs/`, `justfile`) are coordinator-owned and should be committed in a known state before the round is frozen.
