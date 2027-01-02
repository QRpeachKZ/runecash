mod accounts;
mod history;
mod quick_add;
mod reports;
mod settings;

use rune::{Cx, El, col, el, row, text};

use crate::i18n::{Copy, copy};
use crate::state::{AppState, Screen};
use crate::theme::{ThemePalette, control, radius, space, type_scale};

pub fn view(s: &AppState, cx: &mut Cx<AppState>) -> El {
    let p = ThemePalette::resolve(s.theme_mode, cx.system_dark());
    let t = copy(s.language);
    let [top, right, bottom, left] = cx.safe_area();
    let bottom_pad = bottom.max(cx.keyboard_inset());

    let content = match s.screen {
        Screen::QuickAdd => quick_add::view(s, &p, t),
        Screen::History => history::view(s, &p, t),
        Screen::Accounts => accounts::view(s, &p, t),
        Screen::Reports => reports::view(s, &p, t),
        Screen::Settings => settings::view(s, &p, t),
    };

    let mut root = col()
        .key("app-root")
        .w_full()
        .h_full()
        .pt(top)
        .pr(right)
        .pb(bottom_pad)
        .pl(left)
        .fill(p.bg_canvas)
        .child(content.grow(1.0).shrink().min_h(0.0));

    if let Some((ref msg, is_err)) = s.toast {
        let bg = if is_err {
            p.accent_expense
        } else {
            p.text_primary
        };
        let fg = if is_err {
            p.text_on_accent
        } else {
            p.bg_canvas
        };
        root = root.child(
            row()
                .key("toast-banner")
                .w_full()
                .px(space::LG)
                .pb(space::XS)
                .child(
                    row()
                        .w_full()
                        .px(space::MD)
                        .py(space::SM)
                        .radius(radius::MD)
                        .fill(bg)
                        .justify_between()
                        .center_y()
                        .on_press(|s: &mut AppState| s.toast = None)
                        .child(
                            text(msg.clone())
                                .font(type_scale::CAPTION)
                                .color(fg)
                                .grow(1.0),
                        )
                        .child(text("×").font(type_scale::LABEL).color(fg)),
                ),
        );
    }

    root = root.child(bottom_nav(s, &p, t));

    // Active modals mounted on top of root shell
    if s.cat_picker_open {
        root = root.child(quick_add::category_picker_modal(s, &p, t));
    }
    if s.date_modal_open {
        root = root.child(quick_add::date_time_modal(s, &p, t));
    }
    if s.edit_modal.is_some() {
        root = root.child(history::edit_tx_modal(s, &p, t));
    }

    root
}

fn bottom_nav(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let items: [(&'static str, &'static str, Screen); 5] = [
        ("nav-add", t.nav_add, Screen::QuickAdd),
        ("nav-history", t.nav_history, Screen::History),
        ("nav-accounts", t.nav_accounts, Screen::Accounts),
        ("nav-reports", t.nav_reports, Screen::Reports),
        ("nav-settings", t.nav_settings, Screen::Settings),
    ];

    let mut bar = row()
        .key("bottom-nav")
        .role("tablist")
        .w_full()
        .h(control::NAV_HEIGHT)
        .px(space::SM)
        .py(space::XS)
        .gap(space::XS)
        .fill(p.bg_surface)
        .border_sides([1.0, 0.0, 0.0, 0.0], p.border_subtle)
        .center_y();

    for (key, label, target) in items {
        let active = s.screen == target;
        let tab = col()
            .key(key)
            .role("tab")
            .label(label)
            .a11y_selected(active)
            .grow(1.0)
            .h_full()
            .radius(radius::MD)
            .fill(if active {
                p.bg_elevated
            } else {
                rune::Color::TRANSPARENT
            })
            .border(if active { 1.0 } else { 0.0 }, p.border_subtle)
            .center()
            .gap(2.0)
            .on_press(move |s: &mut AppState| {
                s.screen = target;
                s.toast = None;
                match target {
                    Screen::History => s.reload_history(),
                    Screen::Reports => s.reload_report(),
                    Screen::Accounts | Screen::Settings => s.reload_all(),
                    Screen::QuickAdd => s.refresh_autofill(),
                }
            })
            .child(
                el().size(if active { 18.0 } else { 0.0 }, 2.5)
                    .radius(radius::PILL)
                    .fill(p.text_primary),
            )
            .child(
                text(label)
                    .font(if active {
                        type_scale::CAPTION
                    } else {
                        type_scale::BADGE
                    })
                    .color(if active {
                        p.text_primary
                    } else {
                        p.text_secondary
                    }),
            );
        bar = bar.child(tab);
    }

    bar
}
