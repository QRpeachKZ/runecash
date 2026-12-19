# Reviewing a built mobile app's look (headless Rune)

All visual verification here uses Rune's **headless mode**: rendered PNG frames, element-tree dumps (geometry/labels/styles) and scripted input driving the real app through `runecash-store`. There is no web browser or browser automation in RuneCash.

## Full phase visual checks

**Run the rendered check, screenshot critique and scored audit.** Check screens against `screens.md` § What to verify visually. Critique at the supported phone widths (320 floor where supported, 360, 390; plus a tablet width if RuneCash supports tablets) and both themes when two exist, with three rounds at most. Both critique and a scored Impeccable-style audit run from the `collections.md` checklists without installing collections.

Use the root task runner: `just mobile-headless -- <scenario>` for one scripted scenario (writes PNG frames, element tree JSON, log) and `just mobile-visual` for the release capture set. Keep person-facing artifacts (PNG frames, tree dumps, contact sheets) beside the runner's output directory, never inside a scratch `outputDir` that a rerun wipes.

## The newcomer pass

**Give new or materially changed journeys their own step at phase close.** A newcomer predicts what pressing controls will do, which visual checks can miss. Apply `.agents/skills/release-gate/SKILL.md` § Stage and phase close for its place after visual checks and before the review series. Also run the pass on screens with new or rewritten first-run or teaching copy before offering any stage preview, even if the owner defers reviews and tests. Those few minutes keep the owner from being the first newcomer.

1. **Pick the journeys.** Trace each changed journey in headless Rune from a fresh fixture database (no real owner data) at one width and one theme. Walk at most 30 screens per reader. Past that, walk the journeys a newcomer meets first and list the rest as not walked.
2. **Write the answer key from the code, in a separate session.** For each screen, say what it is for and why the user is there at that point. For each control, say what pressing it does, whether it can be undone and whether anything visible changes in that state. Include six to ten of RuneCash's own terms with their meanings (e.g. "трата", "перевод", "черновик", "подкатегория", "отчёт", "синхронизация", "origin/бейдж агента").
3. **Capture the frames and element tree.** Run scripted scenarios with fresh fixture data and type what a user would (real-length notes, tags, emoji), so a stray "No note" doesn't mislead the reader. Name the control pressed in each screen's action as the screen labels it, with its place where the label repeats, so the scorer can tell a wrong turn. Render PNG frames at a supported phone width; tile tall frames to at most 1200px high so text is legible. Save the element-tree text/labels beside them. Mask or revoke any secret a screen shows (one-time token, etc.) in the PNG, tree and action text before any reaches a reader or scorer. Use fixture/test data only.
4. **Run a blind reader.** Start a fresh clean session outside the repository and keep the brief, product instructions and code out. Check that generic user instructions say nothing about RuneCash. Use a mid-tier model at medium effort and give it a persona with a goal in that persona's own words. Send one screen per turn in journey order with what the user just did. Ask what the screen is for, what the reader would do next and why, and what pressing each control does, with confidence from 0 to 100. Ask which words it cannot decode or knows only from outside, and why the product asks it to do this now. Ask whether the screen stated that reason or the reader inferred it. Have the reader quote sentences where "you", "your" or "the team" could mean the example or the reader's own work. Ask for a ledger of terms and the screen that taught each. Have the reader flag words or numbers taken for granted without earlier explanation and actions the screen wrongly assumes the reader took. From screen two on, ask whether the screen matched what the reader expected after the action, using the previous turn's predictions where they apply. End each screen turn with "After your chosen press, what do you expect the next screen to show and ask of you?" In the closing turn, ask what the product does, what the reader would do first, second and third, and how it explains the key's terms. Ask where it was most lost and whether it would continue. There is no bundled driver script in this skill: drive the reader manually in an instruction-free, file-read-only session, or add a small repository helper under `tools/` when repeated.
5. **Run a second reader for a second persona**, when the product names one or the owner uses more than one language. Give that persona its own fresh session and goal. If some users read the UI's primary language as a second language, give one persona that trait ("idioms and phrasal verbs slow you down").
6. **Read the flow against DESIGN.md and the on-screen docs** where a journey teaches or claims what it defines (currency separation, 2-level categories, draft vs confirmed, sync state, `origin`). Give the screens and the doc to a separate session. Have it quote every departure in order or wording, missing required step and claim the doc does not make.
7. **Score in a separate session that joins the answers with the key.** Flag wrong predictions and those below about 70 confidence. Press the low-confidence controls in headless Rune scenarios on development to check them. Flag screens that did not match expectations, reasons the reader inferred where the key's reason matters, terms explained wrongly and words the reader could not decode. Flag ledger findings and any ambiguity about whose work it is. Flag each screen where the reader's chosen press differs from the journey's next action, a wrong turn the scripted path hides. Flag each screen whose element-tree/page text omits the purpose or reason the key gives.
8. **Triage by consequence**, as `.agents/skills/independent-review/SKILL.md` § Triage does. Fix findings above Low before the review series and list the Lows.
9. **The pass never replaces the owner's look.** No blind reader caught a flow that taught a method in the wrong order or omitted why a step mattered. Apply `.agents/skills/release-gate/SKILL.md` § The owner's preview.

## The owner's look review

When the owner judges what is built — "okay but not stunning", a product they admire, a question about borders, buttons or colour — or before a release's visual pass. **A design review produces decisions, not opinions.**

- Every claim is measured.
- Every recommendation the owner sees comes with a before/after built from the product's real tokens.
- Every change is sorted into one of two kinds:
  - **a fix:** an inconsistency, or a breach of the method or the product's kit. Fixes get built;
  - **the owner's call:** taste, or a change to a written rule. These wait for the owner.

That split lets an owner answer several questions in one message rather than a conversation per adjective.

## First: does every builder load the method?

Check that **every agent that builds RuneCash screens reads `.agents/skills/ui-design/SKILL.md` and the kit README**, not a link to an old copy. Product rules live in the kit README; general rules live in this skill. A stale copy inside `mobile/` is deleted once its unique product lessons are moved to the kit README.

## The procedure

1. **Answer the owner's questions first, in their words.** Quote each one. Give a verdict in one sentence, the evidence, and the change as `file:line` before → after. Everything else comes after those answers.
2. **Capture every main screen.** Light and dark (if two themes), at the supported phone widths, in healthy and problem states, plus close-ups of components in question, all via headless Rune scenarios. Data-dependent states come from real app components on temporary fixture data. **Never write to the owner's real database or produce screenshots of real balances/secrets** to stage a capture. Note the exact build/commit and fixture/scenario used.
3. **Measure, don't describe.**
   - Sample pixels from the owner's reference frames or rendered PNGs.
   - Run `python .agents/skills/ui-design/scripts/color.py` on every colour in question, for OKLCH hue, chroma, lightness and WCAG contrast.
   - For a reference the owner admires, read its theme and component source if open source for the exact recipe; do not import another product's brand as this product's rule.
   - The session presenting the review recomputes headline numbers itself, whoever wrote the report.
4. **Count the colours of a healthy day.** List the most saturated things on the main screen when nothing is wrong, and what each says. If the loudest colours say "press" and "beware", the product can't feel calm however good its parts are.
5. **Run every rule in `method.md`** against the frames, element tree and code, and every check in `screens.md`. Common misses from past reviews: tints drifted off accent hue; accent on current nav item; alarm icons at zero; borderless Cancels; left bar as inset shadow; flag emoji; mono amounts/URLs; too many boxes in multiple surface styles.
6. **Build a specimen for every recommendation.**
   - Before and after, side by side, in the product's real token values.
   - Each specimen is scoped so a set assembles into one artifact; for RuneCash, a headless Rune specimen screen or a rendered comparison image/frame is the evidence.
   - Publish where the owner can open it on a phone or as artifacts; specimens decide faster than prose.
7. **Sort fixes from owner's calls.** The test: does the change contradict something written, or is it taste? If either, it's the owner's call. Give each one a recommendation (do it / try it / don't) and what it goes against; ask for answers in one message, by number.
8. **Build the fixes, and hold each rule with a test** where one can be written: source scan, token test, element-tree/geometry assertion, or headless scenario. Write product-only rules in the kit README; general changes in this skill's references with a dated receipt. A rule that only exists in a review report is gone by the next product.
9. **Review the change independently**, like any other code. Presentation changes misstate state. When a change touches one sentence about state, the brief asks for an audit of every sentence on that screen about the same state.
10. **Record every owner decision, including a no, with its reason**: in `docs/decisions.md`, and when a preference rather than a product choice, in the kit README or owner-level instructions. A rejected recommendation without its reason comes back in the next review.

## The report

Write the review report in this order (keep it beside the artifacts or in `docs/` as the repo convention allows; full raw reports can stay gitignored):
1. **The short version:** the diagnosis in a paragraph.
2. **The owner's questions,** each with its verdict, evidence, change (before → after with `file:line`) and specimen.
3. **A comparison table:** where the reference does better, where we do, and what doesn't apply.
4. **Further recommendations,** ranked by impact on what the owner said, each with effort and its risk to the written rules.
5. **Owner decisions in one table:** the change, what it conflicts with, and the recommendation.
6. **What couldn't be checked, and why.**
7. **Sources,** marking which were verified first-hand.

Put specimens in a separate mockup artifact; put rendered frames under the visual artifacts directory, named `<screen>-<theme>-<width>.png`, with matching element-tree JSON and scenario names.

## Delegating it

- The visual reviewer is a strong model (see `AGENTS.md` Model Routing); this is judgment work. Give the reviewer the owner's questions in their words, the repository, the kit README, the rendered PNG frames + element-tree dumps + scenario scripts, and a no-writes rule for shared data/real DB.
- The session agent verifies key numbers with `scripts/color.py`, builds the owner-facing specimen artifact, delegates fixes as a separate build, and runs independent review on that build.
