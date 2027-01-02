//! Reusable Rune UI kit primitives built strictly from `theme.rs` tokens.

use rune::{Color, El, SecretInput, TextEdit, Tx, col, el, row, secret_input, text, text_input};

use crate::theme::{ThemePalette, control, radius, space, type_scale};

pub fn card(p: &ThemePalette) -> El {
    col()
        .w_full()
        .padding(space::MD)
        .radius(radius::LG)
        .fill(p.bg_surface)
        .border(1.0, p.border_subtle)
        .gap(space::SM)
}

pub fn section_heading(label: impl Into<String>, p: &ThemePalette) -> El {
    text(label.into().to_uppercase())
        .font(type_scale::SECTION)
        .color(p.text_secondary)
}

pub fn screen_title(title: impl Into<String>, key: &'static str, p: &ThemePalette) -> El {
    text(title.into())
        .key(key)
        .role("heading")
        .font(type_scale::SCREEN_TITLE)
        .color(p.text_primary)
}

pub fn badge(label: impl Into<String>, fg: Color, bg: Color) -> El {
    row()
        .px(space::SM)
        .py(3.0)
        .radius(radius::PILL)
        .fill(bg)
        .center()
        .child(text(label.into()).font(type_scale::BADGE).color(fg))
}

pub fn draft_badge(label: &'static str, p: &ThemePalette) -> El {
    badge(label, p.accent_draft, p.accent_draft_soft).label(label)
}

pub fn agent_origin_badge(agent_name: &str, p: &ThemePalette) -> El {
    badge(agent_name, p.accent_agent, p.accent_agent_soft).label(format!("agent:{agent_name}"))
}

pub fn pill_chip<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    selected: bool,
    accent: Color,
    accent_soft: Color,
    p: &ThemePalette,
    on_press: impl Fn(&mut S) + 'static,
) -> El {
    let label_str = label.into();
    let bg = if selected { accent_soft } else { p.bg_surface };
    let fg = if selected { accent } else { p.text_primary };
    let border = if selected { accent } else { p.border_subtle };
    row()
        .key(key.into())
        .role("button")
        .label(label_str.clone())
        .h(control::CHIP_HEIGHT)
        .px(space::MD)
        .radius(radius::PILL)
        .fill(bg)
        .border(1.0, border)
        .center()
        .on_press(on_press)
        .child(text(label_str).font(type_scale::LABEL).color(fg))
}

pub fn primary_button<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    bg: Color,
    p: &ThemePalette,
    on_press: impl Fn(&mut S) + 'static,
) -> El {
    let label_str = label.into();
    // Avoid white-on-white contrast in Dark mode when a caller passes `p.text_primary` as fill.
    let fg = if bg == p.text_primary {
        p.bg_canvas
    } else {
        p.text_on_accent
    };
    row()
        .key(key.into())
        .role("button")
        .label(label_str.clone())
        .h(control::HEIGHT)
        .px(space::LG)
        .radius(radius::MD)
        .fill(bg)
        .center()
        .on_press(on_press)
        .child(text(label_str).font(type_scale::BODY_STRONG).color(fg))
}

pub fn secondary_button<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    p: &ThemePalette,
    on_press: impl Fn(&mut S) + 'static,
) -> El {
    let label_str = label.into();
    row()
        .key(key.into())
        .role("button")
        .label(label_str.clone())
        .h(control::HEIGHT)
        .px(space::MD)
        .radius(radius::MD)
        .fill(p.bg_elevated)
        .border(1.0, p.border_subtle)
        .center()
        .on_press(on_press)
        .child(
            text(label_str)
                .font(type_scale::LABEL)
                .color(p.text_primary),
        )
}

/// `secondary_button` whose handler also receives `&mut Tx`, for actions that must
/// request platform services (file pickers, dialogs) instead of only mutating state.
pub fn secondary_button_with_tx<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    p: &ThemePalette,
    on_press: impl Fn(&mut S, &mut Tx) + 'static,
) -> El {
    let label_str = label.into();
    row()
        .key(key.into())
        .role("button")
        .label(label_str.clone())
        .h(control::HEIGHT)
        .px(space::MD)
        .radius(radius::MD)
        .fill(p.bg_elevated)
        .border(1.0, p.border_subtle)
        .center()
        .on_press(on_press)
        .child(
            text(label_str)
                .font(type_scale::LABEL)
                .color(p.text_primary),
        )
}

pub fn small_button<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    fg: Color,
    bg: Color,
    p: &ThemePalette,
    on_press: impl Fn(&mut S) + 'static,
) -> El {
    let label_str = label.into();
    row()
        .key(key.into())
        .role("button")
        .label(label_str.clone())
        .h(34.0)
        .px(space::MD)
        .radius(radius::SM)
        .fill(bg)
        .border(1.0, p.border_subtle)
        .center()
        .on_press(on_press)
        .child(text(label_str).font(type_scale::CAPTION).color(fg))
}

pub fn icon_circle_btn<S: 'static>(
    key: impl Into<String>,
    glyph: &'static str,
    aria_label: &'static str,
    p: &ThemePalette,
    on_press: impl Fn(&mut S) + 'static,
) -> El {
    row()
        .key(key.into())
        .role("button")
        .label(aria_label)
        .size(control::ICON_BTN, control::ICON_BTN)
        .radius(radius::PILL)
        .fill(p.bg_surface)
        .border(1.0, p.border_subtle)
        .center()
        .on_press(on_press)
        .child(
            text(glyph)
                .font(type_scale::BODY_STRONG)
                .color(p.text_primary),
        )
}

pub fn segmented_item<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    active: bool,
    active_fg: Color,
    p: &ThemePalette,
    on_press: impl Fn(&mut S) + 'static,
) -> El {
    let label_str = label.into();
    row()
        .key(key.into())
        .role("tab")
        .label(label_str.clone())
        .a11y_selected(active)
        .grow(1.0)
        .h(36.0)
        .radius(radius::SM)
        .fill(if active {
            p.bg_canvas
        } else {
            Color::TRANSPARENT
        })
        .border(if active { 1.0 } else { 0.0 }, p.border_subtle)
        .center()
        .on_press(on_press)
        .child(
            text(label_str)
                .font(if active {
                    type_scale::BODY_STRONG
                } else {
                    type_scale::LABEL
                })
                .color(if active { active_fg } else { p.text_secondary }),
        )
}

pub fn labeled_input<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    placeholder: impl Into<String>,
    edit: &TextEdit,
    p: &ThemePalette,
    lens: impl for<'a> Fn(&'a mut S) -> &'a mut TextEdit + 'static,
) -> El {
    let label_str = label.into();
    col()
        .w_full()
        .gap(space::XS)
        .child(
            text(label_str.clone())
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        )
        .child(
            text_input(edit, type_scale::BODY)
                .single_line()
                .key(key.into())
                .label(label_str)
                .placeholder(placeholder.into(), p.text_muted)
                .color(p.text_primary)
                .w_full()
                .h(control::HEIGHT)
                .px(space::MD)
                .py(10.0)
                .radius(radius::MD)
                .fill(p.bg_canvas)
                .border(1.0, p.border_strong)
                .on_edit(lens),
        )
}

/// Masked single-line secret input (e.g. Bearer token) with an explicit Show/Hide toggle.
pub fn labeled_secret_input<S: 'static>(
    key: impl Into<String>,
    label: impl Into<String>,
    placeholder: impl Into<String>,
    edit: &SecretInput,
    p: &ThemePalette,
    lens: impl for<'a> Fn(&'a mut S) -> &'a mut SecretInput + 'static,
    on_toggle: impl Fn(&mut S) + 'static,
) -> El {
    let key_str = key.into();
    let toggle_key = format!("{key_str}-toggle");
    let label_str = label.into();
    let toggle_label = if edit.is_revealed() { "Hide" } else { "Show" };
    col()
        .w_full()
        .gap(space::XS)
        .child(
            text(label_str.clone())
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        )
        .child(
            row()
                .w_full()
                .gap(space::XS)
                .center_y()
                .child(
                    secret_input(edit, type_scale::BODY)
                        .key(key_str)
                        .label(label_str)
                        .placeholder(placeholder.into(), p.text_muted)
                        .color(p.text_primary)
                        .grow(1.0)
                        .h(control::HEIGHT)
                        .px(space::MD)
                        .py(10.0)
                        .radius(radius::MD)
                        .fill(p.bg_canvas)
                        .border(1.0, p.border_strong)
                        .on_secret_edit(lens),
                )
                .child(small_button(
                    toggle_key,
                    toggle_label,
                    p.text_secondary,
                    p.bg_elevated,
                    p,
                    on_toggle,
                )),
        )
}

pub fn progress_bar(ratio: f32, bar_color: Color, p: &ThemePalette) -> El {
    let clamped = ratio.clamp(0.0, 1.0);
    el().w_full()
        .h(6.0)
        .radius(radius::PILL)
        .fill(p.bg_elevated)
        .child(
            el().w_frac(clamped)
                .h_full()
                .radius(radius::PILL)
                .fill(bar_color),
        )
}
