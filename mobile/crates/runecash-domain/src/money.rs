use crate::error::DomainError;

const CALC_SCALE: i128 = 10_000; // 4 decimal places internally; minor unit = 2 decimal places (100)
const MINOR_TO_CALC: i128 = 100;

/// Returns a short display symbol for common ISO-4217 currencies, falling back to the 3-letter code.
pub fn currency_symbol(currency: &str) -> &str {
    match currency {
        "RUB" => "₽",
        "USD" => "$",
        "EUR" => "€",
        "GBP" => "£",
        "KZT" => "₸",
        "JPY" | "CNY" => "¥",
        "TRY" => "₺",
        other => other,
    }
}

/// Formats integer minor units as a human-readable amount with space thousands separators and currency symbol.
/// Uses strictly integer arithmetic (zero floats).
pub fn format_minor(amount_minor: i64, currency: &str) -> String {
    let neg = amount_minor < 0;
    let abs = amount_minor.unsigned_abs();
    let major = abs / 100;
    let minor = abs % 100;
    let major_str = format_grouped_u64(major);
    let sym = currency_symbol(currency);
    let sign = if neg { "−" } else { "" };
    if minor == 0 {
        format!("{sign}{major_str} {sym}")
    } else {
        format!("{sign}{major_str}.{minor:02} {sym}")
    }
}

/// Formats integer minor units with explicit `+` / `−` sign prefix.
pub fn format_minor_signed(amount_minor: i64, currency: &str) -> String {
    if amount_minor > 0 {
        format!("+{}", format_minor(amount_minor, currency))
    } else {
        format_minor(amount_minor, currency)
    }
}

/// Formats minor units as plain decimal digits for editing (e.g., `35000` -> `"350"`, `1250` -> `"12.50"`).
pub fn format_minor_plain(amount_minor: i64) -> String {
    let neg = amount_minor < 0;
    let abs = amount_minor.unsigned_abs();
    let major = abs / 100;
    let minor = abs % 100;
    let sign = if neg { "-" } else { "" };
    if minor == 0 {
        format!("{sign}{major}")
    } else {
        format!("{sign}{major}.{minor:02}")
    }
}

fn format_grouped_u64(n: u64) -> String {
    let s = n.to_string();
    let bytes = s.as_bytes();
    let mut out = String::with_capacity(s.len() + s.len() / 3);
    for (i, &ch) in bytes.iter().enumerate() {
        let rem = bytes.len() - i;
        if i > 0 && rem.is_multiple_of(3) {
            out.push(' ');
        }
        out.push(ch as char);
    }
    out
}

/// Parses a plain decimal money string (`.` or `,` separator, optional leading sign, optional spaces)
/// into exact `i64` minor units (100 minor units per major unit). Zero floating-point math.
pub fn parse_minor(input: &str) -> Result<i64, DomainError> {
    let cleaned: String = input.chars().filter(|c| !c.is_whitespace()).collect();
    if cleaned.is_empty() {
        return Err(DomainError::new("invalid_amount", "Amount is empty"));
    }
    let (neg, rest) = if let Some(r) = cleaned.strip_prefix('-') {
        (true, r)
    } else if let Some(r) = cleaned.strip_prefix('−') {
        (true, r)
    } else if let Some(r) = cleaned.strip_prefix('+') {
        (false, r)
    } else {
        (false, cleaned.as_str())
    };
    if rest.is_empty() {
        return Err(DomainError::new("invalid_amount", "Amount missing digits"));
    }

    let normalized = rest.replace(',', ".");
    let mut parts = normalized.split('.');
    let whole_str = parts.next().unwrap_or("");
    let frac_str = parts.next();
    if parts.next().is_some() {
        return Err(DomainError::new(
            "invalid_amount",
            "Multiple decimal separators in amount",
        ));
    }

    let whole: i128 = if whole_str.is_empty() {
        0
    } else {
        if !whole_str.bytes().all(|b| b.is_ascii_digit()) {
            return Err(DomainError::new(
                "invalid_amount",
                "Invalid digit in amount",
            ));
        }
        whole_str
            .parse::<i128>()
            .map_err(|_| DomainError::new("invalid_amount", "Amount overflow"))?
    };

    let frac: i128 = match frac_str {
        None | Some("") => 0,
        Some(f) => {
            if !f.bytes().all(|b| b.is_ascii_digit()) {
                return Err(DomainError::new(
                    "invalid_amount",
                    "Invalid fractional digit in amount",
                ));
            }
            if f.len() > 2 {
                return Err(DomainError::new(
                    "invalid_amount",
                    "Amount supports at most 2 decimal places",
                ));
            }
            let d = f
                .parse::<i128>()
                .map_err(|_| DomainError::new("invalid_amount", "Fraction overflow"))?;
            if f.len() == 1 { d * 10 } else { d }
        }
    };

    if whole_str.is_empty() && frac_str.is_none_or(str::is_empty) {
        return Err(DomainError::new("invalid_amount", "Amount missing digits"));
    }

    let minor = whole
        .checked_mul(100)
        .and_then(|w| w.checked_add(frac))
        .ok_or_else(|| DomainError::new("invalid_amount", "Amount overflow"))?;
    let signed = if neg { -minor } else { minor };
    i64::try_from(signed).map_err(|_| DomainError::new("invalid_amount", "Amount exceeds i64"))
}

/// Returns true if the calculator expression contains an infix arithmetic operator.
pub fn calc_has_operator(expr: &str) -> bool {
    let trimmed = expr.trim();
    for (i, ch) in trimmed.char_indices() {
        if matches!(ch, '+' | '*' | '×' | '/' | '÷') {
            return true;
        }
        if matches!(ch, '-' | '−') && i > 0 {
            return true;
        }
    }
    false
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Token {
    Num(i128), // scaled by CALC_SCALE (10_000)
    Plus,
    Minus,
    Mul,
    Div,
    LParen,
    RParen,
}

/// Evaluates an arithmetic expression (`+`, `-`, `*`, `/`, Unicode `−`, `×`, `÷`, decimals `.` or `,`)
/// strictly in scaled fixed-point `i128` integer arithmetic, returning exact `i64` minor units
/// (rounded half away from zero). Zero floating-point operations.
pub fn eval_calc_expression(expr: &str) -> Result<i64, DomainError> {
    let tokens = tokenize(expr)?;
    if tokens.is_empty() {
        return Ok(0);
    }
    let mut pos = 0usize;
    let scaled = parse_expr(&tokens, &mut pos)?;
    if pos != tokens.len() {
        return Err(DomainError::new(
            "invalid_amount",
            "Unexpected trailing token in expression",
        ));
    }
    // Convert from CALC_SCALE (10_000) to minor units (100) with round-half-away-from-zero.
    let minor = div_round_half_away(scaled, MINOR_TO_CALC)?;
    i64::try_from(minor).map_err(|_| DomainError::new("invalid_amount", "Expression overflow"))
}

fn tokenize(expr: &str) -> Result<Vec<Token>, DomainError> {
    let mut out = Vec::new();
    let chars: Vec<char> = expr.chars().collect();
    let mut i = 0;
    while i < chars.len() {
        let ch = chars[i];
        if ch.is_whitespace() {
            i += 1;
            continue;
        }
        match ch {
            '+' => {
                out.push(Token::Plus);
                i += 1;
            }
            '-' | '−' => {
                out.push(Token::Minus);
                i += 1;
            }
            '*' | '×' => {
                out.push(Token::Mul);
                i += 1;
            }
            '/' | '÷' => {
                out.push(Token::Div);
                i += 1;
            }
            '(' => {
                out.push(Token::LParen);
                i += 1;
            }
            ')' => {
                out.push(Token::RParen);
                i += 1;
            }
            '0'..='9' | '.' | ',' => {
                let start = i;
                let mut seen_sep = false;
                while i < chars.len() {
                    let c = chars[i];
                    if c.is_ascii_digit() {
                        i += 1;
                    } else if (c == '.' || c == ',') && !seen_sep {
                        seen_sep = true;
                        i += 1;
                    } else {
                        break;
                    }
                }
                let num_str: String = chars[start..i].iter().collect();
                let scaled = parse_scaled_decimal(&num_str)?;
                out.push(Token::Num(scaled));
            }
            _ => {
                return Err(DomainError::new(
                    "invalid_amount",
                    format!("Unsupported character '{ch}' in calculator expression"),
                ));
            }
        }
    }
    // Strip trailing dangling operator while user is mid-entry (matches calculator UX).
    while matches!(
        out.last(),
        Some(Token::Plus | Token::Minus | Token::Mul | Token::Div)
    ) {
        out.pop();
    }
    Ok(out)
}

fn parse_scaled_decimal(s: &str) -> Result<i128, DomainError> {
    let norm = s.replace(',', ".");
    let mut parts = norm.split('.');
    let whole_s = parts.next().unwrap_or("");
    let frac_s = parts.next().unwrap_or("");
    if whole_s.is_empty() && frac_s.is_empty() {
        return Err(DomainError::new("invalid_amount", "Empty decimal token"));
    }
    let whole: i128 = if whole_s.is_empty() {
        0
    } else {
        whole_s
            .parse::<i128>()
            .map_err(|_| DomainError::new("invalid_amount", "Number overflow"))?
    };
    let mut frac_val: i128 = 0;
    let mut scale_div: i128 = CALC_SCALE;
    for b in frac_s.bytes().take(4) {
        scale_div /= 10;
        frac_val += ((b - b'0') as i128) * scale_div;
    }
    whole
        .checked_mul(CALC_SCALE)
        .and_then(|w| w.checked_add(frac_val))
        .ok_or_else(|| DomainError::new("invalid_amount", "Number overflow"))
}

fn parse_expr(tokens: &[Token], pos: &mut usize) -> Result<i128, DomainError> {
    let mut lhs = parse_term(tokens, pos)?;
    while let Some(&tok) = tokens.get(*pos) {
        match tok {
            Token::Plus => {
                *pos += 1;
                let rhs = parse_term(tokens, pos)?;
                lhs = lhs
                    .checked_add(rhs)
                    .ok_or_else(|| DomainError::new("invalid_amount", "Addition overflow"))?;
            }
            Token::Minus => {
                *pos += 1;
                let rhs = parse_term(tokens, pos)?;
                lhs = lhs
                    .checked_sub(rhs)
                    .ok_or_else(|| DomainError::new("invalid_amount", "Subtraction overflow"))?;
            }
            _ => break,
        }
    }
    Ok(lhs)
}

fn parse_term(tokens: &[Token], pos: &mut usize) -> Result<i128, DomainError> {
    let mut lhs = parse_unary(tokens, pos)?;
    while let Some(&tok) = tokens.get(*pos) {
        match tok {
            Token::Mul => {
                *pos += 1;
                let rhs = parse_unary(tokens, pos)?;
                let prod = lhs
                    .checked_mul(rhs)
                    .ok_or_else(|| DomainError::new("invalid_amount", "Multiplication overflow"))?;
                lhs = div_round_half_away(prod, CALC_SCALE)?;
            }
            Token::Div => {
                *pos += 1;
                let rhs = parse_unary(tokens, pos)?;
                if rhs == 0 {
                    return Err(DomainError::new("invalid_amount", "Division by zero"));
                }
                let num = lhs
                    .checked_mul(CALC_SCALE)
                    .ok_or_else(|| DomainError::new("invalid_amount", "Division overflow"))?;
                lhs = div_round_half_away(num, rhs)?;
            }
            _ => break,
        }
    }
    Ok(lhs)
}

fn parse_unary(tokens: &[Token], pos: &mut usize) -> Result<i128, DomainError> {
    match tokens.get(*pos) {
        Some(Token::Plus) => {
            *pos += 1;
            parse_unary(tokens, pos)
        }
        Some(Token::Minus) => {
            *pos += 1;
            let v = parse_unary(tokens, pos)?;
            v.checked_neg()
                .ok_or_else(|| DomainError::new("invalid_amount", "Negation overflow"))
        }
        _ => parse_primary(tokens, pos),
    }
}

fn parse_primary(tokens: &[Token], pos: &mut usize) -> Result<i128, DomainError> {
    match tokens.get(*pos) {
        Some(Token::Num(n)) => {
            *pos += 1;
            Ok(*n)
        }
        Some(Token::LParen) => {
            *pos += 1;
            let val = parse_expr(tokens, pos)?;
            match tokens.get(*pos) {
                Some(Token::RParen) => {
                    *pos += 1;
                    Ok(val)
                }
                _ => Err(DomainError::new(
                    "invalid_amount",
                    "Unclosed parenthesis in expression",
                )),
            }
        }
        _ => Err(DomainError::new(
            "invalid_amount",
            "Expected number in calculator expression",
        )),
    }
}

fn div_round_half_away(num: i128, den: i128) -> Result<i128, DomainError> {
    if den == 0 {
        return Err(DomainError::new("invalid_amount", "Division by zero"));
    }
    let sign = if (num < 0) ^ (den < 0) { -1i128 } else { 1i128 };
    let an = num.unsigned_abs();
    let ad = den.unsigned_abs();
    let q = an / ad;
    let r = an % ad;
    let rounded = if r * 2 >= ad { q + 1 } else { q };
    let signed = (rounded as i128)
        .checked_mul(sign)
        .ok_or_else(|| DomainError::new("invalid_amount", "Rounding overflow"))?;
    Ok(signed)
}
