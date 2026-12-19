# Screens: what they may say, and how to look at them

The two halves nobody's assertion covers: whether a screen's sentences are true, and whether it looks right. Capture-harness rules (release set, where captures live, sweeps) are in `.agents/skills/test-harness/references/captures.md`. Assume verification uses **headless Rune**: PNG frames, element-tree dump and scripted input — never a web browser.

## What a screen may claim

Read before changing what a screen says, not only before testing it.

- **A sentence is only as true as the chrome around it, and an empty state that borrows a populated one inherits its claims.** Borrow the typography, never the rank, count or badge: an empty state has no item to count. A change that makes one surface honest is not finished until every surface saying the same thing has it — look across all screens, not only the diff.
- **A screen may claim only what its own data source can see.** A filtered feed cannot distinguish "no transactions" from "transactions hidden by filter". Say "Нет операций за выбранный период/фильтр" when filtered; reserve "Пока нет операций" for genuinely empty data. A scope the person picks (account, category, currency, period) never hides an alarm or total outside it without naming the scope in its heading, and the scoped screen says what lies outside it with a way back.
- **A sentence about this account, month or currency is a claim the renderer must be handed something to check — a literal checks nothing.** Ask what the component would need as input to know the sentence is true; if the answer is "nothing, it is a string", move it to a level where it is unconditionally true rather than widening a read to carry one adjective. When a release changes a setting or state, grep the copy for sentences that were true only before, and pin both ways: true wording present, stale claim absent.
- **Money is a token, never prose.** Amounts use a dedicated money token/component with tabular figures; never wrap/split an amount or currency code across lines; never hide a clipped tail. Show the sign and currency explicitly where direction/currency could be ambiguous. Never sum different currencies in one total: each currency section has its own heading and total. A zero is "0" or "0,00" with currency; missing/unknown is "—".
- **Draft and origin claims match state.** `draft` transactions show "Черновик" visibly and are excluded from confirmed balance (shown separately as expected deviation if the screen mentions them). Agent-created records show a compact badge with the agent name (e.g. `hermes`); `mobile` origin has no badge. Never display a badge for `migration` unless the screen actually shows migration records; never infer origin from a local UI action.
- **Offline and sync claims match the actual state.** Offline mode says local data is available and changes are pending sync (when outbox non-empty), not "saved to server". A sync error names what failed and offers retry; never show "Синхронизировано" unless the last sync actually succeeded for that state. Clock skew warning appears when server time differs by more than 60 seconds (per DESIGN.md § 7), not decoratively.
- **A form fills in only what the person told it, or a stated default; everything else starts empty, with an example as its placeholder.** A guessed value that looks real is a claim about the person's own money. No example on first-run/empty screens uses real owner data; use fictitious accounts/amounts. Default account/category were chosen by the designer, not the person — make change easy and never hide the selected value.
- **A control that screens one field has not screened the row it rides on.** When a surface carries a check/validation/review, list every field it renders and ask which are checked; pin or fix the rest.
- **What a person reads is not the string the test read.** Assert rendered text in the element tree, and check wrapping/clipping in the rendered PNG/geometry. A number or account name is a token, never prose, with suitable wrapping rules.
- **A reset or global style outranks the kit and fails by element type.** Keep styling in kit primitives; test that the same kit class/primitive on equivalent controls yields equal style tokens; check new elements against the kit's coverage.
- **A stated invariant with no test is a comment.** When a file claims to be the single source of something, the test that proves it belongs beside the claim.
- **A test that pins a rule has not pinned its call site.** When a primitive's contract changes, enumerate callers; pin both primitive and render assertion. When a requirement is spatial, pin the container/geometry, not order.
- **A test that pins a phrase has not pinned the claim.** `toContain` proves a true sentence exists, not that a false neighbour is absent; a forbidden literal dies when the lie is reworded. Assert the claim, and when two docs/screens carry it, pin their agreement.
- **A rename does not make an absence fail; it makes it vacuous.** After any copy or control rename, grep the old literal across tests/scenarios; re-point hits at the exported constant/term. Before deleting a failing pin, read what it holds up.
- **A correction can overshoot, and overshooting is not the safe direction.** Check replacement wording against code with the same suspicion as the original.

## What to verify visually (headless Rune frames + element tree)

**The coordinator opens the builder's rendered frames before accepting its visual review.** Check that expected content is painted and controls fit their layout at supported phone widths and states. Headless Rune gives PNG frames, element tree with geometry, and scripted input; use all three.

- **Content and paint:** expected content visible in the PNG; no blank frame, missing glyphs/tofu, clipped text, overlapping text/chart marks, text touching images. Element-tree text matches the rendered frame where feasible.
- **Geometry and reflow:** supported widths 320 (floor, asserted), 360, 390 logical px. At each, no unintended horizontal overflow/clipping; stacked order holds; counts and primary controls remain visible; long permitted user text (including a 300-character unbroken string) wraps completely or fits its designed one line. Never hide overflow to make a width assertion pass.
- **Touch and keyboard:** targets ≥ 44px logical; primary action above the fold; on-screen keyboard in the scripted Quick Add scenario does not cover the primary control; focus order visible and logical; overlays/modals trap and restore focus.
- **Themes and states:** every applicable lifecycle state (empty, populated, loading, error, offline, pending sync), both themes if two exist, and data states (draft, agent origin badge, multiple currencies, account archived) rendered deliberately. Include at least one very long note/tag list, one zero amount/empty report, one multi-currency report.
- **Overlays:** capture an open menu/sheet/dialog in its actual frame (not only the screen behind it); verify overlay covers correctly, close action is reachable, background is not silently interactive.
- **Contrast measured, not eyeballed:** composite alpha onto the real surface first; never trust a passing number without checking the thing is still visible. Use `scripts/color.py` for palette questions.
- **Data truth:** totals equal sum of visible rows (or explicitly note scope); no cross-currency sum; relative dates name baseline; balances exclude drafts; origin badges match test data; sample fixtures are fictional.
- **Element tree and claims:** roles/labels exist for controls; amounts/status words exposed as text/labels; no placeholder-only field; no stale copy in the tree.
- **Exploratory pass:** beyond the checklist, open changed screens and affected shared surfaces in headless Rune and go looking — no list at all. A capture pass is a checklist; it cannot reach what it never names.

### A note on frames vs geometry

- A DOM/element-tree assertion cannot see layout: claims about layout need geometry, and a person/coordinator looks at the PNG captures.
- A check that covers a class names who can reach the state. Before a width/state/timing goes into every scene, write down who can reach it; a check of states nobody reaches fails on non-defects.
- A suite outside `just gate` rots silently: a screen's captures are part of its surface. Update visual specs in the same stage, and run `just mobile-visual` at phase end when screens changed.
- A green capture run proves completion, not coverage; read row names against what changed.
