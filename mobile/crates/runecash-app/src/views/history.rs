use std::collections::BTreeMap;

use rune::{El, ScrollSpec, col, row, text, text_input};
use runecash_domain::{
    Transaction, TransactionStatus, TransactionType, format_minor, origin_badge_label,
};

use crate::i18n::{Copy, month_name};
use crate::kit::{
    agent_origin_badge, card, draft_badge, icon_circle_btn, labeled_input, pill_chip,
    primary_button, screen_title, segmented_item, small_button,
};
use crate::state::{AppState, PeriodKind, format_day_time, parse_day_key, step_month};
use crate::theme::{ThemePalette, control, radius, space, type_scale};

pub fn view(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let header = row()
        .w_full()
        .px(space::LG)
        .pt(space::MD)
        .pb(space::SM)
        .justify_between()
        .center_y()
        .child(screen_title(t.history_title, "history-heading", p))
        .child(row().gap(space::SM).child(small_button(
            "history-toggle-filters",
            t.filters,
            if s.history_filters_open || has_active_filters(s) {
                p.accent_agent
            } else {
                p.text_primary
            },
            if s.history_filters_open || has_active_filters(s) {
                p.accent_agent_soft
            } else {
                p.bg_surface
            },
            p,
            |s: &mut AppState| s.history_filters_open = !s.history_filters_open,
        )));

    // Search input
    let search_row = row()
        .w_full()
        .px(space::LG)
        .pb(space::SM)
        .gap(space::SM)
        .child(
            text_input(&s.history_search, type_scale::BODY)
                .key("history-search-input")
                .label("Search transactions")
                .placeholder(t.search_placeholder, p.text_muted)
                .color(p.text_primary)
                .grow(1.0)
                .h(40.0)
                .px(space::MD)
                .py(8.0)
                .radius(radius::MD)
                .fill(p.bg_surface)
                .border(1.0, p.border_subtle)
                .on_edit(|s: &mut AppState| &mut s.history_search)
                .on_input_change(|s: &mut AppState, _| s.reload_history()),
        );

    // Period selector
    let period_row = row()
        .w_full()
        .px(space::LG)
        .pb(space::SM)
        .gap(space::SM)
        .center_y()
        .child(
            row()
                .grow(1.0)
                .padding(3.0)
                .radius(radius::MD)
                .fill(p.bg_surface)
                .border(1.0, p.border_subtle)
                .gap(3.0)
                .child(segmented_item(
                    "hist-period-week",
                    t.period_week,
                    s.history_period == PeriodKind::Week,
                    p.text_primary,
                    p,
                    |s: &mut AppState| {
                        s.history_period = PeriodKind::Week;
                        s.reload_history();
                    },
                ))
                .child(segmented_item(
                    "hist-period-month",
                    t.period_month,
                    s.history_period == PeriodKind::Month,
                    p.text_primary,
                    p,
                    |s: &mut AppState| {
                        s.history_period = PeriodKind::Month;
                        s.reload_history();
                    },
                ))
                .child(segmented_item(
                    "hist-period-all",
                    t.period_all,
                    s.history_period == PeriodKind::All,
                    p.text_primary,
                    p,
                    |s: &mut AppState| {
                        s.history_period = PeriodKind::All;
                        s.reload_history();
                    },
                )),
        );

    let mut body = col().w_full().px(space::LG).gap(space::SM).pb(space::LG);

    if s.history_period == PeriodKind::Month {
        body = body.child(
            row()
                .w_full()
                .justify_between()
                .center_y()
                .child(icon_circle_btn(
                    "hist-prev-month",
                    "‹",
                    "Previous month",
                    p,
                    |s: &mut AppState| {
                        step_month(&mut s.history_year, &mut s.history_month, -1);
                        s.reload_history();
                    },
                ))
                .child(
                    text(format!(
                        "{} {}",
                        month_name(s.language, s.history_month),
                        s.history_year
                    ))
                    .font(type_scale::BODY_STRONG)
                    .color(p.text_primary),
                )
                .child(icon_circle_btn(
                    "hist-next-month",
                    "›",
                    "Next month",
                    p,
                    |s: &mut AppState| {
                        step_month(&mut s.history_year, &mut s.history_month, 1);
                        s.reload_history();
                    },
                )),
        );
    }

    if s.history_filters_open {
        body = body.child(build_filter_panel(s, p, t));
    }

    // Per-currency summary strip for currently displayed confirmed non-transfer rows
    let summary_strip = build_currency_summary(s, p, t);
    if let Some(strip) = summary_strip {
        body = body.child(strip);
    }

    // Day-grouped transaction list
    if s.history_txs.is_empty() {
        body = body.child(
            card(p).items_center().py(space::XXL).child(
                text(t.no_transactions)
                    .key("history-empty")
                    .font(type_scale::BODY)
                    .color(p.text_secondary),
            ),
        );
    } else {
        let mut by_day: BTreeMap<String, Vec<&Transaction>> = BTreeMap::new();
        for tx in &s.history_txs {
            by_day
                .entry(parse_day_key(&tx.occurred_at))
                .or_default()
                .push(tx);
        }

        for (day, txs) in by_day.into_iter().rev() {
            let mut day_col = col().w_full().gap(space::XS);
            day_col = day_col.child(
                text(day)
                    .font(type_scale::SECTION)
                    .color(p.text_secondary)
                    .pt(space::XS),
            );

            for tx in txs {
                day_col = day_col.child(build_tx_row(s, tx, p, t));
            }
            body = body.child(day_col);
        }
    }

    col()
        .key("screen-history")
        .w_full()
        .h_full()
        .child(header)
        .child(search_row)
        .child(period_row)
        .child(
            body.scroll(ScrollSpec::default())
                .grow(1.0)
                .shrink()
                .min_h(0.0),
        )
}

fn has_active_filters(s: &AppState) -> bool {
    s.filter_account_id.is_some()
        || s.filter_category_id.is_some()
        || s.filter_status.is_some()
        || s.filter_origin.is_some()
}

fn build_filter_panel(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    // Status filter chips
    let status_row = row()
        .w_full()
        .gap(space::XS)
        .scroll_x()
        .child(pill_chip(
            "filter-status-all",
            t.all,
            s.filter_status.is_none(),
            p.text_primary,
            p.bg_elevated,
            p,
            |s: &mut AppState| {
                s.filter_status = None;
                s.reload_history();
            },
        ))
        .child(pill_chip(
            "filter-status-draft",
            t.draft_label,
            s.filter_status == Some(TransactionStatus::Draft),
            p.accent_draft,
            p.accent_draft_soft,
            p,
            |s: &mut AppState| {
                s.filter_status = Some(TransactionStatus::Draft);
                s.reload_history();
            },
        ))
        .child(pill_chip(
            "filter-status-confirmed",
            t.confirmed_label,
            s.filter_status == Some(TransactionStatus::Confirmed),
            p.accent_income,
            p.accent_income_soft,
            p,
            |s: &mut AppState| {
                s.filter_status = Some(TransactionStatus::Confirmed);
                s.reload_history();
            },
        ));

    // Origin filter chips: All / mobile / agent: / agent:hermes / migration
    let origin_row = row()
        .w_full()
        .gap(space::XS)
        .scroll_x()
        .child(pill_chip(
            "filter-origin-all",
            t.all,
            s.filter_origin.is_none(),
            p.text_primary,
            p.bg_elevated,
            p,
            |s: &mut AppState| {
                s.filter_origin = None;
                s.reload_history();
            },
        ))
        .child(pill_chip(
            "filter-origin-agent-prefix",
            t.all_agents,
            s.filter_origin.as_deref() == Some("agent:"),
            p.accent_agent,
            p.accent_agent_soft,
            p,
            |s: &mut AppState| {
                s.filter_origin = Some("agent:".to_string());
                s.reload_history();
            },
        ))
        .child(pill_chip(
            "filter-origin-hermes",
            "hermes",
            s.filter_origin.as_deref() == Some("agent:hermes"),
            p.accent_agent,
            p.accent_agent_soft,
            p,
            |s: &mut AppState| {
                s.filter_origin = Some("agent:hermes".to_string());
                s.reload_history();
            },
        ))
        .child(pill_chip(
            "filter-origin-mobile",
            "mobile",
            s.filter_origin.as_deref() == Some("mobile"),
            p.text_primary,
            p.bg_elevated,
            p,
            |s: &mut AppState| {
                s.filter_origin = Some("mobile".to_string());
                s.reload_history();
            },
        ))
        .child(pill_chip(
            "filter-origin-migration",
            "migration",
            s.filter_origin.as_deref() == Some("migration"),
            p.text_primary,
            p.bg_elevated,
            p,
            |s: &mut AppState| {
                s.filter_origin = Some("migration".to_string());
                s.reload_history();
            },
        ));

    // Account filter chips
    let mut acc_row = row().w_full().gap(space::XS).scroll_x().child(pill_chip(
        "filter-acc-all",
        t.all,
        s.filter_account_id.is_none(),
        p.text_primary,
        p.bg_elevated,
        p,
        |s: &mut AppState| {
            s.filter_account_id = None;
            s.reload_history();
        },
    ));
    for (i, bal) in s.balances.iter().enumerate() {
        let aid = bal.account.id.clone();
        let selected = s.filter_account_id.as_deref() == Some(bal.account.id.as_str());
        acc_row = acc_row.child(pill_chip(
            format!("filter-acc-{i}"),
            format!("{} ({})", bal.account.name, bal.account.currency),
            selected,
            p.text_primary,
            p.bg_elevated,
            p,
            move |s: &mut AppState| {
                s.filter_account_id = Some(aid.clone());
                s.reload_history();
            },
        ));
    }

    card(p)
        .key("history-filters-panel")
        .child(
            row()
                .w_full()
                .justify_between()
                .center_y()
                .child(
                    text(t.filters)
                        .font(type_scale::BODY_STRONG)
                        .color(p.text_primary),
                )
                .child(small_button(
                    "history-filters-reset",
                    t.reset,
                    p.accent_expense,
                    p.accent_expense_soft,
                    p,
                    |s: &mut AppState| {
                        s.filter_account_id = None;
                        s.filter_category_id = None;
                        s.filter_status = None;
                        s.filter_origin = None;
                        s.history_search.clear();
                        s.reload_history();
                    },
                )),
        )
        .child(
            text(t.status_filter_label)
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        )
        .child(status_row)
        .child(
            text(t.origin_filter_label)
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        )
        .child(origin_row)
        .child(
            text(t.account_filter_label)
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        )
        .child(acc_row)
}

fn build_currency_summary(s: &AppState, p: &ThemePalette, t: &Copy) -> Option<El> {
    let mut totals: BTreeMap<String, (i64, i64)> = BTreeMap::new();
    for tx in &s.history_txs {
        if tx.status != TransactionStatus::Confirmed || tx.tx_type.is_transfer() {
            continue;
        }
        let cur = s
            .account_by_id(&tx.account_id)
            .map(|a| a.currency.clone())
            .unwrap_or_else(|| "RUB".to_string());
        let entry = totals.entry(cur).or_insert((0, 0));
        match tx.tx_type {
            TransactionType::Income => entry.0 += tx.amount_minor,
            TransactionType::Expense => entry.1 += tx.amount_minor,
            _ => {}
        }
    }
    if totals.is_empty() {
        return None;
    }

    let mut wrap = col().w_full().gap(space::XS);
    for (cur, (inc, exp)) in totals {
        wrap = wrap.child(
            row()
                .key(format!("history-summary-{cur}"))
                .w_full()
                .px(space::MD)
                .py(space::SM)
                .radius(radius::MD)
                .fill(p.bg_surface)
                .border(1.0, p.border_subtle)
                .justify_between()
                .center_y()
                .child(
                    text(cur.clone())
                        .font(type_scale::BODY_STRONG)
                        .color(p.text_primary),
                )
                .child(
                    row()
                        .gap(space::MD)
                        .child(
                            text(format!("{} +{}", t.income_label, format_minor(inc, &cur)))
                                .font(type_scale::CAPTION)
                                .color(p.accent_income),
                        )
                        .child(
                            text(format!("{} −{}", t.expense_label, format_minor(exp, &cur)))
                                .font(type_scale::CAPTION)
                                .color(p.accent_expense),
                        ),
                ),
        );
    }
    Some(wrap)
}

fn build_tx_row(s: &AppState, tx: &Transaction, p: &ThemePalette, t: &Copy) -> El {
    let acc = s.account_by_id(&tx.account_id);
    let currency = acc.map(|a| a.currency.as_str()).unwrap_or("RUB");
    let acc_name = acc.map(|a| a.name.as_str()).unwrap_or("Account");

    let title = if tx.tx_type.is_transfer() {
        t.transfer.to_string()
    } else {
        s.category_name(tx.category_id.as_deref(), t.uncategorized)
    };

    let (sign, amt_color) = match tx.tx_type {
        TransactionType::Expense => ("−", p.accent_expense),
        TransactionType::Income => ("+", p.accent_income),
        TransactionType::TransferOut => ("⇄ −", p.accent_transfer),
        TransactionType::TransferIn => ("⇄ +", p.accent_transfer),
    };

    let mut badges_row = row().gap(space::XS).center_y().flex_wrap();
    badges_row = badges_row.child(
        text(format!("{acc_name} · {}", format_day_time(&tx.occurred_at)))
            .font(type_scale::CAPTION)
            .color(p.text_secondary),
    );
    if tx.status == TransactionStatus::Draft {
        badges_row =
            badges_row.child(draft_badge(t.draft_label, p).key(format!("badge-draft-{}", tx.id)));
    }
    // Strictly show compact agent badge for `agent:<name>`, and HIDE for `mobile`!
    if let Some(agent_name) = origin_badge_label(&tx.origin) {
        badges_row = badges_row
            .child(agent_origin_badge(agent_name, p).key(format!("badge-origin-{agent_name}")));
    }

    let mut left_col = col().grow(1.0).min_w(0.0).gap(3.0).child(
        text(title)
            .font(type_scale::BODY_STRONG)
            .color(p.text_primary),
    );

    if let Some(ref note) = tx.note
        && !note.trim().is_empty()
    {
        left_col = left_col.child(
            text(note.clone())
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        );
    }
    left_col = left_col.child(badges_row);

    let tx_id = tx.id.clone();
    row()
        .key(format!("tx-row-{}", tx.id))
        .role("button")
        .w_full()
        .px(space::MD)
        .py(space::SM)
        .radius(radius::MD)
        .fill(p.bg_surface)
        .border(
            1.0,
            if tx.status == TransactionStatus::Draft {
                p.accent_draft
            } else {
                p.border_subtle
            },
        )
        .justify_between()
        .items_start()
        .gap(space::SM)
        .on_press(move |s: &mut AppState| s.open_edit_modal(&tx_id))
        .child(left_col)
        .child(
            text(format!("{sign}{}", format_minor(tx.amount_minor, currency)))
                .font(type_scale::BODY_TABULAR)
                .color(amt_color),
        )
}

pub fn edit_tx_modal(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let Some(ref modal) = s.edit_modal else {
        return col();
    };
    let mut sheet = col()
        .w_full()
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
                    text(t.edit_transaction)
                        .font(type_scale::SCREEN_TITLE)
                        .color(p.text_primary),
                )
                .child(small_button(
                    "edit-modal-close",
                    t.close,
                    p.text_primary,
                    p.bg_surface,
                    p,
                    |s: &mut AppState| s.edit_modal = None,
                )),
        )
        .child(labeled_input(
            "edit-tx-amount",
            "Amount",
            "0.00",
            &modal.amount_edit,
            p,
            |s: &mut AppState| &mut s.edit_modal.as_mut().expect("edit modal").amount_edit,
        ))
        .child(labeled_input(
            "edit-tx-note",
            "Note",
            t.note_placeholder,
            &modal.note_edit,
            p,
            |s: &mut AppState| &mut s.edit_modal.as_mut().expect("edit modal").note_edit,
        ))
        .child(
            row()
                .w_full()
                .gap(space::SM)
                .child(pill_chip(
                    "edit-tx-status-confirmed",
                    t.confirm_tx,
                    modal.status == TransactionStatus::Confirmed,
                    p.accent_income,
                    p.accent_income_soft,
                    p,
                    |s: &mut AppState| {
                        if let Some(m) = s.edit_modal.as_mut() {
                            m.status = TransactionStatus::Confirmed;
                        }
                    },
                ))
                .child(pill_chip(
                    "edit-tx-status-draft",
                    t.mark_draft,
                    modal.status == TransactionStatus::Draft,
                    p.accent_draft,
                    p.accent_draft_soft,
                    p,
                    |s: &mut AppState| {
                        if let Some(m) = s.edit_modal.as_mut() {
                            m.status = TransactionStatus::Draft;
                        }
                    },
                )),
        );

    if let Some(ref err) = modal.error {
        sheet = sheet.child(
            text(err.clone())
                .font(type_scale::CAPTION)
                .color(p.accent_expense),
        );
    }

    let del_label = if modal.confirm_delete {
        "Confirm delete"
    } else {
        t.delete
    };
    sheet = sheet.child(
        row()
            .w_full()
            .gap(space::SM)
            .child(
                row()
                    .key("edit-tx-delete")
                    .role("button")
                    .label(del_label)
                    .h(control::HEIGHT)
                    .px(space::MD)
                    .radius(radius::MD)
                    .fill(p.accent_expense_soft)
                    .border(1.0, p.accent_expense)
                    .center()
                    .on_press(|s: &mut AppState| s.delete_edit_modal())
                    .child(
                        text(del_label)
                            .font(type_scale::LABEL)
                            .color(p.accent_expense),
                    ),
            )
            .child(
                primary_button(
                    "edit-tx-save",
                    t.save,
                    p.accent_income,
                    p,
                    |s: &mut AppState| s.save_edit_modal(),
                )
                .grow(1.0),
            ),
    );

    col()
        .key("edit-tx-modal")
        .absolute(0.0, 0.0)
        .w_full()
        .h_full()
        .padding(space::LG)
        .fill(p.backdrop)
        .center()
        .modal(true, |s: &mut AppState| s.edit_modal = None)
        .child(sheet)
}
