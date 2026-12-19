# Design references and checklists for RuneCash

External design collections can inform direction and checklists, but they are advice, not installed dependencies. **The kit binds and collections advise.** A suggestion reaches code only as a token or primitive in the kit, recorded in the kit README. Where a collection disagrees with `method.md`, the method wins. Do not install design plugins or copy a second design system into the repo; use the distilled checklists below and record any picked direction in the kit README.

RuneCash is a **native mobile finance app** built with Rune, not a web site. Landing pages, web CSS frameworks and browser UI are out of scope. Keep checklists focused on app screens, forms, data lists, charts, accessibility, tone and mobile ergonomics.

## 1. Direction (when there is no look yet or the look is the problem)

**Ground it in the subject.** Name the subject (personal finance on a phone, offline-first, Russian-speaking owner), the audience and the design's one job (record a transaction in ≤ 5 seconds without mistakes and read clear per-currency results). Distinctive choices come from the subject's world: money tokens, tabular numerals, calm ledger-like lists, tactile amount keypad, categorical colour with restrained semantics, clear distinction between confirmed and draft, quiet offline/sync indicators.

**Plan, review the plan, then build.** The plan: 4–6 named palette values, typefaces/roles (or platform fonts if constrained by Rune), a layout concept/wireframe for key screens (Quick Add, Feed, Accounts, Reports, Settings), and principles. Before building, revise any part that reads like a generic default and say what changed.

**Tells of generated design — avoid defaults unless chosen with a reason:**
- warm cream + serif display + terracotta accent; near-black with one acid accent; broadsheet hairlines with zero radius;
- identical rounded cards with one radius and one soft shadow, gradient washes;
- tracked all-caps eyebrows above every heading, meta strings joined with middle dots, tinted near-black instead of black, mono for small data labels, decorative arrows appended to links;
- excessive boxes in multiple surface styles instead of one stat strip or one panel of rows.

**Restraint:** spend boldness in one place (probably the Quick Add keypad/amount display); remove one accessory before calling it done.

## 2. App-screen checklist (quiet, truthful, fast)

- **Quiet is the starting point, not the goal.** Show the product's people, accounts, categories, numbers and the one thing to do next.
- **Give the product a face before building:** a mark/name in the shell, one element only this product has (e.g. the amount display/keypad interaction), the chart hue on the main data element, words of the finance trade rather than "Items/Records/Status".
- **The screen's one question.** Write it in one line. The biggest block answers it; the largest figure answers the title row's sentence; the screen's one finding goes under the title. The most frequent job (add transaction) is one tap from the first screen.
- **Data that tells the truth.** Totals are computed from the rows; a change is the difference of the two displayed values; every relative figure names its baseline; a fact shown twice is one variable; show evidence beside the answer where useful; no lorem/"Acme"/vanity totals; never mix currencies.
- **Shell.** Product name/mark at the top; stable navigation with current destination marked neutrally (not accent-only); group labels in sentence case; counts only on queues needing action; no dark/saturated shell on a light screen unless the kit explicitly chooses it.
- **Canvas.** One gutter both ways, one left edge from header to last row. Cards in a row share a bottom edge. Column count follows item count (no orphan cells/stretched empty cards). One screen heading, a noun rather than a greeting. Choose a density band and keep row pitch, padding and type moving together.
- **Counts and KPIs.** One container split by dividers beats separate tiles; no icon circles; the answer figure is at least 1.3× siblings; delta names its window in words; colour means good/bad/role, not up/down; zero/undefined change is neutral grey.
- **Charts.** One series per chart, three at most; faint gridlines, no y-axis line; round ticks with top tick above max; x-labels never rotated; no smoothing; annotate spikes; forecasts dashed; one subject keeps one hue; table/number alternative; separate by currency; empty/loading/error states.
- **Tables/lists.** Rows comfortable on phone (36–53px logical where density allows; touch targets 44px for interactive rows); headers grey and sentence case; no zebra stripes/header band; numbers right-aligned in tabular figures with fixed decimals per metric; signs on changes; missing value is a dash, real zero printed; full list states its total where useful; status pill is pale tint with dark text of same hue and never wraps.
- **Forms and settings.** Label above the field; no floating labels; one control height per context; disabled control legible and says why; destructive actions last in their own section naming the object; one save model per view; show what a setting produces beside its control where relevant; keep entered values on error; autosave long forms or restore drafts after interruption; errors name cause and fix; read-only looks different from disabled; unsaved-close asks first; toasts are polite and never steal focus.
- **Type and colour.** Check tabular numerals really align; every text tier (placeholders included) reaches 4.5:1; radii use the kit scale; roughly 3% of pixels coloured (accent on data plus at most one control); no hue drift in tints.
- **States.** Loading is the final layout with flat placeholders at real size and no layout shift; an error stays inside the block that failed and offers Retry; empty states invite action; offline/pending sync are explicit.
- **Motion.** Rare; answers user action; reduced motion respected; one orchestrated moment over entrances everywhere.

## 3. Accessibility and mobile interaction (distilled from common UX rule sets)

Take these into the kit/primitives and scenario checks; keep out contradictory truncation rules.

- **Contrast and touch.** Text 4.5:1, large text 3:1; meaningful icons/control boundaries 3:1; focus rings visible (2–4px, 3:1 against surroundings); sticky bars/overlays never hide focused control; targets ≥ 44px logical with ~8px spacing where practical (WCAG 2.2 floor is 24×24); every drag has a single-pointer/keyboard alternative; sign-in/paste/keyboard unaffected (not applicable until auth exists on mobile; VPS uses tokens).
- **Forms.** Every field has visible label; placeholder is not a label; error sits below its field, linked semantically; after failed submit, move focus to error summary while inline errors stay; validate on blur, not every keystroke; helper text before error; multi-step forms show progress and a way back/out and keep entered values (WCAG 2.2 redundant entry); an error names cause and fix; read-only differs from disabled; bulk deletes can be undone/confirmed; closing sheet with unsaved changes asks first; toasts `aria-live=polite` equivalent and never take focus.
- **Layout.** Never disable platform zoom/text scaling; respect safe areas/insets and keyboard insets; one z-index/layer scale, no arbitrary "9999"; body text readable on phones (typically ≥16px logical or platform default); tabular figures for money, prices and timers; long text wraps; no truncation as substitute for user-typed notes.
- **Navigation.** Current item visibly marked (neutral + form); back restores scroll/filters/input; after navigation focus moves to main content heading; destructive items apart; unavailable destination says why instead of silently disappearing (if shown); onboarding skippable if added.
- **Charts.** Table/number alternative; no pie above five categories; marks 3:1 against background; labels 4.5:1; empty/loading/error states; locale-aware numbers and labelled time granularity; sortable tables expose sort state.
- **Retheming an existing product.** Audit hard-coded values; map each to a semantic role (background, surface, foreground, primary, border, ring, etc.); migrate in small batches; after each batch check contrast, states and both themes; add missing tokens rather than a parallel theme system.

## 4. What to keep out

- **A second design system or generated `MASTER.md`/per-page overrides** copied into the repo. The kit in `mobile/design/` is the only system.
- **Stock images/logos from third-party design tools; external image APIs; auto-generated component libraries that bypass Rune primitives.**
- **Web-specific stacks and browser automation configs** — RuneCash's UI verification is headless Rune only.
- **Truncation/ellipsis with tooltip, `line-clamp`, hidden overflow for width checks** — user text wraps; money/machine tokens stay unbroken.
- **Generic palettes as decisions** (e.g. "AI violet" or glassmorphism defaults). Treat a palette only as a candidate measured with `scripts/color.py`, never a decision.
- **Another product's brand palette as a rule** (e.g. copying a reference product's palette from screenshots). Reference recipes may be read for technique, but RuneCash's kit chooses its own values and records the reason.

## 5. How to use without installing

- Pick **one direction** and record it in `mobile/design/README.md` with palette/type/layout rationale and token names.
- Run the **app-screen checklist** against rendered PNG frames + element tree for every changed screen.
- Run **accessibility/mobile checklist** items as geometry/tree assertions where mechanical, and as exploratory checks where judgment is needed.
- Record any suggestion adopted as a new token/primitive in the kit README; record rejected ones only if they might recur, with reason and date.
