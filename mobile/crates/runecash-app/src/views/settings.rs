use rune::{El, ScrollSpec, col, row, text, text_input};
#[cfg(target_os = "android")]
use rune::{FileDialogOptions, Tx};
use runecash_domain::CategoryKind;

use crate::i18n::{Copy, Language};
#[cfg(target_os = "android")]
use crate::kit::secondary_button_with_tx;
use crate::kit::{
    badge, card, labeled_input, labeled_secret_input, pill_chip, primary_button, screen_title,
    secondary_button, section_heading, segmented_item, small_button,
};
use crate::state::AppState;
use crate::theme::{ThemeMode, ThemePalette, control, radius, space, type_scale};

pub fn view(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let header = row()
        .w_full()
        .px(space::LG)
        .pt(space::MD)
        .pb(space::SM)
        .justify_between()
        .center_y()
        .child(screen_title(t.settings_title, "settings-heading", p));

    // 1. Appearance & Language
    let appearance_card = card(p)
        .child(section_heading(t.appearance, p))
        .child(
            row()
                .w_full()
                .padding(3.0)
                .radius(radius::MD)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(3.0)
                .child(segmented_item(
                    "theme-system",
                    t.theme_system,
                    s.theme_mode == ThemeMode::System,
                    p.text_primary,
                    p,
                    |s: &mut AppState| s.set_theme_mode(ThemeMode::System),
                ))
                .child(segmented_item(
                    "theme-light",
                    t.theme_light,
                    s.theme_mode == ThemeMode::Light,
                    p.text_primary,
                    p,
                    |s: &mut AppState| s.set_theme_mode(ThemeMode::Light),
                ))
                .child(segmented_item(
                    "theme-dark",
                    t.theme_dark,
                    s.theme_mode == ThemeMode::Dark,
                    p.text_primary,
                    p,
                    |s: &mut AppState| s.set_theme_mode(ThemeMode::Dark),
                )),
        )
        .child(section_heading(t.language, p).pt(space::XS))
        .child(
            row()
                .w_full()
                .padding(3.0)
                .radius(radius::MD)
                .fill(p.bg_canvas)
                .border(1.0, p.border_subtle)
                .gap(3.0)
                .child(segmented_item(
                    "lang-en",
                    "English",
                    s.language == Language::En,
                    p.text_primary,
                    p,
                    |s: &mut AppState| s.set_language(Language::En),
                ))
                .child(segmented_item(
                    "lang-ru",
                    "Русский",
                    s.language == Language::Ru,
                    p.text_primary,
                    p,
                    |s: &mut AppState| s.set_language(Language::Ru),
                )),
        );

    // 2. Self-Hosted Sync Settings (with prominent >60s Clock Skew Warning banner)
    let sync_card = build_sync_card(s, p, t);

    // 3. Local-First Snapshot Export & Import
    #[cfg(not(target_os = "android"))]
    let snapshot_card = card(p)
        .key("settings-snapshot-card")
        .child(section_heading(t.data_section, p))
        .child(labeled_input(
            "snapshot-path-input",
            t.snapshot_path_label,
            "/path/to/runecash_snapshot.json",
            &s.snapshot_path_edit,
            p,
            |s: &mut AppState| &mut s.snapshot_path_edit,
        ))
        .child(snapshot_buttons_path(p, t));

    // On Android there is no arbitrary filesystem path to type: export and import go
    // through the Storage Access Framework document picker instead.
    #[cfg(target_os = "android")]
    let snapshot_card = card(p)
        .key("settings-snapshot-card")
        .child(section_heading(t.data_section, p))
        .child(snapshot_buttons_saf(p, t));

    // 4. 2-Level Category Tree Editor
    let cat_card = build_category_editor_card(s, p, t);

    let body = col()
        .w_full()
        .px(space::LG)
        .gap(space::MD)
        .pb(space::LG)
        .child(appearance_card)
        .child(sync_card)
        .child(snapshot_card)
        .child(cat_card);

    col()
        .key("screen-settings")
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

#[cfg(not(target_os = "android"))]
fn snapshot_buttons_path(p: &ThemePalette, t: &Copy) -> El {
    row()
        .w_full()
        .gap(space::SM)
        .child(
            secondary_button(
                "snapshot-export-btn",
                t.export_snapshot,
                p,
                |s: &mut AppState| s.export_snapshot(),
            )
            .grow(1.0),
        )
        .child(
            secondary_button(
                "snapshot-import-btn",
                t.import_snapshot,
                p,
                |s: &mut AppState| s.import_snapshot(),
            )
            .grow(1.0),
        )
}

#[cfg(target_os = "android")]
fn snapshot_buttons_saf(p: &ThemePalette, t: &Copy) -> El {
    row()
        .w_full()
        .gap(space::SM)
        .child(
            secondary_button_with_tx(
                "snapshot-export-btn",
                t.export_snapshot,
                p,
                |_s: &mut AppState, tx: &mut Tx| {
                    let options = FileDialogOptions {
                        title: t.export_snapshot.to_string(),
                        file_name: Some("runecash_snapshot.json".to_string()),
                        ..Default::default()
                    }
                    .filter("JSON", &["json"]);
                    tx.pick_save_file(options, |s: &mut AppState, result, _tx| match result {
                        Ok(Some(handle)) => s.export_snapshot_to_handle(handle),
                        Ok(None) => {}
                        Err(e) => s.set_toast(format!("Export failed: {e}"), true),
                    });
                },
            )
            .grow(1.0),
        )
        .child(
            secondary_button_with_tx(
                "snapshot-import-btn",
                t.import_snapshot,
                p,
                |_s: &mut AppState, tx: &mut Tx| {
                    // Leave filters empty on Android ACTION_OPEN_DOCUMENT so Rune passes `*/*`
                    // and DocumentsUI never greys out `.json` files classified by providers as
                    // `text/plain` or `application/octet-stream`; JSON is validated strictly on read.
                    let options = FileDialogOptions {
                        title: t.import_snapshot.to_string(),
                        ..Default::default()
                    };
                    tx.pick_file(options, |s: &mut AppState, result, _tx| match result {
                        Ok(Some(handle)) => s.import_snapshot_from_handle(handle),
                        Ok(None) => {}
                        Err(e) => s.set_toast(format!("Import failed: {e}"), true),
                    });
                },
            )
            .grow(1.0),
        )
}

fn build_sync_card(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let configured = s.sync_state.server_url.is_some() && s.sync_state.auth_token.is_some();
    let status_badge = if s.sync_in_flight {
        badge(t.syncing_status, p.accent_agent, p.accent_agent_soft)
    } else if configured {
        badge(
            format!(
                "seq {} · outbox {}",
                s.sync_state.last_synced_seq, s.outbox_count
            ),
            p.accent_income,
            p.accent_income_soft,
        )
    } else {
        badge(t.local_status, p.text_secondary, p.bg_elevated)
    };

    let mut sec = card(p).key("settings-sync-card").child(
        row()
            .w_full()
            .justify_between()
            .center_y()
            .child(section_heading(t.sync_section, p))
            .child(status_badge),
    );

    if s.sync_state.clock_skew_warning {
        sec = sec.child(
            col()
                .key("clock-skew-banner")
                .role("alert")
                .w_full()
                .padding(space::MD)
                .radius(radius::MD)
                .fill(p.accent_draft_soft)
                .border(1.0, p.accent_draft)
                .gap(2.0)
                .child(
                    text(format!(
                        "⚠ {} ({}s)",
                        t.clock_skew_warning,
                        s.sync_state.last_clock_skew_ms / 1000
                    ))
                    .w_full()
                    .wrap()
                    .font(type_scale::BODY_STRONG)
                    .color(p.accent_draft),
                ),
        );
    }

    if !configured {
        sec = sec.child(
            text(t.offline_mode_hint)
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        );
    }

    sec = sec
        .child(labeled_input(
            "sync-url-input",
            t.server_url_label,
            "https://runecash.example.com",
            &s.sync_url_edit,
            p,
            |s: &mut AppState| &mut s.sync_url_edit,
        ))
        .child(labeled_secret_input(
            "sync-token-input",
            t.token_label,
            "Bearer token...",
            &s.sync_token_edit,
            p,
            |s: &mut AppState| &mut s.sync_token_edit,
            |s: &mut AppState| {
                s.sync_token_edit.toggle_visibility();
            },
        ))
        .child(labeled_input(
            "sync-device-input",
            t.device_id_label,
            "pixel-9",
            &s.sync_device_edit,
            p,
            |s: &mut AppState| &mut s.sync_device_edit,
        ));

    if let Some(ref ts) = s.sync_state.last_sync_at {
        sec = sec.child(
            text(format!("Last sync: {ts}"))
                .key("sync-last-at")
                .font(type_scale::CAPTION)
                .color(p.text_secondary),
        );
    }
    if let Some(ref err) = s.sync_state.last_sync_error {
        sec = sec.child(
            text(format!("Last error: {err}"))
                .key("sync-last-error")
                .font(type_scale::CAPTION)
                .color(p.accent_expense),
        );
    }

    sec.child(
        row()
            .w_full()
            .gap(space::SM)
            .child(
                secondary_button("sync-save-btn", t.save_sync_btn, p, |s: &mut AppState| {
                    s.save_sync_settings();
                })
                .grow(1.0),
            )
            .child(
                primary_button(
                    "sync-now-btn",
                    if s.sync_in_flight {
                        t.syncing_status
                    } else {
                        t.sync_now_btn
                    },
                    p.accent_agent,
                    p,
                    |s: &mut AppState| s.trigger_sync_now(),
                )
                .grow(1.0),
            ),
    )
}

fn build_category_editor_card(s: &AppState, p: &ThemePalette, t: &Copy) -> El {
    let mut sec = card(p)
        .key("settings-categories-card")
        .child(section_heading(t.categories_section, p))
        .child(
            row()
                .w_full()
                .gap(space::XS)
                .child(pill_chip(
                    "cat-kind-expense",
                    t.expense,
                    s.new_root_cat_kind == CategoryKind::Expense,
                    p.accent_expense,
                    p.accent_expense_soft,
                    p,
                    |s: &mut AppState| s.new_root_cat_kind = CategoryKind::Expense,
                ))
                .child(pill_chip(
                    "cat-kind-income",
                    t.income,
                    s.new_root_cat_kind == CategoryKind::Income,
                    p.accent_income,
                    p.accent_income_soft,
                    p,
                    |s: &mut AppState| s.new_root_cat_kind = CategoryKind::Income,
                ))
                .child(pill_chip(
                    "cat-kind-both",
                    "Both",
                    s.new_root_cat_kind == CategoryKind::Both,
                    p.accent_agent,
                    p.accent_agent_soft,
                    p,
                    |s: &mut AppState| s.new_root_cat_kind = CategoryKind::Both,
                )),
        )
        .child(
            row()
                .w_full()
                .gap(space::SM)
                .center_y()
                .child(
                    text_input(&s.new_root_cat_name, type_scale::BODY)
                        .single_line()
                        .key("cat-new-root-name")
                        .label("New root category")
                        .placeholder(t.new_root_cat_ph, p.text_muted)
                        .color(p.text_primary)
                        .grow(1.0)
                        .h(control::HEIGHT)
                        .px(space::MD)
                        .py(10.0)
                        .radius(radius::MD)
                        .fill(p.bg_canvas)
                        .border(1.0, p.border_strong)
                        .on_edit(|s: &mut AppState| &mut s.new_root_cat_name),
                )
                .child(primary_button(
                    "cat-new-root-submit",
                    t.add_btn,
                    p.accent_agent,
                    p,
                    |s: &mut AppState| s.add_root_category(),
                )),
        );

    if let Some(ref err) = s.cat_editor_error {
        sec = sec.child(
            text(err.clone())
                .font(type_scale::CAPTION)
                .color(p.accent_expense),
        );
    }

    let roots: Vec<_> = s
        .categories
        .iter()
        .filter(|c| c.parent_id.is_none())
        .collect();

    for root in roots {
        let rid_sub = root.id.clone();
        let rid_del = root.id.clone();
        let is_adding_sub = s.adding_sub_parent_id.as_deref() == Some(root.id.as_str());

        let mut root_block = col()
            .w_full()
            .padding(space::SM)
            .radius(radius::MD)
            .fill(p.bg_canvas)
            .border(1.0, p.border_subtle)
            .gap(space::XS)
            .child(
                row()
                    .w_full()
                    .justify_between()
                    .center_y()
                    .child(
                        row()
                            .gap(space::XS)
                            .center_y()
                            .child(
                                text(root.name.clone())
                                    .font(type_scale::BODY_STRONG)
                                    .color(p.text_primary),
                            )
                            .child(badge(root.kind.as_str(), p.text_secondary, p.bg_elevated)),
                    )
                    .child(
                        row()
                            .gap(space::XS)
                            .child(small_button(
                                format!("cat-add-sub-{}", root.id),
                                t.add_sub_btn,
                                p.accent_agent,
                                p.accent_agent_soft,
                                p,
                                move |s: &mut AppState| {
                                    s.adding_sub_parent_id = Some(rid_sub.clone());
                                    s.new_sub_cat_name.clear();
                                },
                            ))
                            .child(small_button(
                                format!("cat-del-{}", root.id),
                                "×",
                                p.accent_expense,
                                p.accent_expense_soft,
                                p,
                                move |s: &mut AppState| s.delete_category(&rid_del),
                            )),
                    ),
            );

        if is_adding_sub {
            let pid_submit = root.id.clone();
            root_block = root_block.child(
                row()
                    .w_full()
                    .gap(space::XS)
                    .center_y()
                    .child(
                        text_input(&s.new_sub_cat_name, type_scale::BODY)
                            .key("cat-new-sub-name")
                            .label("New subcategory")
                            .placeholder(t.new_sub_cat_ph, p.text_muted)
                            .color(p.text_primary)
                            .grow(1.0)
                            .h(38.0)
                            .px(space::SM)
                            .py(6.0)
                            .radius(radius::SM)
                            .fill(p.bg_surface)
                            .border(1.0, p.border_strong)
                            .on_edit(|s: &mut AppState| &mut s.new_sub_cat_name),
                    )
                    .child(small_button(
                        "cat-new-sub-submit",
                        t.add_btn,
                        p.text_on_accent,
                        p.accent_income,
                        p,
                        move |s: &mut AppState| s.add_subcategory(&pid_submit),
                    )),
            );
        }

        // Level-2 children (strict depth <= 2: no "+ Sub" control on Level-2 rows)
        for child in s.children_of(&root.id) {
            let cid_del = child.id.clone();
            root_block = root_block.child(
                row()
                    .w_full()
                    .pl(space::LG)
                    .justify_between()
                    .center_y()
                    .child(
                        text(format!("↳ {}", child.name))
                            .font(type_scale::CAPTION)
                            .color(p.text_secondary),
                    )
                    .child(small_button(
                        format!("cat-del-{}", child.id),
                        "×",
                        p.text_muted,
                        p.bg_surface,
                        p,
                        move |s: &mut AppState| s.delete_category(&cid_del),
                    )),
            );
        }

        sec = sec.child(root_block);
    }

    sec
}
