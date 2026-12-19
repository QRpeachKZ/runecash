# Headless Rune captures and the exploratory pass

The visual harness and the person who looks at it. A capture is a rendered PNG frame (plus element-tree dump) produced by a headless Rune scenario; the exploratory pass is the coordinator/owner opening the app or frames and going looking. A release needs both, because each is blind to what the other sees.

What to look *for* — widths, states, themes, 320px floor asserted with geometry, what a screen may claim — is in `.agents/skills/ui-design/SKILL.md` (`references/screens.md`). This file is how the headless Rune captures are produced/kept so the looking is worth something. **No web browser or browser automation is used.**

## Why both

- **A capture pass finds what no assertion can see, including a state nobody styled.** Before a release, open the rows whose screens changed, at full size, since a contact sheet shows only gross breakage. Look at every row only when something shared changed: tokens, kit primitives, the app shell or a UI dependency. The look hunts for what nobody defined, so the coordinator/judging agent takes it, never a cheaper model with a checklist. When a capture finds a defect, check whether a test is agreeing with it.
- **A capture pass is a checklist; a release also needs an exploratory one.** A fixed list cannot reach what it never names, and a capture is not a judgement — some defects require measurement. Before release, explore changed screens and affected shared surfaces. Sweep the whole app at release or after broad UI changes across applicable lifecycle states, themes, supported widths and data conditions (draft, agent origin badge, multiple currencies, archived account, long notes/tags). Feed discoveries back into captures/scenarios. Apply `release-gate` § The owner's preview for promotion scope.
- **A green `just mobile-visual` run proves frames were produced, not that screens look right.** Read row names/scenarios against what changed and look at the PNGs.

## The release set is a budget, not a matrix

- **Screens × widths × themes × states multiplies until nobody can read the gallery, and a gallery nobody reads is not evidence.** Keep the release set to a fixed number of rows/scenarios, each naming one width/theme/state combination and crossed with nothing, split into standing rows and rotating ones. **Guard the count in the visual spec**, so a new row must name the row it displaces. The full sweep stays an instrument run on request, not a release step.
- **A row earns its place with new pixels, not a new assertion.** A screen/scenario that renders many states at once needs one row; find duplicates by hashing the PNGs, not by reading scenario names.
- **Say out loud which cell you are not buying.** Write the uncovered cell and why it was cheapest to drop into `docs/test-coverage.md` gaps as the first candidate for the next rotation.
- **A green capture run proves completion, not coverage.** Read row names against what the release changed before calling the pass done. Three rotating rows that are the same photograph 287 bytes apart are not coverage; a changed screen with no row is a gap.

## Reading a capture

- **A capture proves a screen was seen, not that it was compared against the system.** A single frame cannot say what its spacing was supposed to be, so a defect that is the same in every release reads as that screen's style. When a screen is added to captures or read, **look at it beside its siblings** — the product's other forms, lists, sheets, dialogs — because the comparison is the instrument. Fix a mismatch with the kit primitive that already owns the pattern, never with a number invented for the screen (`ui-design`).
- **A layout or performance finding is a hypothesis until measured on the running build, and the measurement settles it in either direction.** Reading source can give correct arithmetic and a false conclusion. **Measure the copy, not the container**, and compare it with what sits beside it, because matching box edges can be produced by the defect itself. For layout: measured element-tree bounds + rendered PNG; for performance: measure both builds (baseline from `HEAD` in its own worktree with its own build/target) with the same script and record numbers before/after. The measurement can retire the fix you proposed.

## Where captures live

- **Artifacts a person is meant to look at must not live inside a runner's scratch output directory.** The headless runner may clear its `outputDir` at the start of each run. Put captures beside it under a stable run/artifact path (e.g. `reports/visual/<timestamp-or-commit>/...`, gitignored), with scenario name/run metadata; traces/logs are runner scratch, PNG/trees are a person's evidence. A rerun of one scenario must not delete an older sweep.
- **Read the gallery the run generated, not an accumulating folder.** A directory that accumulates across runs can keep an older image under a current row's name: list by time (newer than the run's start) or use per-run artifact dirs; when the gallery is the deliverable, re-run the whole visual suite, never a filter.
- **Never chase a shell left standing inside a directory the runner clears.** Reach in by path rather than `cd`; check working directories before starting a tool that empties a directory.

## Sweeps and the suite outside the gate

- **A sweep photographs only states its scenario script can reach, and its action order can put one out of reach.** When a change adds a state, check the sweep can still be in it, not merely that it runs (e.g., a fixture walked past the draft state the new feature exists for).
- **A suite outside `just gate` rots silently, and "don't touch the tests" is how you break the camera.** A screen's captures/scenarios are part of its surface: update its visual specs/scenarios in the same stage, and run `just mobile-visual` at the end of every phase that changes a screen. Run `just mobile-headless -- <scenario>` for individual scripted flows.
- **Retiring a suite orphans coverage that lived only in it.** Before a suite stops running, list features whose only test at some layer was in it; move what matters into the gate and write the rest into the coverage map's gaps.
- **Read the visual run's result from its log.** Have the runner print its exit code as its last line (e.g. `VISUAL_EXIT=<code>`) with its frame count, into the coverage map beneath the gate runs. Capture rows should not hold real secrets/balances; mask/revoke any secret in the fixture or use dead fixture data, and state it.
- **Exploratory pass is intentionally no list at all.** After the checklist, open changed screens and shared surfaces in headless Rune or on the owner's device, look with fresh eyes, and record what you find so captures/tests cover it next time.
