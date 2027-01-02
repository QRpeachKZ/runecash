#![forbid(unsafe_code)]

pub mod i18n;
pub mod kit;
pub mod state;
pub mod theme;
pub mod views;

use rune::{App, AppSpec};
use state::AppState;

pub fn start() {
    let spec = AppSpec::without_init("RuneCash", (390.0, 844.0), views::view);
    let app = App::new(spec);
    let handle = app.handle();
    app.init(move || AppState::initialize(Some(handle))).run();
}

rune::android_main!(start);
