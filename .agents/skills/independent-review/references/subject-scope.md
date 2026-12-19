# Choosing and preparing the review subject

## Before the first release or when history began elsewhere

**Before the first release, review the whole history at `HEAD` plus the working tree.** Earlier phase series cover their phases; they do not replace this whole-product review. Include the first commit: a push sends every commit. Use a range starting from the repository's first commit or review every file/line `HEAD` holds plus any lines history removed; a clone/fork whose history began elsewhere gets the same whole-history review. The source repository's tags/branches are not RuneCash's releases. Before any release, nothing is live; the brief therefore marks every finding `INTRODUCED`, including code that came with history.

## Dividing an oversized subject

A range too large for one round is split, never shortened, in one of two ways:

- **Split by commits when the history falls into stages.** Give each round a contiguous slice and the rest of the range as context, oldest first. Each later round reads earlier slices for interactions. This fits a few build stages.
- **Split by surface when the history does not partition.** Each round takes the whole range and reads its assigned area in full, with other areas named as context. RuneCash surfaces: `mobile/` domain/store; `mobile/` sync + sync protocol; `server/` API/DB/token/origin/analytics; `runecash_mcp` + agent skills/automation; `contracts/` + snapshot/migration utility; UI/design kit. Together the areas cover every changed file. Area rounds read one still snapshot and run in parallel, each with its own brief and output path so concurrent rounds do not all read the last brief written.

## Untracked files and generated docs

**List and account for every untracked file.** Include all untracked files that belong to the change (including their content) in the snapshot/diff; an untracked symlink is named and never followed, since its target may sit outside the checkout. For anything outside the change, delete only what this session generated; otherwise `.gitignore` it or ask the owner before the round. A subject much longer than `git diff --stat` suggests usually signals untracked/generated files — investigate before reviewing. Never include `.env`, secrets, credentials or real owner data in the diff/brief; stop and flag if present.

Give generated docs as context for code questions, not review subject; prose can exhaust a round that fits code and tests.

## Coordinator notes

**Keep coordinator notes out of the review subject until its series closes.** Suspected defects and running triage steer a fresh reviewer. Commit those notes only after the series' final code-clearing round, or keep them outside the repository until the series closes.

## Known limits

**Point reviewers to documented product limits and reassess those the change worsens.** In the usage model, point to the existing section recording accepted limits (e.g. `docs/decisions.md` / documented limits / backlog). Ask for findings when the change broadens a trigger or increases harm. The usual bar for High/Critical still applies. Keep earlier findings out of the brief.

## Merges, removed code and excluded paths

**A range that contains a merge also carries the range's cumulative diff.** `git log -p` shows merge commits without their diffs, omitting conflict resolutions or edits inside merges. Add the cumulative diff for `A..B` and `<sha>^!`; a bare ref such as `HEAD` needs none because its subject includes every held file and every line removed in history. Each commit's change appears again, nearly doubling the subject; size accordingly. **Send the net diff when a range wrote code and later removed it.** With `A..B` or `<sha>^!`, keep the one-line commit list and replace each commit's patch with the range cumulative diff and every line history removed, which a push still sends. Exclude paths not part of the change (e.g. working notes from earlier series) explicitly and say so.

## Phase size and review cadence

Size phases for agents: a few hours of builder turns, ending in something the owner can try and deployable/verifiable. A first version usually needs two to four phases. A sprint is an analogy, not a human timetable. A stage is one consistent, testable piece inside a phase; a delegated piece is part of a stage.

- **Choose the split and cadence, and state them before building.** The coordinator chooses what agents can handle and what improves quality without needless delay. The plan names the phase split, review cadence and rough builder-hour estimate. Repository instructions or the owner may set another cadence; record it in `PLAN.md`. Findings land later on a larger diff; split an oversized subject by stages' commits or area, never shorten it (`SKILL.md` § The subject).

## Before the first push or a push with side effects

- **The first push goes only where the owner named.** Every push URL from `git remote get-url --push --all origin | sed -E 's#//[^/@]*@#//#'` must name that repository. If any URL differs, push nothing and ask.
- **A push can have side effects beyond the deploy.** A VPS pull/Compose update may apply migrations or restart services, or a hook may publish. Complete prerequisites before pushing, such as applying and verifying development/permitted migrations by hand and taking a production backup, so the push finds nothing pending. A production migration waits for the owner's go; apply `release-gate`. Keep files not intended to run out of any integration's pickup location.
- **A push to a branch that deploys closes the round:** push only the snapshot the clean round reviewed, never a moving branch tip (`overlapping-phases.md`).

## What the brief may not contain

Do not paste earlier findings, suspected files, the coordinator's design argument, or a request for approval. For documented limits, point to the limits doc as context, not as a list of findings. Generated prose stays out of the subject; code questions get it as context only.
