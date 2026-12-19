# The method — RuneCash Mobile

Every kit and every screen satisfies these. They came from real products; the kit binds and collections advise (`SKILL.md`). "The kit" is RuneCash's token source, kit primitives and kit README (`SKILL.md § What binds`); "the design stage" is wherever RuneCash first chooses its look, before screens are built.

## What binds

- **Keeping colours does not inherit a design system.** A decision that the look stays still runs the kit stage before any screen is built. The kit's floor is: a type scale with line heights and weights, a spacing scale, at least two radii, an elevation/tonal scale (if the platform uses elevation), motion durations and easing, a z-index/layer scale, control heights and an icon set with sizes and stroke. Each value is a token, and a test asserts every required token name exists.
- **Compose, never invent.** If a screen needs something the kit does not have, add a modifier to an existing primitive and use it. A one-off style in a screen is a bug — the second screen needing it will not find it.
- **The token source is the only place a raw value may appear** — every colour, type size, space step, radius, duration, elevation. Kit primitives read tokens only. A source test refuses raw colour/size literals in screen files where practical. Exceptions (for example a platform-required manifest value) are listed in the kit README with the token it mirrors and pinned by a test.
- **The specimen/artboard is the contract.** A kit specimen (renderable via headless Rune) shows every primitive and every screen with fixture data; every app screen composes the same primitives. A new primitive lands in the specimen in the same change.
- **Screens access data through `runecash-store`**, never direct network or SQLite calls, so the UI never blocks waiting for the network. A screen shows offline/sync state honestly; no control implies a server action that is unavailable offline unless it queues via outbox and says so.

## Theme

- **One palette or two, decided at the design stage.** If two (light/dark), each token set is complete and a contrast test checks every stated floor for every set. The setting follows the platform/owner preference; an explicit owner choice is stored and used before first paint where the platform allows, otherwise the default is the platform theme without flash.
- **Pin the theme in headless Rune scenarios.** Headless frame rendering declares the theme per scenario and says why; a test does not silently inherit a machine default.
- **Some content never follows theme only by colour**: money directions, draft/confirmed status, destructive actions and agent origin badges always carry a word/sign/shape.

## Colour and state

- **State is form as well as text; colour is never the only carrier.** A status is a word plus a shape/chip/changed edge. Expense vs income use an explicit sign or label, not colour alone. Draft is labelled "Черновик"; `confirmed` needs no loud badge. Agent records show a compact badge with the agent name (e.g. `hermes`); `mobile` origin is unbadged.
- **Colour means role, not decoration.** Define semantic roles (surface, background, text, primary, border, ring, positive, negative, warning, agent badge). A tint uses the accent's hue family; do not drift hue between tint and accent. Status colours only for status. Text uses text tokens, never a series colour.
- **Contrast is measured, not eyeballed.** Measure every text tier, placeholders included, to 4.5:1 (large text 3:1), meaningful icons and control boundaries 3:1, focus rings 3:1 against surroundings. Run `scripts/color.py` on the palette in question; composite alpha onto the real surface first.
- **A refusal belongs to the field that caused it and takes the place of that field's meta line**, so nothing moves. An error names what happened and how to fix it, and never apologizes.
- **A zero or undefined value is shown honestly.** Missing data is a dash or "—"; a real zero is printed. Never show a fabricated total.

## Typography and content

- **One family or two**, and if two, clearly distinct; a set scale with line heights. Lines under ~80 characters on wide layouts; on a phone, readable at default scale. Respect platform text scaling; layouts must not clip when font scale grows to a supported level.
- **Text a person typed wraps completely**, a word with no spaces included. Set inherited wrapping on screen roots and allow flex/grid text tracks to shrink (`min-width: 0` equivalents). No ellipsis, line clamp or hidden tail as a substitute for typed notes/tags. Where one line is the design (an amount field), the value fits its box without silently clipping the tail; test the longest permitted input, including emoji and diacritics.
- **Monospace is for code or machine identifiers**, not for ordinary amounts, account names, URLs or emails in inputs. Amounts use tabular figures so digits align and don't jitter.
- **Structure encodes something true.** Number a list only when it is ranked or a real sequence. Group transactions by day in the feed; do not number them. An empty screen is an invitation to act and says what action creates data.
- **Words in the person's terms.** Use the owner's finance vocabulary: "Трата", "Доход", "Перевод", "Счёт", "Категория", "Отчёт", "Черновик", "Синхронизировано". Active voice; a button names what happens ("Сохранить трату" → confirmation "Трата сохранена"). An action keeps its name through the flow. Sentence case.
- **Money and dates are formatted deterministically**: currency code/symbol per account currency; integer minor units converted for display without floating-point drift; dates/times in local display time but stored UTC; relative dates name their baseline where ambiguous. Never mix currencies in one total or one chart series; if a report shows two currencies, separate sections, each with its own heading/total.
- **Sample data is safe to publish:** fictional accounts/categories/names, no real balances or tokens. Sample transactions labelled or clearly fixture-only in artifacts. A screenshot of a secret screen masks the secret or uses a dead fixture.

## Layout and the phone

- **Phone-first.** Supported widths: 320 logical px floor where the design supports it (assert geometry at 320/360/390), plus typical modern phones. Touch targets ≥ 44px with adequate spacing. Primary action of a flow is reachable above the fold and not covered by the on-screen keyboard in scripted scenarios. The longest permitted input wraps inside its column or fits its one line by design; test the whole text wrapped or fitted, not just document width.
- **A design that hides content is a defect.** No fixed-height container clipping dynamic notes/tags; no `overflow: hidden` to make a width assertion pass. Scrollable content scrolls deliberately; sticky bars/overlays never hide the focused input or primary control.
- **One gutter value both ways and one left edge from header to last row.** Cards in a row share a bottom edge. Column count follows item count: no orphan cells or stretched empty cards. One screen heading, a noun rather than a greeting. Choose a density band and keep row pitch, padding and type size moving together.
- **Quick Add is the product's face and must meet ≤ 5 seconds target.** The amount keypad is the largest block, account and category are one tap away, recent/frequent categories surface without adding noise; the primary Save action is unambiguous; the active type (Трата/Доход/Перевод) is visible without colour alone. Measure the flow with a scripted headless scenario; don't trust a layout impression.
- **Shell/navigation is stable.** Current destination is visibly marked with a neutral mark, not only accent colour. Back restores scroll/filter/input where the platform expects it. Destructive actions sit apart, name the object, and confirm; bulk delete or mass change needs confirmation and shows affected items where applicable.
- **Empty, loading and error states are real screens.** Loading uses the final layout with stable placeholders (no layout jump). An error stays inside the block that failed, says when data was last good if relevant, and offers Retry. An offline state states that local data remains available and sync is pending, not that the app is broken.
- **Charts** (reports): form first — sometimes a number beats a chart. One axis; legend for two or more series; colour follows entity; labels in text colour; round ticks with top tick above max; no rotated x-labels; no smoothing; no pie above five categories; include a table/number alternative; empty/loading/error states; label the time granularity. Never combine currencies in one chart.

## Motion and accessibility

- **Motion is rare and answers the user's action** (opening, expanding, confirming). One orchestrated moment beats an entrance on every section. Respect reduced motion.
- **Accessibility:** every control has a role and accessible label in the element tree; focus order follows visual order; focus is visible; focus moves to the new content after navigation or dialog open; modal dialogs trap focus and restore it on close; toasts/status announcements are polite and never steal focus; charts/tables expose text alternatives; screen-reader labels use the person's language and terms. Placeholders are not labels — every field has a visible label.
- **Text selection/input:** forms validate on blur, show an error linked to its field, keep entered values, allow paste/keyboard, and never block zoom/text scaling. Closing a form with unsaved changes asks first. For a modal sheet, the close control is reachable and named.
- **Typography and colour checks:** tabular figures actually align; every text tier reaches contrast; radii use the kit's scale; roughly 3% of pixels coloured — the accent on data plus at most one primary control in a healthy state; loud colours on a healthy screen mean something, not decoration.

## Charts and data truth

- Totals are computed from the rows shown; a change is the difference of the two displayed values; every relative figure names its baseline ("к прошлому месяцу").
- A fact shown twice is one variable (one function per state summary). If balances or report totals appear in two places, they come from the same deterministic query in `runecash-store`/SQL.
- A scope the person picks never hides an alarm or total outside it without naming the scope. A filtered feed names the active filters; a report scoped to one currency/account says so in its heading.
- A sentence about this account/period is a claim the renderer must be handed something to check — a literal string checks nothing. Pin the true wording and absence of stale claims in tests where practical.

## Verification with headless Rune

- **Every visual claim is verified on rendered frames + element tree, not by reading source alone.** Use `just mobile-headless -- <scenario>` to render PNG frames, dump the element tree and drive scripted input; inspect PNGs for what geometry cannot see (overlap, clipping, contrast, missing paint, wrong state) and assert geometry/text/roles in the element tree.
- **A layout or performance claim is settled by measurement on the running build, in either direction.** Reading the source can give correct arithmetic and a false conclusion. Measure visible text against neighbours in the same column, not the named container. For performance, measure both builds with the same script; record numbers before/after.
- **A green capture run proves the frames were produced, not that they look right.** Read the row names against what changed and look at the PNGs.

## Rune-specific notes (keep current as the framework evolves)

`anomalyco/rune` is early-stage; the UI layer stays thin and works through `runecash-store`. Record observed Rune quirks (keyboard, gestures, layout APIs, headless flags) in the kit README with dates and the version observed; do not bake assumptions from older versions into skills. Where a Rune API is unstable, isolate it in one UI module and test the observable result via headless frames/tree so upgrading stays contained.
