use std::time::{SystemTime, UNIX_EPOCH};

use crate::error::DomainError;

pub const CLOCK_SKEW_THRESHOLD_MS: u64 = 60_000;

/// Returns current UTC Unix epoch milliseconds.
pub fn now_utc_ms() -> i64 {
    SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map(|d| d.as_millis() as i64)
        .unwrap_or(0)
}

/// Returns current UTC timestamp in frozen RFC 3339 millisecond format (`YYYY-MM-DDTHH:MM:SS.sssZ`).
pub fn now_utc_rfc3339_ms() -> String {
    format_utc_ms(now_utc_ms())
}

/// Validates and parses a strict UTC RFC 3339 millisecond timestamp (`YYYY-MM-DDTHH:MM:SS.sssZ`)
/// into Unix epoch milliseconds.
pub fn parse_utc_ms(s: &str) -> Result<i64, DomainError> {
    let b = s.as_bytes();
    if b.len() != 24 {
        return Err(DomainError::new(
            "invalid_timestamp",
            format!("Timestamp must be 24 chars YYYY-MM-DDTHH:MM:SS.sssZ, got '{s}'"),
        ));
    }
    if b[4] != b'-'
        || b[7] != b'-'
        || b[10] != b'T'
        || b[13] != b':'
        || b[16] != b':'
        || b[19] != b'.'
        || b[23] != b'Z'
    {
        return Err(DomainError::new(
            "invalid_timestamp",
            format!("Timestamp must use UTC RFC 3339 ms format with trailing Z, got '{s}'"),
        ));
    }

    let year = parse_digits(&b[0..4])? as i32;
    let month = parse_digits(&b[5..7])?;
    let day = parse_digits(&b[8..10])?;
    let hour = parse_digits(&b[11..13])?;
    let minute = parse_digits(&b[14..16])?;
    let second = parse_digits(&b[17..19])?;
    let millis = parse_digits(&b[20..23])?;

    if !(1..=12).contains(&month) {
        return Err(DomainError::new(
            "invalid_timestamp",
            "Month out of range 01..=12",
        ));
    }
    let max_day = days_in_month(year, month);
    if day < 1 || day > max_day {
        return Err(DomainError::new(
            "invalid_timestamp",
            "Day out of range for month",
        ));
    }
    if hour > 23 || minute > 59 || second > 59 {
        return Err(DomainError::new(
            "invalid_timestamp",
            "Time field out of range",
        ));
    }

    let days = days_from_civil(year, month, day);
    let secs = days * 86_400 + (hour as i64) * 3_600 + (minute as i64) * 60 + (second as i64);
    Ok(secs * 1_000 + (millis as i64))
}

/// Validates a strict UTC RFC 3339 millisecond timestamp string.
pub fn validate_timestamp(s: &str) -> Result<(), DomainError> {
    parse_utc_ms(s).map(|_| ())
}

/// Formats Unix epoch milliseconds into strict UTC RFC 3339 millisecond format (`YYYY-MM-DDTHH:MM:SS.sssZ`).
pub fn format_utc_ms(epoch_ms: i64) -> String {
    let secs = epoch_ms.div_euclid(1_000);
    let millis = epoch_ms.rem_euclid(1_000);
    let days = secs.div_euclid(86_400);
    let sod = secs.rem_euclid(86_400);
    let hour = sod / 3_600;
    let minute = (sod % 3_600) / 60;
    let second = sod % 60;
    let (year, month, day) = civil_from_days(days);
    format!("{year:04}-{month:02}-{day:02}T{hour:02}:{minute:02}:{second:02}.{millis:03}Z")
}

/// Extracts `(year, month, day, hour, minute)` from a valid UTC RFC 3339 ms timestamp.
pub fn split_utc_parts(s: &str) -> Result<(i32, u32, u32, u32, u32), DomainError> {
    let ms = parse_utc_ms(s)?;
    let secs = ms.div_euclid(1_000);
    let days = secs.div_euclid(86_400);
    let sod = secs.rem_euclid(86_400);
    let hour = (sod / 3_600) as u32;
    let minute = ((sod % 3_600) / 60) as u32;
    let (year, month, day) = civil_from_days(days);
    Ok((year, month, day, hour, minute))
}

/// Evaluates clock skew per `contracts/sync-protocol.md` § 6.
/// Returns `(skew_ms, warning)` where `warning` is strictly `skew_ms > 60_000`.
pub fn evaluate_clock_skew(
    client_utc_ms: i64,
    server_time: &str,
) -> Result<(u64, bool), DomainError> {
    let server_ms = parse_utc_ms(server_time)?;
    let skew_ms = client_utc_ms.abs_diff(server_ms);
    Ok((skew_ms, skew_ms > CLOCK_SKEW_THRESHOLD_MS))
}

/// Evaluates clock skew between two RFC 3339 ms timestamp strings.
pub fn evaluate_clock_skew_strs(
    client_utc: &str,
    server_time: &str,
) -> Result<(u64, bool), DomainError> {
    let client_ms = parse_utc_ms(client_utc)?;
    evaluate_clock_skew(client_ms, server_time)
}

/// Returns month date bounds `[start_iso, end_iso]` (inclusive ms) for `(year, month)`.
pub fn month_bounds_utc(year: i32, month: u32) -> (String, String) {
    let last_day = days_in_month(year, month);
    (
        format!("{year:04}-{month:02}-01T00:00:00.000Z"),
        format!("{year:04}-{month:02}-{last_day:02}T23:59:59.999Z"),
    )
}

/// Adds signed days to a timestamp string while preserving time-of-day.
pub fn shift_timestamp_ms(ts: &str, delta_ms: i64) -> Result<String, DomainError> {
    let ms = parse_utc_ms(ts)?;
    Ok(format_utc_ms(ms + delta_ms))
}

/// Advances a timestamp strictly past `prev_ts` per `contracts/domain-rules.md` § 1.4.
/// Returns `candidate_now` when `candidate_now > prev_ts`, otherwise `prev_ts + 1ms` so
/// same-millisecond edits or slight clock drift never lose LWW against their own prior state.
pub fn advance_updated_at(prev_ts: &str, candidate_now: &str) -> Result<String, DomainError> {
    let prev_ms = parse_utc_ms(prev_ts)?;
    let cand_ms = parse_utc_ms(candidate_now)?;
    if cand_ms > prev_ms {
        Ok(candidate_now.to_string())
    } else {
        Ok(format_utc_ms(prev_ms.saturating_add(1)))
    }
}

fn parse_digits(slice: &[u8]) -> Result<u32, DomainError> {
    let mut val = 0u32;
    for &c in slice {
        if !c.is_ascii_digit() {
            return Err(DomainError::new(
                "invalid_timestamp",
                "Non-digit in timestamp",
            ));
        }
        val = val * 10 + (c - b'0') as u32;
    }
    Ok(val)
}

pub fn is_leap_year(year: i32) -> bool {
    (year % 4 == 0 && year % 100 != 0) || (year % 400 == 0)
}

pub fn days_in_month(year: i32, month: u32) -> u32 {
    match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => {
            if is_leap_year(year) {
                29
            } else {
                28
            }
        }
        _ => 30,
    }
}

/// Howard Hinnant's civil-to-days algorithm (days since 1970-01-01).
pub fn days_from_civil(year: i32, month: u32, day: u32) -> i64 {
    let y = (year as i64) - if month <= 2 { 1 } else { 0 };
    let era = if y >= 0 { y } else { y - 399 } / 400;
    let yoe = (y - era * 400) as u64;
    let m = month as u64;
    let d = day as u64;
    let doy = (153 * (if m > 2 { m - 3 } else { m + 9 }) + 2) / 5 + d - 1;
    let doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    era * 146_097 + (doe as i64) - 719_468
}

/// Howard Hinnant's days-to-civil algorithm (days since 1970-01-01).
pub fn civil_from_days(days: i64) -> (i32, u32, u32) {
    let z = days + 719_468;
    let era = if z >= 0 { z } else { z - 146_096 } / 146_097;
    let doe = (z - era * 146_097) as u64;
    let yoe = (doe - doe / 1_460 + doe / 36_524 - doe / 146_096) / 365;
    let y = (yoe as i64) + era * 400;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let d = doy - (153 * mp + 2) / 5 + 1;
    let m = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = y + if m <= 2 { 1 } else { 0 };
    (year as i32, m as u32, d as u32)
}
