# RuneCash Mobile Design Kit

Single source of truth for RuneCash Mobile's visual design system (`mobile/crates/runecash-app/src/theme.rs` and `src/kit.rs`), ported directly from `PROTOTYPE.html` and `DESIGN.md` § 6.

## Direction & Rationale
- **Offline-first speed (≤ 5s Quick Add):** Amount entry and keypad occupy the dominant lower zone; account switcher and 2-level category chips sit one tap away with zero network dependency.
- **Colour means role, never decoration:** Light and Dark palettes mirror `PROTOTYPE.html` CSS tokens (`#ffffff` / `#111317` canvas, `#f5f6f8` / `#191c22` surface, `#e04f44` / `#f2645a` expense, `#169c65` / `#27c07d` income, `#d97706` / `#f59e0b` draft, `#6366f1` / `#818cf8` agent badge).
- **State is never colour alone:** Expense/income/transfer carry explicit words and signs (`−` / `+` / `⇄`); `draft` displays a labelled chip; `agent:<name>` displays a compact `<name>` badge while `mobile` remains unbadged.
- **Strict per-currency separation:** Reports and account summaries render separate per-currency cards (`RUB`, `USD`, etc.) and never display a combined cross-currency sum.

## Token Sources
- **Palette (`ThemePalette` in `theme.rs`):** Light & Dark surface tiers (`bg_canvas`, `bg_surface`, `bg_elevated`, `bg_key`, `bg_key_op`, `bg_key_active`), text tiers (`text_primary`, `text_secondary`, `text_muted`), borders (`border_subtle`, `border_strong`), semantic accents (`accent_expense`, `accent_income`, `accent_draft`, `accent_agent` + soft tints), and modal `backdrop`.
- **Typography (`type_scale` in `theme.rs`):** Display amount (`34pt / 700` tabular), Balance (`26pt / 700` tabular), Screen Title (`18pt / 600`), Section (`12pt / 600`), Body (`14pt / 400`), Label (`13pt / 500`), Caption (`11.5pt / 500`), Keypad (`21pt / 500` tabular). All financial numerals enable OpenType `'tnum' 1`.
- **Spacing, Radii & Control Heights (`space`, `radius`, `control` in `theme.rs`):** 4px spacing grid (`4, 8, 12, 16, 20, 24`), radii (`SM=8`, `MD=12`, `LG=16`, `PILL=999`), minimum touch height `44pt` (`control::HEIGHT = 44.0`).

## Kit Primitives (`kit.rs`)
- `card`, `icon_circle_btn`, `pill_button`, `primary_button`, `secondary_button`, `danger_button`, `segmented_btn`, `status_badge`, `origin_badge`, `draft_badge`, `section_heading`, `form_input`, `nav_bar`, `modal_sheet`.
- Screens compose exclusively from `kit.rs` and `theme.rs` tokens without raw hex literals.

## Observed Rune Notes (`332c6020`, 2026-12-19)
- Safe areas & keyboard inset: root screen pads by `cx.safe_area()` with bottom `bottom.max(cx.keyboard_inset())`.
- Headless script timing: `--script` `"tap"` holds briefly before release; allow `>= 0.20s` between the last tap and `--at` when capturing frames or element trees.
