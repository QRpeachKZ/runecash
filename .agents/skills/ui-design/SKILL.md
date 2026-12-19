---
name: ui-design
description: "Mandatory for any RuneCash mobile screen, mock, prototype or artifact that shows screens: design system, tokens, colour, type, components, jobs map; judging the look with headless Rune frames and element tree."
---

# UI design — RuneCash Mobile (Rust + Rune)

**Load this skill for the whole of RuneCash's look.** It holds the rules, how the kit and collections fit, and how to judge the result. Reading only part of the method leaves already documented mistakes open to repetition. RuneCash has one product UI: the mobile app in `mobile/crates/runecash-app` built with `anomalyco/rune`. The server exposes no UI.

## What binds, in order

1. **Keep taste and changes to written rules with the owner.** Apply `.agents/skills/agent-instructions/SKILL.md` to record choices and their precedence. Put each visual question to the owner as specimens built in the product's real tokens, side by side, never described in words. `references/review.md` says how to sort a fix from an owner's call.
2. **Apply the method to every kit and every screen.** Read `references/method.md`. A mock, prototype or artifact of a screen is high fidelity too: read the method; where the product has a kit, compose its primitives rather than imitate them (a new product's artifact keeps its values in tokens; the design stage builds the kit), and check rendered frames against the method before the owner sees them. A page that only reports work status or collects the owner's decisions needs to be readable, not designed; a product screen shown in it keeps its check.
3. **Keep the product's kit in one place and compose every screen from it.** Default location: `mobile/design/` (or wherever `mobile/` keeps design) containing: the token source (Rust constants/theme module or equivalent with every raw value: colour, type scale, spacing, radius, elevation, motion, z-index, control heights); the kit primitives (Rune components built from tokens only); and `README.md` — RuneCash's own design document: direction, palette, type, layout, button roles, each with its reason, plus every departure from the method. With no provided design system, start the kit at the design stage before the first app screen; maintain it and extend primitives for each later need so buttons, fields and dialogs remain one set. A screen never invents a style.
4. **Take collection suggestions only through the kit's tokens or primitives.** Record them in the kit README. Where a collection disagrees with the method, the method wins.

**Every screen builder loads this skill from `.agents/skills/ui-design/SKILL.md`.** Builders get the skill path in their brief; there is no plugin installer or harness-specific invocation.

## Before any screen: the jobs map

**Map the user's jobs before drawing any screen, a builder's included.** One row per job: the job in the user's words → its screen → the screen's one question → its primary action. Put the map in the proposal artifact and every stage brief adding screens. A screen with no job is cut; a job with no screen is a gap.

RuneCash's MVP screen map (`DESIGN.md` § 6) is the starting point: **Quick Add**, **Feed**, **Accounts**, **Local Reports**, **Settings & Data**. Jobs must respect the 5-second Quick Add target and offline-first behavior.

- **The product's data rules stay out of the copy.** The brief lists them (per-currency separation, two-level categories, draft vs confirmed, `origin`), and a screen shows each only as an outcome in plain words: "320 ₽ · Карта" / "Черновик" / badge `hermes`, never table names or method vocabulary.
- **A control names what pressing it does, and looks pressable only when it can act now.** A control that can't act now is hidden, or disabled with the sentence that says why where `references/method.md` keeps one. "Save expense" names the action; a decorative arrow or a static row styled as clickable breaks the rule. A destination is named plainly (not "Docs" hiding setup vs. reference).
- **Default to the familiar finance-app structure when replacing a tool the owner knows.** Generalize that structure and justify every departure in the kit README.
- **The example data fills every screen.** Fill every tab and state too. Show empty states on purpose beside it, so a click-through never meets an empty screen by accident; sample data is clearly labelled and fictional.

## Visual and scenario checks with headless Rune

**RuneCash verifies mobile UI through Rune's headless mode, not a web browser.** Headless Rune is the source of rendered truth and provides three capabilities the checks rely on:

1. **Frame rendering to PNG** — each scenario/state renders frames (screen + overlays) to PNG files.
2. **Element tree dump** — a structured tree of rendered elements with bounds/geometry, labels/text, styles/roles and focus/state, for geometry and content assertions.
3. **Scripted input** — deterministic scenario scripts drive taps, typing, navigation, back/gestures and state transitions.

Expected commands (wired in `justfile` in M0; adapt names to actual recipes):

- `just mobile-headless -- <scenario>` — run one scripted scenario and write PNG frames + element-tree dump (JSON) + log to an artifacts directory outside the runner's scratch output.
- `just mobile-visual` — release capture set (bounded rows) rendering PNG frames from headless Rune; runs **outside `just gate`** on purpose.

**The coordinator checks rendered screens briefly at the end of each stage.** Inspect phone widths (including the supported floor, 320 logical px where applicable, plus 360 and 390), supported themes if two exist, and affected states: empty, loading, error, long user text, draft, agent origin badge, multiple currencies. The builder never substitutes for this exploratory look.

**Finish phase visual checks before its independent review series and closing preview.** The coordinator explores changed journeys and affected shared surfaces. For routine edits, check the rendered frames and element tree for layout, content, clipping, overflow, contrast and states. Check claims about money, dates, currencies, categories and `origin` against `references/screens.md`.

**Run the screenshot critique and scored audit for new or materially changed journeys and kit changes.** Run the rendered pass as part of those checks. Repeat before releasing those changes and whenever the owner asks. Fix P0 and P1 findings. Open `references/review.md` when the full checks are due.

**Run the newcomer pass as its own phase-close step for new or materially changed journeys.** Follow `references/review.md` § The newcomer pass after the visual checks. Also run it before offering the owner a preview of any stage that adds or rewrites first-run or teaching copy. Fix findings above Low before the review series. Run it again whenever the owner asks.

**Offer the owner a look as soon as a phase's screens run and its tests pass.** Provide headless Rune PNG frames, element-tree dumps and the list of scripted flows with expected results. Apply `.agents/skills/release-gate/SKILL.md` § The owner's preview and keep building while the owner decides whether to look.

## Which collection leads, stage by stage

**Use the collection that fits the work, within the product's kit.** Open `references/collections.md` for direction, candidate choices, app screens, charts, pre-ship checks and mobile accessibility checklists. Its matrix routes each task to a collection and includes checklists usable without installing third-party collections. `references/collections.md` also lists what to keep out.

## The owner's standing preferences

**Record preferences in the kit README or user-level agent instructions.** For RuneCash, use the kit README with a pointer from `AGENTS.md`; for every product, user-level instructions. Use your own words and the date of each choice; edits to a vendored skill are shared across sessions, so product taste belongs in the kit README.

Until the owner writes their own preferences, apply the method's defaults and ask with side-by-side specimens when a real taste choice remains. Do not import another product's taste (for example a specific brand's palette) as a rule.

## How you can tell it worked

Screens answer mapped jobs, use token values from the kit, pass their rendered headless Rune checks (PNG frames + element tree + scripted scenarios) and have the owner's approval at supported phone widths and themes. New or materially changed journeys have no open newcomer findings above Low, and their visual checks and kit changes' checks have no open P0 or P1.

## When something is learned

- **Record lessons true for this product in the kit README.** A rule for the kit or building screens goes in the kit README and, when it generalizes, in `references/method.md`; a rule about what screens claim or how they're checked goes in `references/screens.md`; a change to the review procedure goes in `references/review.md`. Give each its receipt: date and what happened. Hold it with a test where one can be written (element-tree/source test) — a rule only in a report is gone by the next product.
- **Record owner preferences in their own words.** Use the kit README or user-level agent instructions.
- **For the session workflow, use `.agents/skills/retro/SKILL.md`.** Keep RuneCash facts in RuneCash docs; general lessons in the skill references.

## Where the method lives

- Skills are vendored in `.agents/skills/`; the path named in `AGENTS.md` is authoritative. There is no plugin installation or update command.
- Delete any stale duplicate design skill copy inside `mobile/` if one appears; keep product-specific lessons in the kit README.
- Nobody edits a skill in a session without recording the dated receipt (retro/agent-instructions) so it survives in Git.

## Files

| File | Holds | Read when |
|---|---|---|
| `references/method.md` | the rules every kit and screen satisfies, adapted to RuneCash mobile and headless Rune | writing or changing a kit; building any screen |
| `references/collections.md` | design skill collections: what to take, what to keep out, checklists distilled for mobile/RuneCash | choosing or running a collection, or working without one |
| `references/screens.md` | what a screen may claim; what to verify visually and via element tree | changing what a screen says; before a release |
| `references/review.md` | phase visual checks, the newcomer pass and the owner's look review using headless Rune artifacts | changed journeys, a release's visual checks or owner judging the look |
| `scripts/color.py` | OKLCH lightness, chroma and hue, and WCAG contrast (standard library only) | any question about a colour: measure it, don't describe it |
