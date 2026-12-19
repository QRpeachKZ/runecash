# A brief's skeleton, and the handoff that comes back

## Before dispatch

**Give builders development test access by default within a safe boundary.** Keep file-only builds within their existing boundaries. The session agent retains operational changes and production credentials. When the environment or chosen boundary blocks development access, the session agent runs every suite, returns failures to the builder and rechecks fixes; budget more time for that loop.

**Check the planned model's availability/quota against the phase estimate.** Use whatever usage/availability signal the environment provides. Estimate from measured usage on similar work when possible; mark missing data as unknown. Warn the owner if quota will likely run short; keep the planned builder if a rough estimate is the only reason to switch, and reassess after the first stage. Record the chosen model/fallback from `AGENTS.md` Model Routing.

## The brief

**Start the brief with the goal the delegate cannot infer from code.** Copy the sections below, fill them and delete what doesn't apply.

```markdown
## Goal — what we're trying to achieve, and why
<The outcome in the owner's terms: who it is for and what changes for them.
 The decision this feeds, if any: "we are choosing between A and B".>

## Where things stand
<What is known, with evidence compressed: three lines of log, failing test name,
file and line suspected. Paste the artifact, not a description. Name what you
already ruled out and why. Prior art or a related implementation in this repo:
what it learned, files to read (read-only), and what doesn't apply.>

## Track and branch
<Track A (mobile/) or Track B (server/) or coordinator/shared.
Branch + base, git worktree path if parallel. Shared files (contracts/, AGENTS.md,
PLAN.md, docs/, justfile) are coordinator-owned unless explicitly assigned.>

## Constraints that bind
<RuneCash invariants from AGENTS.md § 2 and DESIGN.md: Local-First, UUIDv7,
amount_minor > 0 in integer minor units, strictly 2 category levels,
per-currency separation, open origin bound to token registry (never a tool
argument), agent writes default confirmed, no LLM arithmetic. Frozen contracts
in contracts/. Files that are generated and never hand-edited. What may not be
touched (commits, pushes, production migrations, deploy, secrets, .env).
For a stage built beside another: shared numbers it takes (migration number
and timestamp floor), which migrations are applied vs only written. Review-round
lessons since the brief was first written, or the file that holds them, folded
in before the builder starts. Who commits: if the builder's environment cannot
write the main checkout's git directory (a linked worktree's index lives
there), the coordinator does.
For a change with screens: read .agents/skills/ui-design/SKILL.md, the jobs
map rows it serves, the kit README, and the data rules that stay out of the copy.
For a change that writes or runs tests: read .agents/skills/test-harness/SKILL.md,
the product's test docs/coverage map, and the gate command (just gate).>

## Traps
<The plausible fixes that would be wrong, and why: "do not fix this in X — the
same value feeds Y". Examples: don't fix cross-currency total in the UI while
leaving the report query summing currencies; don't expose origin as an MCP tool
arg to "simplify" testing; don't change contracts/ from one track.>

## Load-bearing claims to check
<Any claim your conclusion will rest on. Ask the delegate to confirm or refute
it against a primary source, not assume it.>

## Builder boundaries
You never deploy, apply production migrations, push to a deploying branch, change
a provider/VPS setting or secret, or read production credentials/.env. You make
no machine-level change outside the worktree and no link/junction pointing
outside it; a test that needs either stops and names it. Only one agent runs
suites on shared development data at a time; coordinate the window with the
coordinator. Heavy suites run one at a time on one machine. Hand new development
migrations to the coordinator to apply before running tests that need them.
When the boundary permits, run development tests with dedicated test data and
fix failures before handoff. Use just recipes (the root task runner) as the
single gate entry point once available; name any command not yet wired into it.
<Name which development systems/test data the builder can reach. If the
environment or boundary blocks that access, name the concrete blocker and assign
every suite and recheck to the coordinator. Record any checks handed back.>

## What stays with me
<Deploys, promotions, pushes, applied production migrations, persistent servers,
workers, provider settings, secrets, drills and production credentials, including
development operational changes. Suite runs and their test servers/fixtures are
delegated within the boundaries above. Make each operational step one command
and name it.>

## How it's proved — done, for this hand-off
<What the delegate can finish where it runs: code, its tests run and fixed,
current doc lines, the handoff. Name each changed journey and its committed
end-to-end/headless scenario spec. Where the tool/platform cannot run a suite,
name the concrete blocker and who runs it: "write it; I run it". Exercise every
existing page/API/function the stage touches, not only new ones. The stage's own
done-when, when it needs real systems, stays with the coordinator.>

## Scope
<The files or area it may change. The range under review, named as a git range
(`<last-reviewed>..HEAD`), never a pinned commit in a reusable brief.>

## Added while you build
<Dated, appended when a fact changes mid-build; never a side message.>
```

What a brief does **not** carry: a step-by-step procedure, prescribed filenames or libraries that are not hard constraints, your argument for why the design is right (for a reviewer, that is steering), or what an earlier reviewer found (for a fresh review round, `independent-review` § Writing the brief).

## The handoff the delegate writes

Ask for it by name in the brief, as a file beside the brief. Each part is there because a handoff without it once cost a round or a day:

```markdown
<Status line, added by the coordinator when taking over: dated — merged,
 reviewed in which rounds, deployed where, what still waits.>

Branch and base. Which development suites it ran and which systems they
touched; no operational changes. "This is a code handoff, not the stage done."

## Built
## Choices where the brief was silent      <each with its reason>
## Where the spec needs correcting         <with the docs that say so>
## Decisions this brief forced             <product decisions the owner should
                                            make, kept apart from corrections:
                                            two of the brief's rules that
                                            can't both hold, say>
## Blockers                                <stated as blockers, never as a
                                            claimed fix; an unreproduced bug
                                            stays open, with what to capture
                                            when it recurs>
## Validation actually run                 <per suite: command, exit code and
                                            counts as the runner printed them,
                                            each skipped test by name, path of
                                            full log kept outside checkout,
                                            opened at launch with time, checkout
                                            and command as typed (no secret
                                            expanded) and ending with the exit
                                            code; whether any runs overlapped;
                                            what was written but not run; any
                                            attempt that may have reached a real
                                            system>
## Commands for the coordinator            <each operational step as one command>
## Integration notes                       <for stages built in parallel: what
                                            to merge or apply first>
## Release follow-through                  <what must be redeployed after the
                                            push: server container, mobile build,
                                            MCP instance, etc.>
## Deferred candidates
## Doc mismatches noticed, not caused      <left for the owner, not reconciled>

## Coordinator's changes                   <added by coordinator, dated; the
                                            delegate's text above stays as written>
```
