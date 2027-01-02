"""Money Keeper local M/D/YYYY + HH:MM timestamp parsing and UTC RFC 3339 ms formatting."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from mk_to_runecash.errors import MigrationError

TIMESTAMP_RE = re.compile(
    r"^[0-9]{4}-(0[1-9]|1[0-2])-(0[1-9]|[12][0-9]|3[01])"
    r"T([01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{3}Z$"
)

_MDY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_MDY_WITH_TIME_RE = re.compile(
    r"^(\d{1,2}/\d{1,2}/\d{4})\s+(\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)$"
)
_ISO_WITH_TIME_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T\s]+(\d{1,2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)$"
)
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?(?:(Z)|([+-])(\d{2}):?(\d{2}))?$")


def load_timezone(tz_name: str | None) -> ZoneInfo:
    """Validate and return an explicit IANA ZoneInfo. Never falls back to host timezone."""
    if tz_name is None or not tz_name.strip():
        raise MigrationError(
            "Explicit IANA timezone (--tz) is required "
            "(e.g. --tz Asia/Almaty or --tz Europe/Moscow)",
            code="missing_timezone",
        )
    cleaned = tz_name.strip()
    try:
        return ZoneInfo(cleaned)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise MigrationError(
            f"Unknown IANA timezone {cleaned!r}",
            code="invalid_timezone",
        ) from exc


def is_valid_utc_ms_timestamp(value: str) -> bool:
    if not isinstance(value, str) or not TIMESTAMP_RE.match(value):
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ")
        return True
    except ValueError:
        return False


def format_utc_ms(dt: datetime) -> str:
    """Format an aware datetime as UTC RFC 3339 with fixed millisecond precision."""
    if dt.tzinfo is None:
        raise ValueError("format_utc_ms requires a timezone-aware datetime")
    utc = dt.astimezone(UTC)
    ms = utc.microsecond // 1000
    return f"{utc:%Y-%m-%dT%H:%M:%S}.{ms:03d}Z"


def now_utc_ms() -> str:
    return format_utc_ms(datetime.now(UTC))


def parse_mk_date(
    raw: object,
    *,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> date:
    """Parse Money Keeper M/D/YYYY date string (or Excel date/datetime cell)."""
    if isinstance(raw, datetime):
        return raw.date()
    if isinstance(raw, date):
        return raw
    if not isinstance(raw, str):
        raise MigrationError(
            f"Invalid date value {raw!r}; expected M/D/YYYY string",
            code="invalid_timestamp",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    text = raw.strip()
    m = _MDY_RE.match(text)
    if m:
        month, day, year = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return date(year, month, day)
        except ValueError as exc:
            raise MigrationError(
                f"Invalid calendar date {raw!r}: {exc}",
                code="invalid_timestamp",
                file_path=file_path,
                sheet=sheet,
                row=row,
            ) from exc

    m_iso = _ISO_DATE_RE.match(text)
    if m_iso:
        year, month, day = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
        try:
            return date(year, month, day)
        except ValueError as exc:
            raise MigrationError(
                f"Invalid ISO calendar date {raw!r}: {exc}",
                code="invalid_timestamp",
                file_path=file_path,
                sheet=sheet,
                row=row,
            ) from exc

    raise MigrationError(
        f"Unrecognized date format {raw!r}; expected M/D/YYYY",
        code="invalid_timestamp",
        file_path=file_path,
        sheet=sheet,
        row=row,
    )


def parse_mk_time(
    raw: object,
    *,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> tuple[time, timezone | None]:
    """Parse Money Keeper HH:MM time string (with optional explicit UTC offset)."""
    if isinstance(raw, datetime):
        explicit_tz = raw.tzinfo if isinstance(raw.tzinfo, timezone) else None
        return raw.time().replace(microsecond=0), explicit_tz
    if isinstance(raw, time):
        explicit_tz = raw.tzinfo if isinstance(raw.tzinfo, timezone) else None
        return raw.replace(microsecond=0, tzinfo=None), explicit_tz
    if not isinstance(raw, str):
        raise MigrationError(
            f"Invalid time value {raw!r}; expected HH:MM string",
            code="invalid_timestamp",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    text = raw.strip()
    m = _TIME_RE.match(text)
    if not m:
        raise MigrationError(
            f"Unrecognized time format {raw!r}; expected HH:MM",
            code="invalid_timestamp",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    hour, minute = int(m.group(1)), int(m.group(2))
    second = int(m.group(3)) if m.group(3) is not None else 0
    explicit_tz: timezone | None = None
    if m.group(4) == "Z":
        explicit_tz = UTC
    elif m.group(5) is not None:
        sign = 1 if m.group(5) == "+" else -1
        off_h, off_m = int(m.group(6)), int(m.group(7))
        if off_h > 23 or off_m > 59:
            raise MigrationError(
                f"Invalid UTC offset in time {raw!r}",
                code="invalid_timestamp",
                file_path=file_path,
                sheet=sheet,
                row=row,
            )
        explicit_tz = timezone(sign * timedelta(hours=off_h, minutes=off_m))
    try:
        return time(hour, minute, second), explicit_tz
    except ValueError as exc:
        raise MigrationError(
            f"Invalid time {raw!r}: {exc}",
            code="invalid_timestamp",
            file_path=file_path,
            sheet=sheet,
            row=row,
        ) from exc


def _resolve_local_datetime(
    naive_dt: datetime,
    tz: ZoneInfo,
    *,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> datetime:
    """Resolve a naive local wall-clock datetime in tz, rejecting DST gaps and ambiguous folds."""
    dt0 = naive_dt.replace(tzinfo=tz, fold=0)
    dt1 = naive_dt.replace(tzinfo=tz, fold=1)
    utc0 = dt0.astimezone(UTC)
    utc1 = dt1.astimezone(UTC)

    roundtrip0 = utc0.astimezone(tz).replace(tzinfo=None)
    if roundtrip0 != naive_dt:
        raise MigrationError(
            f"Non-existent local timestamp {naive_dt:%Y-%m-%d %H:%M:%S} in {tz.key} "
            "(falls inside a DST spring-forward gap)",
            code="invalid_timestamp",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    if utc0 != utc1:
        raise MigrationError(
            f"Ambiguous local timestamp {naive_dt:%Y-%m-%d %H:%M:%S} in {tz.key}: "
            f"matches both {format_utc_ms(utc0)} and {format_utc_ms(utc1)}; "
            "specify an explicit UTC offset (e.g. +06:00 or +05:00) on the cell to disambiguate",
            code="ambiguous_timestamp",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    return utc0


def parse_mk_datetime(
    date_raw: object,
    time_raw: object,
    tz: ZoneInfo,
    *,
    has_time_column: bool = True,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> datetime:
    """Convert Money Keeper local date + time into a UTC timezone-aware datetime."""
    if isinstance(date_raw, datetime) and time_raw is None:
        if has_time_column and date_raw.time() == time(0, 0):
            # A native Excel datetime at midnight carries no usable time; with a Time
            # column present and empty it must not bypass the missing-time error.
            raise MigrationError(
                "Missing time value in row with Time column; native Excel midnight "
                "datetime does not carry a usable time",
                code="invalid_timestamp",
                file_path=file_path,
                sheet=sheet,
                row=row,
            )
        if date_raw.tzinfo is not None:
            return date_raw.astimezone(UTC)
        return _resolve_local_datetime(date_raw, tz, file_path=file_path, sheet=sheet, row=row)

    if isinstance(date_raw, str):
        stripped = date_raw.strip()
        for pat in (_MDY_WITH_TIME_RE, _ISO_WITH_TIME_RE):
            m = pat.match(stripped)
            if m and (time_raw is None or (isinstance(time_raw, str) and not time_raw.strip())):
                date_raw = m.group(1)
                time_raw = m.group(2)
                break

    parsed_date = parse_mk_date(date_raw, file_path=file_path, sheet=sheet, row=row)

    explicit_tz: timezone | None = None
    if time_raw is None or (isinstance(time_raw, str) and not time_raw.strip()):
        if has_time_column:
            raise MigrationError(
                "Missing time value in row with Time column",
                code="invalid_timestamp",
                file_path=file_path,
                sheet=sheet,
                row=row,
            )
        parsed_time = time(0, 0, 0)
    else:
        parsed_time, explicit_tz = parse_mk_time(
            time_raw, file_path=file_path, sheet=sheet, row=row
        )

    naive_dt = datetime.combine(parsed_date, parsed_time)
    if explicit_tz is not None:
        return naive_dt.replace(tzinfo=explicit_tz).astimezone(UTC)
    return _resolve_local_datetime(naive_dt, tz, file_path=file_path, sheet=sheet, row=row)


def start_of_local_day_utc(local_day: date, tz: ZoneInfo) -> str:
    """Return UTC RFC 3339 ms for 00:00:00 on local_day in tz."""
    local_dt = datetime.combine(local_day, time(0, 0, 0), tzinfo=tz).replace(fold=0)
    return format_utc_ms(local_dt.astimezone(UTC))


def end_of_local_day_utc(local_day: date, tz: ZoneInfo) -> str:
    """Return UTC RFC 3339 ms for 23:59:59.999 on local_day in tz."""
    local_dt = datetime.combine(local_day, time(23, 59, 59, 999000), tzinfo=tz).replace(fold=1)
    return format_utc_ms(local_dt.astimezone(UTC))
