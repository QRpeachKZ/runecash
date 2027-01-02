use rune::{El, ScrollSpec, col, row, text};
use runecash_domain::{format_minor, format_minor_signed};

use crate::i18n::Copy;
use crate::kit::{
    badge, card, labeled_input, pill_chip, primary_button, screen_title, small_button,
};
use crate::state::AppState;
use crate::theme::{ThemePalette, space, type_scale};

pub fn view(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let header = row()
        .w_full()
        .px(space::LG)
        .pt(space::MD)
        .pb(space::SM)
        .justify_between()
        .center_y()
        .child(screen_title(t.accounts_title, "accounts-heading", p))
        .child(small_button(
            "accounts-new-toggle",
            if s.new_acc_open {
                t.close
            } else {
                t.new_account
            },
            p.text_primary,
            p.bg_surface,
            p,
            |s: &mut AppState| {
                s.new_acc_open = !s.new_acc_open;
                s.new_acc_error = None;
            },
        ));

    let mut body = col().w_full().px(space::LG).gap(space::MD).pb(space::LG);

    if s.new_acc_open {
        let mut form = card(p)
            .key("new-account-form")
            .child(
                text(t.new_account)
                    .font(type_scale::CARD_TITLE)
                    .color(p.text_primary),
            )
            .child(labeled_input(
                "new-acc-name",
                "Name",
                t.account_name_ph,
                &s.new_acc_name,
                p,
                |s: &mut AppState| &mut s.new_acc_name,
            ))
            .child(labeled_input(
                "new-acc-currency",
                t.currency_label,
                "RUB / USD / EUR",
                &s.new_acc_currency,
                p,
                |s: &mut AppState| &mut s.new_acc_currency,
            ))
            .child(row().w_full().gap(space::XS).children(
                ["RUB", "USD", "EUR", "KZT"].into_iter().map(|cur| {
                    let selected = s.new_acc_currency.text.trim().eq_ignore_ascii_case(cur);
                    pill_chip(
                        format!("acc-cur-preset-{cur}"),
                        cur,
                        selected,
                        p.accent_agent,
                        p.accent_agent_soft,
                        p,
                        move |s: &mut AppState| s.new_acc_currency.replace_text(cur),
                    )
                }),
            ))
            .child(labeled_input(
                "new-acc-opening",
                t.opening_balance_label,
                "0",
                &s.new_acc_opening,
                p,
                |s: &mut AppState| &mut s.new_acc_opening,
            ));

        if let Some(ref err) = s.new_acc_error {
            form = form.child(
                text(err.clone())
                    .font(type_scale::CAPTION)
                    .color(p.accent_expense),
            );
        }

        form = form.child(primary_button(
            "new-acc-submit",
            t.add_account_btn,
            p.accent_income,
            p,
            |s: &mut AppState| s.create_account(),
        ));
        body = body.child(form);
    }

    for bal in &s.balances {
        let acc = &bal.account;
        let is_archived = acc.archived_at.is_some();
        let aid_hist = acc.id.clone();
        let aid_arch = acc.id.clone();

        let mut acc_card = card(p)
            .key(format!("account-card-{}", acc.id))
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
                                text(acc.name.clone())
                                    .font(type_scale::CARD_TITLE)
                                    .color(p.text_primary),
                            )
                            .child(badge(acc.currency.clone(), p.text_secondary, p.bg_elevated)),
                    )
                    .child(if is_archived {
                        badge(t.archived_tag, p.text_muted, p.bg_elevated)
                    } else {
                        row()
                    }),
            )
            .child(
                text(format_minor(bal.confirmed_balance_minor, &acc.currency))
                    .key(format!("account-bal-{}", acc.currency))
                    .font(type_scale::BALANCE)
                    .color(p.text_primary),
            );

        if bal.draft_count > 0 {
            acc_card = acc_card.child(
                row()
                    .key(format!("account-draft-{}", acc.id))
                    .gap(space::SM)
                    .center_y()
                    .child(badge(t.pending_drafts, p.accent_draft, p.accent_draft_soft))
                    .child(
                        text(format!(
                            "{} ({})",
                            format_minor_signed(bal.draft_delta_minor, &acc.currency),
                            bal.draft_count
                        ))
                        .font(type_scale::BODY_TABULAR)
                        .color(p.accent_draft),
                    ),
            );
        }

        acc_card = acc_card.child(
            row()
                .w_full()
                .gap(space::SM)
                .pt(space::XS)
                .child(small_button(
                    format!("acc-history-{}", acc.id),
                    t.view_history,
                    p.text_primary,
                    p.bg_elevated,
                    p,
                    move |s: &mut AppState| s.open_history_for_account(aid_hist.clone()),
                ))
                .child(small_button(
                    format!("acc-archive-{}", acc.id),
                    if is_archived { t.unarchive } else { t.archive },
                    p.text_secondary,
                    p.bg_canvas,
                    p,
                    move |s: &mut AppState| s.toggle_archive_account(&aid_arch, is_archived),
                )),
        );

        body = body.child(acc_card);
    }

    col()
        .key("screen-accounts")
        .w_full()
        .h_full()
        .child(header)
        .child(
            body.scroll(ScrollSpec::default())
                .grow(1.0)
                .shrink()
                .min_h(0.0),
        )
}
