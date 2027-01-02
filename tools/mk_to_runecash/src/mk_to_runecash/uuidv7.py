"""RFC 9562 canonical lowercase monotonic UUIDv7 generator and validator."""

from __future__ import annotations

import re
import secrets
import time

UUIDV7_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")


def is_valid_uuidv7(value: object) -> bool:
    return isinstance(value, str) and bool(UUIDV7_RE.match(value))


class UuidV7Generator:
    """Monotonic RFC 9562 UUIDv7 generator.

    Guarantees strictly increasing UUID strings even when multiple IDs are
    generated within the same millisecond, preserving chronological sort order
    for same-minute migrated transactions.
    """

    def __init__(self) -> None:
        self._last_ms = -1
        self._seq = 0

    def next_id(self, ts_ms: int | None = None) -> str:
        now_ms = time.time_ns() // 1_000_000 if ts_ms is None else ts_ms
        if now_ms < 0 or now_ms >= (1 << 48):
            raise ValueError(f"UUIDv7 timestamp out of 48-bit ms range: {now_ms}")

        if now_ms > self._last_ms:
            self._last_ms = now_ms
            # Leave headroom for up to 3072 monotonic increments within the same ms.
            self._seq = secrets.randbits(10)
        else:
            self._seq += 1
            if self._seq > 0xFFF:
                self._last_ms += 1
                self._seq = 0

        rand_b = secrets.randbits(62)

        # Assemble 128-bit integer per RFC 9562 § 5.7:
        # 48-bit unix_ts_ms | 4-bit ver (0b0111) | 12-bit rand_a | 2-bit var (0b10) | 62-bit rand_b
        value = (self._last_ms << 80) | (0x7 << 76) | (self._seq << 64) | (0b10 << 62) | rand_b
        hex_str = f"{value:032x}"
        return f"{hex_str[0:8]}-{hex_str[8:12]}-{hex_str[12:16]}-{hex_str[16:20]}-{hex_str[20:32]}"
