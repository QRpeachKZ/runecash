use rune::{El, ScrollSpec, col, row, text};
use runecash_domain::{CurrencyReport, format_minor, format_minor_signed};

use crate::i18n::{Copy, month_name};
use crate::kit::{
    badge, card, icon_circle_btn, progress_bar, screen_title, section_heading, segmented_item,
};
use crate::state::{AppState, PeriodKind, step_month};
use crate::theme::{ThemePalette, radius, space, type_scale};

pub fn view(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let header = row()
        .w_full()
        .px(space::LG)
        .pt(space::MD)
        .pb(space::SM)
        .justify_between()
        .center_y()
        .child(screen_title(t.reports_title, "reports-heading", p));

    let period_bar = row().w_full().px(space::LG).pb(space::SM).child(
        row()
            .w_full()
            .padding(3.0)
            .radius(radius::MD)
            .fill(p.bg_surface)
            .border(1.0, p.border_subtle)
            .gap(3.0)
            .child(segmented_item(
                "rep-period-week",
                t.period_week,
                s.report_period == PeriodKind::Week,
                p.text_primary,
                p,
                |s: &mut AppState| {
                    s.report_period = PeriodKind::Week;
                    s.reload_report();
                },
            ))
            .child(segmented_item(
                "rep-period-month",
                t.period_month,
                s.report_period == PeriodKind::Month,
                p.text_primary,
                p,
                |s: &mut AppState| {
                    s.report_period = PeriodKind::Month;
                    s.reload_report();
                },
            ))
            .child(segmented_item(
                "rep-period-all",
                t.period_all,
                s.report_period == PeriodKind::All,
                p.text_primary,
                p,
                |s: &mut AppState| {
                    s.report_period = PeriodKind::All;
                    s.reload_report();
                },
            )),
    );

    let mut body = col().w_full().px(space::LG).gap(space::MD).pb(space::LG);

    if s.report_period == PeriodKind::Month {
        body = body.child(
            row()
                .w_full()
                .justify_between()
                .center_y()
                .child(icon_circle_btn(
                    "rep-prev-month",
                    "‹",
                    "Previous month",
                    p,
                    |s: &mut AppState| {
                        step_month(&mut s.report_year, &mut s.report_month, -1);
                        s.reload_report();
                    },
                ))
                .child(
                    text(format!(
                        "{} {}",
                        month_name(s.language, s.report_month),
                        s.report_year
                    ))
                    .font(type_scale::BODY_STRONG)
                    .color(p.text_primary),
                )
                .child(icon_circle_btn(
                    "rep-next-month",
                    "›",
                    "Next month",
                    p,
                    |s: &mut AppState| {
                        step_month(&mut s.report_year, &mut s.report_month, 1);
                        s.reload_report();
                    },
                )),
        );
    }

    if s.period_report.by_currency.is_empty() {
        body = body.child(
            card(p).items_center().py(space::XXL).child(
                text(t.no_report_data)
                    .key("reports-empty")
                    .font(type_scale::BODY)
                    .color(p.text_secondary),
            ),
        );
    } else {
        // Strictly separated per-currency cards — NEVER a combined cross-currency total!
        for report in s.period_report.by_currency.values() {
            body = body.child(build_currency_report_card(s, report, p, t));
        }
    }

    col()
        .key("screen-reports")
        .w_full()
        .h_full()
        .child(header)
        .child(period_bar)
        .child(
            body.scroll(ScrollSpec::default())
                .grow(1.0)
                .shrink()
                .min_h(0.0),
        )
}

fn build_currency_report_card(
    s: &AppState,
    report: &CurrencyReport,
    p: &ThemePalette,
    t: &Copy,
) -> El {
    let cur = &report.currency;

    let kpi_row = row()
        .w_full()
        .gap(space::SM)
        .child(
            col()
                .grow(1.0)
                .padding(space::SM)
                .radius(radius::MD)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(2.0)
                .child(
                    text(t.income_label)
                        .font(type_scale::CAPTION)
                        .color(p.text_secondary),
                )
                .child(
                    text(format!("+{}", format_minor(report.income_minor, cur)))
                        .key(format!("report-{cur}-income"))
                        .font(type_scale::BODY_TABULAR)
                        .color(p.accent_income),
                ),
        )
        .child(
            col()
                .grow(1.0)
                .padding(space::SM)
                .radius(radius::MD)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(2.0)
                .child(
                    text(t.expense_label)
                        .font(type_scale::CAPTION)
                        .color(p.text_secondary),
                )
                .child(
                    text(format!("−{}", format_minor(report.expense_minor, cur)))
                        .key(format!("report-{cur}-expense"))
                        .font(type_scale::BODY_TABULAR)
                        .color(p.accent_expense),
                ),
        )
        .child(
            col()
                .grow(1.0)
                .padding(space::SM)
                .radius(radius::MD)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(2.0)
                .child(
                    text(t.net_label)
                        .font(type_scale::CAPTION)
                        .color(p.text_secondary),
                )
                .child(
                    text(format_minor_signed(report.net_minor, cur))
                        .key(format!("report-{cur}-net"))
                        .font(type_scale::BODY_TABULAR)
                        .color(if report.net_minor >= 0 {
                            p.accent_income
                        } else {
                            p.accent_expense
                        }),
                ),
        );

    let mut cur_card = card(p)
        .key(format!("report-currency-{cur}"))
        .child(
            row()
                .w_full()
                .justify_between()
                .center_y()
                .child(
                    text(format!("{cur} Summary"))
                        .role("heading")
                        .font(type_scale::CARD_TITLE)
                        .color(p.text_primary),
                )
                .child(badge(cur.clone(), p.text_primary, p.bg_elevated)),
        )
        .child(kpi_row);

    if !report.expense_categories.is_empty() {
        cur_card = cur_card.child(section_heading(t.by_category, p).pt(space::XS));
        let denom = report.expense_minor.max(1);
        for (idx, row_item) in report.expense_categories.iter().enumerate() {
            let expand_key = format!(
                "{cur}:{}",
                row_item
                    .parent_id
                    .as_deref()
                    .unwrap_or(&row_item.parent_name)
            );
            let expanded = s.expanded_report_parents.contains(&expand_key);
            let has_subs = !row_item.subcategories.is_empty();
            let pct_basis_points = (row_item.amount_minor as i128 * 1000) / (denom as i128);
            let ratio = (pct_basis_points as f32) / 1000.0;
            let pct_whole = (pct_basis_points + 5) / 10;

            let toggle_k = expand_key.clone();
            let mut cat_block = col()
                .key(format!("report-cat-{cur}-{idx}"))
                .role("button")
                .w_full()
                .padding(space::SM)
                .radius(radius::MD)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(space::XS)
                .on_press(move |s: &mut AppState| s.toggle_report_parent(toggle_k.clone()))
                .child(
                    row()
                        .w_full()
                        .justify_between()
                        .center_y()
                        .child(
                            text(if has_subs {
                                format!(
                                    "{} {}",
                                    if expanded { "▾" } else { "▸" },
                                    row_item.parent_name
                                )
                            } else {
                                row_item.parent_name.clone()
                            })
                            .font(type_scale::BODY_STRONG)
                            .color(p.text_primary),
                        )
                        .child(
                            text(format!(
                                "{} ({pct_whole}%)",
                                format_minor(row_item.amount_minor, cur)
                            ))
                            .font(type_scale::BODY_TABULAR)
                            .color(p.text_primary),
                        ),
                )
                .child(progress_bar(ratio, p.accent_expense, p));

            if expanded && has_subs {
                let mut sub_list = col().w_full().pl(space::MD).pt(space::XS).gap(4.0);
                for sub in &row_item.subcategories {
                    sub_list = sub_list.child(
                        row()
                            .w_full()
                            .justify_between()
                            .center_y()
                            .child(
                                text(sub.category_name.clone())
                                    .font(type_scale::CAPTION)
                                    .color(p.text_secondary),
                            )
                            .child(
                                text(format_minor(sub.amount_minor, cur))
                                    .font(type_scale::CAPTION)
                                    .color(p.text_primary),
                            ),
                    );
                }
                cat_block = cat_block.child(sub_list);
            }

            cur_card = cur_card.child(cat_block);
        }
    }

    cur_card
}
