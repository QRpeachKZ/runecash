use rune::{El, ScrollSpec, TextEdit, col, el, row, text, text_input};
use runecash_domain::{calc_has_operator, format_minor};

use crate::i18n::{Copy, Language};
use crate::kit::{
    badge, icon_circle_btn, pill_chip, primary_button, secondary_button, segmented_item,
    small_button,
};
use crate::state::{AppState, QuickEntryMode, Screen, format_short_date};
use crate::theme::{ThemePalette, control, radius, space, type_scale};

pub fn view(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let cur_acc = s.current_account();
    let currency = cur_acc
        .map(|b| b.account.currency.as_str())
        .unwrap_or("RUB");

    let (mode_accent, mode_soft, mode_sign, save_label) = match s.entry_mode {
        QuickEntryMode::Expense => (p.accent_expense, p.accent_expense_soft, "−", t.save_expense),
        QuickEntryMode::Income => (p.accent_income, p.accent_income_soft, "+", t.save_income),
        QuickEntryMode::Transfer => (
            p.accent_transfer,
            p.accent_transfer_soft,
            "⇄",
            t.save_transfer,
        ),
    };

    // Top bar: Local/Sync status pill + language toggle + settings shortcut
    let status_pill = build_status_pill(s, p, t);
    let top_bar = row()
        .w_full()
        .px(space::LG)
        .pt(space::MD)
        .pb(space::XS)
        .justify_between()
        .center_y()
        .child(
            text("RuneCash")
                .key("quick-add-heading")
                .role("heading")
                .font(type_scale::CARD_TITLE)
                .color(p.text_primary),
        )
        .child(status_pill)
        .child(small_button(
            "quick-lang-toggle",
            match s.language {
                Language::En => "EN",
                Language::Ru => "RU",
            },
            p.text_secondary,
            p.bg_surface,
            p,
            |s: &mut AppState| {
                let next = match s.language {
                    Language::En => Language::Ru,
                    Language::Ru => Language::En,
                };
                s.set_language(next);
            },
        ));

    // Zone 1: Account switcher card
    let account_card = build_account_card(s, p, t);

    // Zone 2: Type toggle + Transfer destination (if Transfer) + Amount + Autofill/Meta + Categories
    let type_toggle = row()
        .w_full()
        .padding(3.0)
        .radius(radius::MD)
        .fill(p.bg_surface)
        .border(1.0, p.border_subtle)
        .gap(3.0)
        .child(segmented_item(
            "type-expense",
            t.expense,
            s.entry_mode == QuickEntryMode::Expense,
            p.accent_expense,
            p,
            |s: &mut AppState| s.set_entry_mode(QuickEntryMode::Expense),
        ))
        .child(segmented_item(
            "type-income",
            t.income,
            s.entry_mode == QuickEntryMode::Income,
            p.accent_income,
            p,
            |s: &mut AppState| s.set_entry_mode(QuickEntryMode::Income),
        ))
        .child(segmented_item(
            "type-transfer",
            t.transfer,
            s.entry_mode == QuickEntryMode::Transfer,
            p.accent_transfer,
            p,
            |s: &mut AppState| s.set_entry_mode(QuickEntryMode::Transfer),
        ));

    // Amount & expression readout
    let evaluated = s.evaluated_calc_minor().unwrap_or(0);
    let has_op = calc_has_operator(&s.calc_expr);
    let amount_str = if s.calc_expr.is_empty() {
        format_minor(0, currency)
    } else {
        format!("{mode_sign} {}", format_minor(evaluated.max(0), currency))
    };

    let mut amount_block = col().w_full().items_center().py(space::XS).gap(2.0);
    if has_op {
        amount_block = amount_block.child(
            text(s.calc_expr.clone())
                .key("calc-formula-line")
                .font(type_scale::FORMULA)
                .color(p.text_secondary),
        );
    }
    amount_block = amount_block.child(
        text(amount_str)
            .key("calc-amount-display")
            .font(type_scale::AMOUNT_DISPLAY)
            .color(if evaluated > 0 {
                mode_accent
            } else {
                p.text_muted
            }),
    );

    // Meta row: Autofill suggestion chip + Note toggle + Draft toggle
    let mut meta_row = row().w_full().gap(space::SM).center_y().scroll_x();

    if let Some(ref sugg) = s.autofill {
        let cat_label = s.category_name(sugg.category_id.as_deref(), t.uncategorized);
        let label = format!("{} {}", t.autofill_prefix, cat_label);
        meta_row = meta_row.child(pill_chip(
            "autofill-apply",
            label,
            true,
            p.accent_agent,
            p.accent_agent_soft,
            p,
            |s: &mut AppState| s.apply_autofill(),
        ));
    }

    meta_row = meta_row
        .child(pill_chip(
            "toggle-note",
            if s.quick_note.text.trim().is_empty() {
                t.add_note.to_string()
            } else {
                format!("✎ {}", s.quick_note.text.trim())
            },
            s.note_open || !s.quick_note.text.trim().is_empty(),
            p.text_primary,
            p.bg_elevated,
            p,
            |s: &mut AppState| s.note_open = !s.note_open,
        ))
        .child(pill_chip(
            "toggle-draft",
            t.draft_label,
            s.quick_is_draft,
            p.accent_draft,
            p.accent_draft_soft,
            p,
            |s: &mut AppState| s.quick_is_draft = !s.quick_is_draft,
        ));

    let mut zone_entry = col()
        .w_full()
        .px(space::LG)
        .gap(space::SM)
        .child(type_toggle)
        .child(amount_block)
        .child(meta_row);

    if s.note_open {
        zone_entry = zone_entry.child(
            row()
                .w_full()
                .gap(space::SM)
                .child(
                    text_input(&s.quick_note, type_scale::BODY)
                        .key("quick-note-input")
                        .label("Note")
                        .placeholder(t.note_placeholder, p.text_muted)
                        .color(p.text_primary)
                        .grow(1.4)
                        .h(38.0)
                        .px(space::MD)
                        .py(8.0)
                        .radius(radius::MD)
                        .fill(p.bg_surface)
                        .border(1.0, p.border_strong)
                        .on_edit(|s: &mut AppState| &mut s.quick_note),
                )
                .child(
                    text_input(&s.quick_tags, type_scale::BODY)
                        .key("quick-tags-input")
                        .label("Tags")
                        .placeholder(t.tags_placeholder, p.text_muted)
                        .color(p.text_primary)
                        .grow(1.0)
                        .h(38.0)
                        .px(space::MD)
                        .py(8.0)
                        .radius(radius::MD)
                        .fill(p.bg_surface)
                        .border(1.0, p.border_strong)
                        .on_edit(|s: &mut AppState| &mut s.quick_tags),
                ),
        );
    }

    if s.entry_mode == QuickEntryMode::Transfer {
        zone_entry = zone_entry.child(build_transfer_target_bar(s, p, t));
    } else {
        zone_entry = zone_entry.child(build_category_strips(s, p, t, mode_accent, mode_soft));
    }

    // Zone 3: Calculator keypad + Action row (Date pill + Save/Calculate CTA)
    let keypad = build_keypad(s, p, t, has_op, save_label, mode_accent);

    col()
        .key("screen-quick-add")
        .w_full()
        .h_full()
        .justify_between()
        .child(
            col()
                .w_full()
                .gap(space::SM)
                .child(top_bar)
                .child(account_card)
                .child(zone_entry),
        )
        .child(keypad)
}

fn build_status_pill(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let (label, fg, bg) = if s.sync_state.clock_skew_warning {
        (
            t.skew_short.to_string(),
            p.accent_draft,
            p.accent_draft_soft,
        )
    } else if s.sync_in_flight {
        (
            t.syncing_status.to_string(),
            p.accent_agent,
            p.accent_agent_soft,
        )
    } else if s.sync_state.server_url.is_some() {
        if s.outbox_count > 0 {
            (
                format!("{} {}", t.pending_prefix, s.outbox_count),
                p.accent_draft,
                p.accent_draft_soft,
            )
        } else {
            (
                t.synced_status.to_string(),
                p.accent_income,
                p.accent_income_soft,
            )
        }
    } else {
        (
            t.local_status.to_string(),
            p.accent_income,
            p.accent_income_soft,
        )
    };

    row()
        .key("status-pill")
        .role("button")
        .label(label.clone())
        .px(space::MD)
        .py(4.0)
        .radius(radius::PILL)
        .fill(bg)
        .gap(6.0)
        .center_y()
        .on_press(|s: &mut AppState| s.screen = Screen::Settings)
        .child(el().size(7.0, 7.0).radius(radius::PILL).fill(fg))
        .child(text(label).font(type_scale::CAPTION).color(fg))
}

fn build_account_card(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let active = s.active_accounts();
    let count = active.len();
    let Some(bal) = active.get(s.active_account_idx).copied() else {
        return row().w_full().px(space::LG).child(secondary_button(
            "goto-create-account",
            t.new_account,
            p,
            |s: &mut AppState| {
                s.screen = Screen::Accounts;
                s.new_acc_open = true;
            },
        ));
    };

    let mut dots = row().gap(5.0).center_y();
    for idx in 0..count {
        let is_cur = idx == s.active_account_idx;
        dots = dots.child(
            el().size(if is_cur { 16.0 } else { 6.0 }, 6.0)
                .radius(radius::PILL)
                .fill(if is_cur {
                    p.text_primary
                } else {
                    p.border_strong
                }),
        );
    }

    let mut card_col = col()
        .key("quick-account-card")
        .w_full()
        .px(space::MD)
        .py(space::SM)
        .radius(radius::LG)
        .fill(p.bg_surface)
        .border(1.0, p.border_subtle)
        .gap(4.0)
        .child(
            row()
                .w_full()
                .justify_between()
                .center_y()
                .child(
                    row()
                        .gap(space::SM)
                        .center_y()
                        .child(
                            text(bal.account.name.clone())
                                .key("quick-account-name")
                                .font(type_scale::BODY_STRONG)
                                .color(p.text_primary),
                        )
                        .child(badge(
                            bal.account.currency.clone(),
                            p.text_secondary,
                            p.bg_elevated,
                        )),
                )
                .child(
                    row()
                        .gap(space::XS)
                        .child(icon_circle_btn(
                            "account-prev",
                            "‹",
                            "Previous account",
                            p,
                            |s: &mut AppState| s.step_account(-1),
                        ))
                        .child(icon_circle_btn(
                            "account-next",
                            "›",
                            "Next account",
                            p,
                            |s: &mut AppState| s.step_account(1),
                        )),
                ),
        )
        .child(
            row()
                .w_full()
                .justify_between()
                .items_end()
                .child(
                    text(format_minor(
                        bal.confirmed_balance_minor,
                        &bal.account.currency,
                    ))
                    .key("quick-account-balance")
                    .font(type_scale::BALANCE)
                    .color(p.text_primary),
                )
                .child(dots),
        );

    if bal.draft_count > 0 {
        card_col = card_col.child(
            text(format!(
                "{}: {} ({})",
                t.pending_drafts,
                runecash_domain::format_minor_signed(bal.draft_delta_minor, &bal.account.currency),
                bal.draft_count
            ))
            .key("quick-account-draft-delta")
            .font(type_scale::CAPTION)
            .color(p.accent_draft),
        );
    }

    row().w_full().px(space::LG).child(card_col)
}

fn build_transfer_target_bar(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let src_cur = s
        .current_account()
        .map(|b| b.account.currency.as_str())
        .unwrap_or("RUB");
    let Some(dest) = s.transfer_dest_account() else {
        return text("Add a second account to create transfers")
            .font(type_scale::CAPTION)
            .color(p.text_secondary);
    };
    let cross_currency = dest.account.currency != src_cur;

    let mut box_el = col()
        .key("transfer-target-box")
        .w_full()
        .padding(space::SM)
        .radius(radius::MD)
        .fill(p.bg_surface)
        .border(1.0, p.border_subtle)
        .gap(space::SM)
        .child(
            row()
                .w_full()
                .justify_between()
                .center_y()
                .child(
                    row()
                        .gap(space::SM)
                        .center_y()
                        .child(
                            text(format!("{}:", t.to_account))
                                .font(type_scale::CAPTION)
                                .color(p.text_secondary),
                        )
                        .child(
                            text(format!("{} ({})", dest.account.name, dest.account.currency))
                                .key("transfer-dest-name")
                                .font(type_scale::BODY_STRONG)
                                .color(p.accent_transfer),
                        ),
                )
                .child(small_button(
                    "transfer-dest-next",
                    "Switch ⇄",
                    p.text_primary,
                    p.bg_elevated,
                    p,
                    |s: &mut AppState| s.cycle_transfer_dest(),
                )),
        );

    if cross_currency {
        box_el = box_el.child(
            row()
                .w_full()
                .gap(space::SM)
                .center_y()
                .child(
                    text(format!(
                        "{} ({}):",
                        t.target_amount_label, dest.account.currency
                    ))
                    .font(type_scale::CAPTION)
                    .color(p.text_secondary),
                )
                .child(
                    text_input(&s.transfer_dest_amount, type_scale::BODY)
                        .key("transfer-dest-amount")
                        .label("Destination amount")
                        .placeholder("0.00", p.text_muted)
                        .color(p.text_primary)
                        .grow(1.0)
                        .h(36.0)
                        .px(space::SM)
                        .py(6.0)
                        .radius(radius::SM)
                        .fill(p.bg_canvas)
                        .border(1.0, p.border_strong)
                        .on_edit(|s: &mut AppState| &mut s.transfer_dest_amount),
                ),
        );
    }

    box_el
}

fn build_category_strips(
    s: &AppState,
    p: &ThemePalette,
    t: &Copy,
    accent: rune::Color,
    accent_soft: rune::Color,
) -> El {
    let roots = s.root_categories_for_mode();
    let mut parent_strip = row().gap(space::SM).center_y().scroll_x().grow(1.0);
    for (idx, cat) in roots.iter().enumerate() {
        let cid = cat.id.clone();
        let selected = s.selected_parent_cat.as_deref() == Some(cat.id.as_str());
        parent_strip = parent_strip.child(pill_chip(
            format!("cat-parent-{idx}"),
            cat.name.clone(),
            selected,
            accent,
            accent_soft,
            p,
            move |s: &mut AppState| {
                s.selected_parent_cat = Some(cid.clone());
                s.selected_child_cat = None;
            },
        ));
    }

    let parent_row = row()
        .w_full()
        .gap(space::SM)
        .center_y()
        .child(small_button(
            "open-cat-picker",
            t.all_categories,
            p.text_secondary,
            p.bg_surface,
            p,
            |s: &mut AppState| s.cat_picker_open = true,
        ))
        .child(parent_strip);

    let mut sec = col().w_full().gap(space::XS).child(parent_row);

    if let Some(ref pid) = s.selected_parent_cat {
        let children = s.children_of(pid);
        if !children.is_empty() {
            let mut child_strip = row().w_full().gap(space::XS).center_y().scroll_x();
            for (idx, child) in children.iter().enumerate() {
                let cid = child.id.clone();
                let selected = s.selected_child_cat.as_deref() == Some(child.id.as_str());
                child_strip = child_strip.child(pill_chip(
                    format!("cat-child-{idx}"),
                    child.name.clone(),
                    selected,
                    accent,
                    accent_soft,
                    p,
                    move |s: &mut AppState| {
                        if s.selected_child_cat.as_deref() == Some(cid.as_str()) {
                            s.selected_child_cat = None;
                        } else {
                            s.selected_child_cat = Some(cid.clone());
                        }
                    },
                ));
            }
            sec = sec.child(child_strip);
        }
    }

    sec
}

fn build_keypad(
    s: &AppState,
    p: &ThemePalette,
    t: &Copy,
    has_op: bool,
    save_label: &'static str,
    save_bg: rune::Color,
) -> El {
    let rows_spec: [[(&'static str, &'static str, bool); 4]; 4] = [
        [
            ("calc-7", "7", false),
            ("calc-8", "8", false),
            ("calc-9", "9", false),
            ("calc-div", "÷", true),
        ],
        [
            ("calc-4", "4", false),
            ("calc-5", "5", false),
            ("calc-6", "6", false),
            ("calc-mul", "×", true),
        ],
        [
            ("calc-1", "1", false),
            ("calc-2", "2", false),
            ("calc-3", "3", false),
            ("calc-sub", "−", true),
        ],
        [
            ("calc-dot", ".", false),
            ("calc-0", "0", false),
            ("calc-bksp", "⌫", false),
            ("calc-add", "+", true),
        ],
    ];

    let mut pad = col()
        .w_full()
        .px(space::LG)
        .pt(space::XS)
        .pb(space::SM)
        .gap(space::SM);

    for r in rows_spec {
        let mut r_el = row().w_full().gap(space::SM);
        for (key_id, glyph, is_op) in r {
            let fill = if is_op { p.bg_key_op } else { p.bg_key };
            let fg = p.text_primary;
            r_el = r_el.child(
                row()
                    .key(key_id)
                    .role("button")
                    .label(glyph)
                    .grow(1.0)
                    .h(control::KEY_HEIGHT)
                    .radius(radius::MD)
                    .fill(fill)
                    .border(1.0, p.border_subtle)
                    .center()
                    .on_press(move |s: &mut AppState| s.calc_press(glyph))
                    .child(text(glyph).font(type_scale::KEYPAD).color(fg)),
            );
        }
        pad = pad.child(r_el);
    }

    let date_label = format_short_date(&s.effective_occurred_at(), t.today);
    let submit_text = if has_op {
        t.calculate_action
    } else {
        save_label
    };
    let submit_bg = if has_op { p.text_primary } else { save_bg };
    let submit_fg = if has_op {
        p.bg_canvas
    } else {
        p.text_on_accent
    };

    let action_row = row()
        .w_full()
        .gap(space::SM)
        .child(secondary_button(
            "open-date-modal",
            date_label,
            p,
            |s: &mut AppState| s.date_modal_open = true,
        ))
        .child(
            row()
                .key("calc-submit")
                .role("button")
                .label(submit_text)
                .grow(1.0)
                .h(control::HEIGHT)
                .radius(radius::MD)
                .fill(submit_bg)
                .center()
                .on_press(|s: &mut AppState| s.submit_quick_add())
                .child(
                    text(submit_text)
                        .font(type_scale::BODY_STRONG)
                        .color(submit_fg),
                ),
        );

    pad.child(action_row)
}

pub fn category_picker_modal(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let q = s.cat_picker_search.text.trim().to_lowercase();
    let roots = s.root_categories_for_mode();

    let mut list = col().w_full().gap(space::SM);
    for root in roots {
        let children = s.children_of(&root.id);
        let root_matches = q.is_empty() || root.name.to_lowercase().contains(&q);
        let matching_children: Vec<_> = children
            .into_iter()
            .filter(|c| q.is_empty() || c.name.to_lowercase().contains(&q))
            .collect();
        if !root_matches && matching_children.is_empty() {
            continue;
        }
        let rid = root.id.clone();
        list = list.child(
            row()
                .key(format!("picker-root-{}", root.id))
                .role("button")
                .w_full()
                .h(control::HEIGHT)
                .px(space::MD)
                .radius(radius::MD)
                .fill(p.bg_surface)
                .justify_between()
                .center_y()
                .on_press(move |s: &mut AppState| {
                    s.selected_parent_cat = Some(rid.clone());
                    s.selected_child_cat = None;
                    s.cat_picker_open = false;
                })
                .child(
                    text(root.name.clone())
                        .font(type_scale::BODY_STRONG)
                        .color(p.text_primary),
                )
                .child(text("L1").font(type_scale::CAPTION).color(p.text_muted)),
        );

        for child in matching_children {
            let pid = root.id.clone();
            let cid = child.id.clone();
            list = list.child(
                row()
                    .key(format!("picker-child-{}", child.id))
                    .role("button")
                    .w_full()
                    .h(40.0)
                    .pl(space::XXL)
                    .pr(space::MD)
                    .radius(radius::SM)
                    .fill(p.bg_canvas)
                    .border(1.0, p.border_subtle)
                    .justify_between()
                    .center_y()
                    .on_press(move |s: &mut AppState| {
                        s.selected_parent_cat = Some(pid.clone());
                        s.selected_child_cat = Some(cid.clone());
                        s.cat_picker_open = false;
                    })
                    .child(
                        text(child.name.clone())
                            .font(type_scale::BODY)
                            .color(p.text_primary),
                    )
                    .child(text("L2").font(type_scale::CAPTION).color(p.text_muted)),
            );
        }
    }

    col()
        .key("cat-picker-modal")
        .absolute(0.0, 0.0)
        .w_full()
        .h_full()
        .padding(space::LG)
        .fill(p.backdrop)
        .justify_end()
        .modal(true, |s: &mut AppState| s.cat_picker_open = false)
        .child(
            col()
                .w_full()
                .h_frac(0.72)
                .padding(space::LG)
                .radius(radius::XL)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(space::MD)
                .child(
                    row()
                        .w_full()
                        .justify_between()
                        .center_y()
                        .child(
                            text(t.all_categories)
                                .font(type_scale::SCREEN_TITLE)
                                .color(p.text_primary),
                        )
                        .child(small_button(
                            "close-cat-picker",
                            t.close,
                            p.text_primary,
                            p.bg_surface,
                            p,
                            |s: &mut AppState| s.cat_picker_open = false,
                        )),
                )
                .child(
                    text_input(&s.cat_picker_search, type_scale::BODY)
                        .key("cat-picker-search")
                        .label("Search categories")
                        .placeholder(t.search_categories, p.text_muted)
                        .color(p.text_primary)
                        .w_full()
                        .h(control::HEIGHT)
                        .px(space::MD)
                        .py(10.0)
                        .radius(radius::MD)
                        .fill(p.bg_surface)
                        .border(1.0, p.border_strong)
                        .on_edit(|s: &mut AppState| &mut s.cat_picker_search),
                )
                .child(
                    list.scroll(ScrollSpec::default())
                        .grow(1.0)
                        .shrink()
                        .min_h(0.0),
                ),
        )
}

pub fn date_time_modal(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let effective = s.effective_occurred_at();
    let display = effective.get(..16).unwrap_or(&effective).replace('T', " ");
    col()
        .key("date-time-modal")
        .absolute(0.0, 0.0)
        .w_full()
        .h_full()
        .padding(space::LG)
        .fill(p.backdrop)
        .center()
        .modal(true, |s: &mut AppState| s.date_modal_open = false)
        .child(
            col()
                .w_full()
                .padding(space::LG)
                .radius(radius::XL)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(space::MD)
                .child(
                    text(t.date_time_title)
                        .font(type_scale::SCREEN_TITLE)
                        .color(p.text_primary),
                )
                .child(
                    text(format!("{display} UTC"))
                        .key("date-modal-value")
                        .font(type_scale::BALANCE)
                        .color(p.text_primary),
                )
                .child(
                    row()
                        .w_full()
                        .gap(space::SM)
                        .child(
                            secondary_button("date-m1d", "-1d", p, |s: &mut AppState| {
                                s.shift_quick_date(-86_400_000)
                            })
                            .grow(1.0),
                        )
                        .child(
                            secondary_button("date-p1d", "+1d", p, |s: &mut AppState| {
                                s.shift_quick_date(86_400_000)
                            })
                            .grow(1.0),
                        )
                        .child(
                            secondary_button("date-m1h", "-1h", p, |s: &mut AppState| {
                                s.shift_quick_date(-3_600_000)
                            })
                            .grow(1.0),
                        )
                        .child(
                            secondary_button("date-p1h", "+1h", p, |s: &mut AppState| {
                                s.shift_quick_date(3_600_000)
                            })
                            .grow(1.0),
                        ),
                )
                .child(
                    row()
                        .w_full()
                        .gap(space::SM)
                        .child(
                            secondary_button("date-now", t.now_btn, p, |s: &mut AppState| {
                                s.quick_occurred_at = runecash_domain::now_utc_rfc3339_ms();
                                s.quick_date_overridden = false;
                            })
                            .grow(1.0),
                        )
                        .child(
                            primary_button(
                                "date-apply",
                                t.apply_btn,
                                p.text_primary,
                                p,
                                |s: &mut AppState| s.date_modal_open = false,
                            )
                            .grow(1.0),
                        ),
                ),
        )
}

#[allow(dead_code)]
fn _keep_text_edit(_: &TextEdit) {}
