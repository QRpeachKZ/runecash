use std::sync::atomic::{AtomicU64, Ordering};

use crate::error::DomainError;
use crate::time::now_utc_ms;

static MONO_STATE: AtomicU64 = AtomicU64::new(0);
static RAND_MIX: AtomicU64 = AtomicU64::new(0x9e37_79b9_7f4a_7c15);

/// Validates a canonical lowercase hyphenated RFC 9562 UUIDv7 string.
/// Pattern: `^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`
pub fn validate_uuidv7(id: &str) -> Result<(), DomainError> {
    let b = id.as_bytes();
    if b.len() != 36 {
        return Err(DomainError::new(
            "invalid_uuidv7",
            format!("UUIDv7 must be 36 chars, got {}", b.len()),
        ));
    }
    for (i, &ch) in b.iter().enumerate() {
        match i {
            8 | 13 | 18 | 23 => {
                if ch != b'-' {
                    return Err(DomainError::new(
                        "invalid_uuidv7",
                        "Missing hyphen in UUIDv7",
                    ));
                }
            }
            14 => {
                if ch != b'7' {
                    return Err(DomainError::new(
                        "invalid_uuidv7",
                        "UUID version nibble must be '7'",
                    ));
                }
            }
            19 => {
                if !matches!(ch, b'8' | b'9' | b'a' | b'b') {
                    return Err(DomainError::new(
                        "invalid_uuidv7",
                        "UUID variant nibble must be one of 8, 9, a, b",
                    ));
                }
            }
            _ => {
                if !matches!(ch, b'0'..=b'9' | b'a'..=b'f') {
                    return Err(DomainError::new(
                        "invalid_uuidv7",
                        "UUIDv7 must contain lowercase hexadecimal characters only",
                    ));
                }
            }
        }
    }
    Ok(())
}

/// Generates a deterministic RFC 9562 UUIDv7 from explicit timestamp milliseconds and random bits.
pub fn generate_uuidv7_from_parts(unix_ts_ms: u64, rand_a: u16, rand_b: u64) -> String {
    let ts48 = unix_ts_ms & 0x0000_FFFF_FFFF_FFFF;
    let mut bytes = [0u8; 16];
    bytes[0] = ((ts48 >> 40) & 0xFF) as u8;
    bytes[1] = ((ts48 >> 32) & 0xFF) as u8;
    bytes[2] = ((ts48 >> 24) & 0xFF) as u8;
    bytes[3] = ((ts48 >> 16) & 0xFF) as u8;
    bytes[4] = ((ts48 >> 8) & 0xFF) as u8;
    bytes[5] = (ts48 & 0xFF) as u8;

    let ra = rand_a & 0x0FFF;
    bytes[6] = 0x70 | ((ra >> 8) as u8);
    bytes[7] = (ra & 0xFF) as u8;

    let rb = rand_b & 0x3FFF_FFFF_FFFF_FFFF;
    bytes[8] = 0x80 | (((rb >> 56) & 0x3F) as u8);
    bytes[9] = ((rb >> 48) & 0xFF) as u8;
    bytes[10] = ((rb >> 40) & 0xFF) as u8;
    bytes[11] = ((rb >> 32) & 0xFF) as u8;
    bytes[12] = ((rb >> 24) & 0xFF) as u8;
    bytes[13] = ((rb >> 16) & 0xFF) as u8;
    bytes[14] = ((rb >> 8) & 0xFF) as u8;
    bytes[15] = (rb & 0xFF) as u8;

    format_uuid_bytes(&bytes)
}

/// Generates a fresh monotonic RFC 9562 UUIDv7 using current UTC milliseconds and mixed entropy.
pub fn new_uuidv7() -> String {
    let now_ms = now_utc_ms().max(0) as u64;
    // Pack 48-bit ms + 12-bit monotonic sequence in AtomicU64 so rapid calls stay ordered & unique.
    let packed = loop {
        let prev = MONO_STATE.load(Ordering::Relaxed);
        let prev_ms = prev >> 12;
        let prev_seq = prev & 0x0FFF;
        let next = if now_ms > prev_ms {
            (now_ms << 12) | 1
        } else if prev_seq < 0x0FFF {
            (prev_ms << 12) | (prev_seq + 1)
        } else {
            ((prev_ms + 1) << 12) | 1
        };
        if MONO_STATE
            .compare_exchange_weak(prev, next, Ordering::Relaxed, Ordering::Relaxed)
            .is_ok()
        {
            break next;
        }
    };
    let ts_ms = packed >> 12;
    let rand_a = (packed & 0x0FFF) as u16;
    let rand_b = next_mixed_u64(ts_ms ^ (rand_a as u64));
    generate_uuidv7_from_parts(ts_ms, rand_a, rand_b)
}

fn next_mixed_u64(seed_extra: u64) -> u64 {
    let mut z = RAND_MIX
        .fetch_add(0x9e37_79b9_7f4a_7c15, Ordering::Relaxed)
        .wrapping_add(seed_extra)
        .wrapping_add((&seed_extra as *const u64) as usize as u64);
    z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
    z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
    z ^ (z >> 31)
}

fn format_uuid_bytes(b: &[u8; 16]) -> String {
    const HEX: &[u8; 16] = b"0123456789abcdef";
    let mut out = [0u8; 36];
    let mut j = 0;
    for (i, &byte) in b.iter().enumerate() {
        if matches!(i, 4 | 6 | 8 | 10) {
            out[j] = b'-';
            j += 1;
        }
        out[j] = HEX[(byte >> 4) as usize];
        out[j + 1] = HEX[(byte & 0x0F) as usize];
        j += 2;
    }
    // Safety: all bytes are ASCII hex digits or '-'.
    String::from_utf8(out.to_vec()).expect("valid ASCII UUID")
}
