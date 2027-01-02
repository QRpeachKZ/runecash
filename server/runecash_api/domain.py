"""Frozen RuneCash domain validators, canonicalizers, and UUIDv7 helpers."""

from __future__ import annotations

import os
import re
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from runecash_api.errors import ApiError

UUIDV7_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"
)
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
TIMESTAMP_RE = re.compile(
    r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"
    r"T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{3}Z$"
)
DATE_ONLY_RE = re.compile(r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])$")
ORIGIN_RE = re.compile(r"^(mobile|migration|agent:[a-z0-9][a-z0-9_-]{0,47})$")
AGENT_ORIGIN_RE = re.compile(r"^agent:[a-z0-9][a-z0-9_-]{0,47}$")
DEVICE_ID_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")

CATEGORY_KINDS = frozenset({"expense", "income", "both"})
TX_TYPES = frozenset({"expense", "income", "transfer_out", "transfer_in"})
TRANSFER_TYPES = frozenset({"transfer_out", "transfer_in"})
TX_STATUSES = frozenset({"confirmed", "draft"})
I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1


def generate_uuidv7() -> str:
    """Generate a canonical lowercase RFC 9562 UUIDv7 string."""
    ms = time.time_ns() // 1_000_000
    rand_bytes = os.urandom(10)
    rand_a = int.from_bytes(rand_bytes[:2], "big") & 0x0FFF
    rand_b = int.from_bytes(rand_bytes[2:], "big") & ((1 << 62) - 1)
    value = (ms << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
    hex_str = f"{value:032x}"
    return (
        f"{hex_str[0:8]}-{hex_str[8:12]}-{hex_str[12:16]}-"
        f"{hex_str[16:20]}-{hex_str[20:32]}"
    )


def now_utc_ms() -> datetime:
    """Current UTC datetime truncated to exact millisecond precision."""
    dt = datetime.now(UTC)
    return dt.replace(microsecond=(dt.microsecond // 1000) * 1000)


def format_utc_ms(dt: datetime | None) -> str | None:
    """Format a datetime as UTC RFC 3339 with fixed millisecond precision."""
    if dt is None:
        return None
    utc_dt = dt.astimezone(UTC)
    ms = utc_dt.microsecond // 1000
    return f"{utc_dt.strftime('%Y-%m-%dT%H:%M:%S')}.{ms:03d}Z"


def ensure_monotonic_updated_at(previous: datetime) -> datetime:
    """Return a UTC ms timestamp strictly greater than `previous`."""
    now = now_utc_ms()
    prev_ms = previous.astimezone(UTC).replace(
        microsecond=(previous.microsecond // 1000) * 1000
    )
    if now <= prev_ms:
        return prev_ms + timedelta(milliseconds=1)
    return now


def is_strict_int(value: Any) -> bool:
    """True only for exact int (never bool, float, or str)."""
    return type(value) is int and I64_MIN <= value <= I64_MAX


def validate_uuidv7(value: Any, field: str = "id") -> str:
    if not isinstance(value, str) or not UUIDV7_RE.fullmatch(value):
        raise ApiError(
            "invalid_uuidv7",
            f"Field '{field}' must be a canonical lowercase UUIDv7",
            status_code=400,
            details={"field": field},
        )
    return value


def validate_currency(value: Any) -> str:
    if not isinstance(value, str) or not CURRENCY_RE.fullmatch(value):
        raise ApiError(
            "invalid_currency",
            "Currency must be a 3-letter uppercase ISO-4217 code",
            status_code=400,
            details={"field": "currency"},
        )
    return value


def validate_timestamp(value: Any, field: str) -> datetime:
    if not isinstance(value, str) or not TIMESTAMP_RE.fullmatch(value):
        raise ApiError(
            "invalid_timestamp",
            f"Field '{field}' must be UTC RFC 3339 with millisecond precision (YYYY-MM-DDTHH:MM:SS.sssZ)",
            status_code=400,
            details={"field": field},
        )
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(
            "invalid_timestamp",
            f"Field '{field}' is not a valid calendar date/time",
            status_code=400,
            details={"field": field},
        ) from exc


def parse_filter_timestamp(value: str, field: str, *, end_of_day: bool = False) -> datetime:
    """Accept UTC RFC 3339 ms or YYYY-MM-DD date string for query filters."""
    if DATE_ONLY_RE.fullmatch(value):
        suffix = "T23:59:59.999Z" if end_of_day else "T00:00:00.000Z"
        return validate_timestamp(f"{value}{suffix}", field)
    return validate_timestamp(value, field)


def validate_optional_timestamp(value: Any, field: str) -> datetime | None:
    if value is None:
        return None
    return validate_timestamp(value, field)


def validate_origin(value: Any) -> str:
    if not isinstance(value, str) or not ORIGIN_RE.fullmatch(value):
        raise ApiError(
            "invalid_origin",
            "Field 'origin' does not match required origin format",
            status_code=400,
            details={"field": "origin"},
        )
    return value


def validate_agent_origin(value: Any) -> str:
    if not isinstance(value, str) or not AGENT_ORIGIN_RE.fullmatch(value):
        raise ApiError(
            "invalid_origin",
            "Agent origin must match ^agent:[a-z0-9][a-z0-9_-]{0,47}$",
            status_code=400,
            details={"field": "origin"},
        )
    return value


def validate_device_id(value: str | None) -> str:
    if not isinstance(value, str) or not DEVICE_ID_RE.fullmatch(value):
        raise ApiError(
            "invalid_device_id",
            "Header 'X-Device-Id' is required and must match ^[a-zA-Z0-9._-]{1,64}$",
            status_code=400,
            details={"header": "X-Device-Id"},
        )
    return value


def validate_name(value: Any, field: str = "name") -> str:
    if not isinstance(value, str):
        raise ApiError(
            "invalid_field",
            f"Field '{field}' must be a string",
            status_code=400,
            details={"field": field},
        )
    trimmed = value.strip()
    if not (1 <= len(trimmed) <= 120):
        raise ApiError(
            "invalid_field",
            f"Field '{field}' must have trimmed length between 1 and 120",
            status_code=400,
            details={"field": field},
        )
    return trimmed


def validate_optional_str(value: Any, field: str, max_len: int) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > max_len:
        raise ApiError(
            "invalid_field",
            f"Field '{field}' must be a string of at most {max_len} characters",
            status_code=400,
            details={"field": field},
        )
    return value


def validate_tags(value: Any) -> list[str]:
    if not isinstance(value, list):
        raise ApiError(
            "invalid_field",
            "Field 'tags' must be an array of strings",
            status_code=400,
            details={"field": "tags"},
        )
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise ApiError(
                "invalid_field",
                "Each tag must be a string",
                status_code=400,
                details={"field": "tags"},
            )
        trimmed = item.strip()
        if not (1 <= len(trimmed) <= 64):
            raise ApiError(
                "invalid_field",
                "Each tag must have trimmed length between 1 and 64",
                status_code=400,
                details={"field": "tags"},
            )
        if trimmed in seen:
            raise ApiError(
                "invalid_field",
                f"Duplicate tag '{trimmed}' is not allowed",
                status_code=400,
                details={"field": "tags"},
            )
        seen.add(trimmed)
        cleaned.append(trimmed)
    if len(cleaned) > 32:
        raise ApiError(
            "invalid_field",
            "At most 32 tags are allowed",
            status_code=400,
            details={"field": "tags"},
        )
    cleaned.sort()
    return cleaned


def validate_amount_minor(value: Any, field: str = "amount_minor") -> int:
    if not is_strict_int(value) or value <= 0:
        raise ApiError(
            "invalid_amount",
            f"Field '{field}' must be a strictly positive 64-bit integer",
            status_code=400,
            details={"field": field},
        )
    return value


def validate_opening_balance_minor(value: Any) -> int:
    if not is_strict_int(value):
        raise ApiError(
            "invalid_amount",
            "Field 'opening_balance_minor' must be a 64-bit signed integer",
            status_code=400,
            details={"field": "opening_balance_minor"},
        )
    return value


def validate_account_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ApiError("invalid_field", "Account payload must be a JSON object")
    required = {
        "id",
        "name",
        "currency",
        "opening_balance_minor",
        "opening_balance_at",
        "updated_at",
    }
    missing = required - data.keys()
    if missing:
        raise ApiError(
            "invalid_field",
            f"Missing required account fields: {sorted(missing)}",
            details={"missing": sorted(missing)},
        )
    return {
        "id": validate_uuidv7(data["id"], "id"),
        "name": validate_name(data["name"], "name"),
        "currency": validate_currency(data["currency"]),
        "opening_balance_minor": validate_opening_balance_minor(data["opening_balance_minor"]),
        "opening_balance_at": format_utc_ms(
            validate_timestamp(data["opening_balance_at"], "opening_balance_at")
        ),
        "archived_at": format_utc_ms(
            validate_optional_timestamp(data.get("archived_at"), "archived_at")
        ),
        "updated_at": format_utc_ms(validate_timestamp(data["updated_at"], "updated_at")),
        "deleted_at": format_utc_ms(
            validate_optional_timestamp(data.get("deleted_at"), "deleted_at")
        ),
    }


def validate_category_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ApiError("invalid_field", "Category payload must be a JSON object")
    required = {"id", "name", "kind", "updated_at"}
    missing = required - data.keys()
    if missing:
        raise ApiError(
            "invalid_field",
            f"Missing required category fields: {sorted(missing)}",
            details={"missing": sorted(missing)},
        )
    cat_id = validate_uuidv7(data["id"], "id")
    raw_parent = data.get("parent_id")
    parent_id = validate_uuidv7(raw_parent, "parent_id") if raw_parent is not None else None
    if parent_id == cat_id:
        raise ApiError(
            "category_self_parent",
            "Category parent_id cannot equal its own id",
            status_code=400,
            details={"category_id": cat_id},
        )
    kind = data["kind"]
    if not isinstance(kind, str) or kind not in CATEGORY_KINDS:
        raise ApiError(
            "invalid_field",
            "Field 'kind' must be one of: expense, income, both",
            details={"field": "kind"},
        )
    return {
        "id": cat_id,
        "parent_id": parent_id,
        "name": validate_name(data["name"], "name"),
        "kind": kind,
        "color": validate_optional_str(data.get("color"), "color", 32),
        "icon": validate_optional_str(data.get("icon"), "icon", 64),
        "updated_at": format_utc_ms(validate_timestamp(data["updated_at"], "updated_at")),
        "deleted_at": format_utc_ms(
            validate_optional_timestamp(data.get("deleted_at"), "deleted_at")
        ),
    }


def validate_transaction_payload(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ApiError("invalid_field", "Transaction payload must be a JSON object")
    required = {
        "id",
        "account_id",
        "type",
        "amount_minor",
        "occurred_at",
        "status",
        "origin",
        "updated_at",
    }
    missing = required - data.keys()
    if missing:
        raise ApiError(
            "invalid_field",
            f"Missing required transaction fields: {sorted(missing)}",
            details={"missing": sorted(missing)},
        )
    tx_id = validate_uuidv7(data["id"], "id")
    account_id = validate_uuidv7(data["account_id"], "account_id")
    raw_cat = data.get("category_id")
    category_id = validate_uuidv7(raw_cat, "category_id") if raw_cat is not None else None
    tx_type = data["type"]
    if not isinstance(tx_type, str) or tx_type not in TX_TYPES:
        raise ApiError(
            "invalid_field",
            "Field 'type' must be one of: expense, income, transfer_out, transfer_in",
            details={"field": "type"},
        )
    amount_minor = validate_amount_minor(data["amount_minor"], "amount_minor")
    occurred_at = format_utc_ms(validate_timestamp(data["occurred_at"], "occurred_at"))
    note = validate_optional_str(data.get("note"), "note", 2000)
    tags = validate_tags(data.get("tags", []))

    raw_tg = data.get("transfer_group_id")
    if tx_type in TRANSFER_TYPES:
        if raw_tg is None:
            raise ApiError(
                "invalid_transfer",
                "Transfer transactions require a non-null transfer_group_id",
                details={"field": "transfer_group_id"},
            )
        transfer_group_id = validate_uuidv7(raw_tg, "transfer_group_id")
        if category_id is not None:
            raise ApiError(
                "invalid_transfer",
                "Transfer transactions must have category_id = null",
                details={"field": "category_id"},
            )
    else:
        if raw_tg is not None:
            raise ApiError(
                "invalid_transfer",
                "Non-transfer transactions must have transfer_group_id = null",
                details={"field": "transfer_group_id"},
            )
        transfer_group_id = None

    status = data["status"]
    if not isinstance(status, str) or status not in TX_STATUSES:
        raise ApiError(
            "invalid_field",
            "Field 'status' must be one of: confirmed, draft",
            details={"field": "status"},
        )
    origin = validate_origin(data["origin"])
    updated_at = format_utc_ms(validate_timestamp(data["updated_at"], "updated_at"))
    deleted_at = format_utc_ms(
        validate_optional_timestamp(data.get("deleted_at"), "deleted_at")
    )
    return {
        "id": tx_id,
        "account_id": account_id,
        "category_id": category_id,
        "type": tx_type,
        "amount_minor": amount_minor,
        "occurred_at": occurred_at,
        "note": note,
        "tags": tags,
        "transfer_group_id": transfer_group_id,
        "status": status,
        "origin": origin,
        "updated_at": updated_at,
        "deleted_at": deleted_at,
    }


def check_category_kind_compatible(parent_kind: str, child_kind: str) -> None:
    """Enforce parent/child category kind compatibility."""
    if parent_kind != "both" and child_kind != parent_kind:
        raise ApiError(
            "category_kind_mismatch",
            f"Child category kind '{child_kind}' conflicts with parent kind '{parent_kind}'",
            status_code=400,
            details={"parent_kind": parent_kind, "child_kind": child_kind},
        )


def serialize_account_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "name": row["name"],
        "currency": row["currency"],
        "opening_balance_minor": int(row["opening_balance_minor"]),
        "opening_balance_at": format_utc_ms(row["opening_balance_at"]),
        "archived_at": format_utc_ms(row["archived_at"]),
        "updated_at": format_utc_ms(row["updated_at"]),
        "deleted_at": format_utc_ms(row["deleted_at"]),
    }


def serialize_category_row(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(row["id"]),
        "parent_id": str(row["parent_id"]) if row["parent_id"] is not None else None,
        "name": row["name"],
        "kind": row["kind"],
        "color": row["color"],
        "icon": row["icon"],
        "updated_at": format_utc_ms(row["updated_at"]),
        "deleted_at": format_utc_ms(row["deleted_at"]),
    }


def serialize_transaction_row(row: dict[str, Any]) -> dict[str, Any]:
    tags = sorted(row["tags"]) if row["tags"] else []
    return {
        "id": str(row["id"]),
        "account_id": str(row["account_id"]),
        "category_id": str(row["category_id"]) if row["category_id"] is not None else None,
        "type": row["type"],
        "amount_minor": int(row["amount_minor"]),
        "occurred_at": format_utc_ms(row["occurred_at"]),
        "note": row["note"],
        "tags": tags,
        "transfer_group_id": (
            str(row["transfer_group_id"]) if row["transfer_group_id"] is not None else None
        ),
        "status": row["status"],
        "origin": row["origin"],
        "updated_at": format_utc_ms(row["updated_at"]),
        "deleted_at": format_utc_ms(row["deleted_at"]),
    }
