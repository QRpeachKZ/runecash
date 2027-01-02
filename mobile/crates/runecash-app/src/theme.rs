//! Single source of truth for RuneCash Mobile design tokens (ported from PROTOTYPE.html).
//! Raw colours, spacing steps, radii, control heights, and typography live exclusively here.

use rune::Color;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ThemeMode {
    System,
    Light,
    Dark,
}

impl ThemeMode {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::System => "system",
            Self::Light => "light",
            Self::Dark => "dark",
        }
    }

    pub fn parse(s: &str) -> Self {
        match s.trim().to_ascii_lowercase().as_str() {
            "light" => Self::Light,
            "dark" => Self::Dark,
            _ => Self::System,
        }
    }

    pub fn is_dark(self, system_dark: bool) -> bool {
        match self {
            Self::System => system_dark,
            Self::Light => false,
            Self::Dark => true,
        }
    }
}

#[derive(Debug, Clone, Copy)]
pub struct ThemePalette {
    pub is_dark: bool,
    pub bg_canvas: Color,
    pub bg_surface: Color,
    pub bg_elevated: Color,
    pub bg_key: Color,
    pub bg_key_op: Color,
    pub bg_key_active: Color,

    pub text_primary: Color,
    pub text_secondary: Color,
    pub text_muted: Color,
    pub text_on_accent: Color,

    pub border_subtle: Color,
    pub border_strong: Color,

    pub accent_expense: Color,
    pub accent_expense_soft: Color,
    pub accent_income: Color,
    pub accent_income_soft: Color,
    pub accent_transfer: Color,
    pub accent_transfer_soft: Color,
    pub accent_draft: Color,
    pub accent_draft_soft: Color,
    pub accent_agent: Color,
    pub accent_agent_soft: Color,

    pub backdrop: Color,
}

impl ThemePalette {
    pub fn light() -> Self {
        Self {
            is_dark: false,
            bg_canvas: Color::srgb(0xffffff),
            bg_surface: Color::srgb(0xf5f6f8),
            bg_elevated: Color::srgb(0xeceef2),
            bg_key: Color::srgb(0xf5f6f8),
            bg_key_op: Color::srgb(0xe8ebf0),
            bg_key_active: Color::srgb(0xdfe3ea),

            text_primary: Color::srgb(0x111318),
            text_secondary: Color::srgb(0x5a6270),
            text_muted: Color::srgb(0x6e7787),
            text_on_accent: Color::srgb(0xffffff),

            border_subtle: Color::srgba_u8(17, 19, 24, 24),
            border_strong: Color::srgba_u8(17, 19, 24, 46),

            accent_expense: Color::srgb(0xe04f44),
            accent_expense_soft: Color::srgba_u8(224, 79, 68, 28),
            accent_income: Color::srgb(0x169c65),
            accent_income_soft: Color::srgba_u8(22, 156, 101, 31),
            accent_transfer: Color::srgb(0x2563eb),
            accent_transfer_soft: Color::srgba_u8(37, 99, 235, 31),
            accent_draft: Color::srgb(0xb45309),
            accent_draft_soft: Color::srgba_u8(217, 119, 6, 36),
            accent_agent: Color::srgb(0x4f46e5),
            accent_agent_soft: Color::srgba_u8(99, 102, 241, 31),

            backdrop: Color::srgba_u8(10, 12, 16, 115),
        }
    }

    pub fn dark() -> Self {
        Self {
            is_dark: true,
            bg_canvas: Color::srgb(0x111317),
            bg_surface: Color::srgb(0x191c22),
            bg_elevated: Color::srgb(0x232730),
            bg_key: Color::srgb(0x1a1d24),
            bg_key_op: Color::srgb(0x242832),
            bg_key_active: Color::srgb(0x2e3440),

            text_primary: Color::srgb(0xf3f5f8),
            text_secondary: Color::srgb(0xa2abb9),
            text_muted: Color::srgb(0x7c8594),
            text_on_accent: Color::srgb(0xffffff),

            border_subtle: Color::srgba_u8(255, 255, 255, 22),
            border_strong: Color::srgba_u8(255, 255, 255, 44),

            accent_expense: Color::srgb(0xf2645a),
            accent_expense_soft: Color::srgba_u8(242, 100, 90, 40),
            accent_income: Color::srgb(0x27c07d),
            accent_income_soft: Color::srgba_u8(39, 192, 125, 40),
            accent_transfer: Color::srgb(0x60a5fa),
            accent_transfer_soft: Color::srgba_u8(96, 165, 250, 40),
            accent_draft: Color::srgb(0xf59e0b),
            accent_draft_soft: Color::srgba_u8(245, 158, 11, 42),
            accent_agent: Color::srgb(0x818cf8),
            accent_agent_soft: Color::srgba_u8(129, 140, 248, 42),

            backdrop: Color::srgba_u8(0, 0, 0, 165),
        }
    }

    pub fn resolve(mode: ThemeMode, system_dark: bool) -> Self {
        if mode.is_dark(system_dark) {
            Self::dark()
        } else {
            Self::light()
        }
    }
}

pub mod space {
    pub const XS: f32 = 4.0;
    pub const SM: f32 = 8.0;
    pub const MD: f32 = 12.0;
    pub const LG: f32 = 16.0;
    pub const XL: f32 = 20.0;
    pub const XXL: f32 = 24.0;
}

pub mod radius {
    pub const SM: f32 = 8.0;
    pub const MD: f32 = 12.0;
    pub const LG: f32 = 16.0;
    pub const XL: f32 = 20.0;
    pub const PILL: f32 = 999.0;
}

pub mod control {
    pub const HEIGHT: f32 = 44.0;
    pub const KEY_HEIGHT: f32 = 46.0;
    pub const CHIP_HEIGHT: f32 = 36.0;
    pub const ICON_BTN: f32 = 38.0;
    pub const NAV_HEIGHT: f32 = 56.0;
}

pub mod type_scale {
    use rune::TextStyle;

    pub const AMOUNT_DISPLAY: TextStyle = TextStyle::new(34.0, 700.0).lh(38.0).features("'tnum' 1");
    pub const BALANCE: TextStyle = TextStyle::new(24.0, 700.0).lh(28.0).features("'tnum' 1");
    pub const FORMULA: TextStyle = TextStyle::new(13.0, 500.0).lh(16.0).features("'tnum' 1");
    pub const SCREEN_TITLE: TextStyle = TextStyle::new(18.0, 600.0).lh(22.0);
    pub const CARD_TITLE: TextStyle = TextStyle::new(15.0, 600.0).lh(20.0);
    pub const SECTION: TextStyle = TextStyle::new(11.5, 600.0).lh(15.0);
    pub const BODY: TextStyle = TextStyle::new(14.0, 400.0).lh(18.0);
    pub const BODY_STRONG: TextStyle = TextStyle::new(14.0, 600.0).lh(18.0);
    pub const BODY_TABULAR: TextStyle = TextStyle::new(14.0, 600.0).lh(18.0).features("'tnum' 1");
    pub const LABEL: TextStyle = TextStyle::new(13.0, 500.0).lh(16.0);
    pub const CAPTION: TextStyle = TextStyle::new(11.5, 500.0).lh(15.0);
    pub const BADGE: TextStyle = TextStyle::new(10.5, 600.0).lh(13.0);
    pub const KEYPAD: TextStyle = TextStyle::new(20.0, 500.0).lh(24.0).features("'tnum' 1");
    pub const MONO: TextStyle = TextStyle::new(12.0, 500.0).mono().lh(16.0);
}
