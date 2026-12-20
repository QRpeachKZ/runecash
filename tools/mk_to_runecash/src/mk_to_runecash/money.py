"""Exact Decimal monetary parsing and integer minor-unit conversions.

Floating-point types are strictly forbidden for parsing, storage, or arithmetic.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_EVEN, Decimal, InvalidOperation
from pathlib import Path

from mk_to_runecash.errors import MigrationError

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

# ISO-4217 minor unit exponents that differ from the standard 2 decimal places.
ISO_4217_MINOR_UNITS: dict[str, int] = {
    # 0 minor units
    "BIF": 0,
    "CLP": 0,
    "DJF": 0,
    "GNF": 0,
    "ISK": 0,
    "JPY": 0,
    "KMF": 0,
    "KRW": 0,
    "PYG": 0,
    "RWF": 0,
    "UGX": 0,
    "UYI": 0,
    "VND": 0,
    "VUV": 0,
    "XAF": 0,
    "XOF": 0,
    "XPF": 0,
    # 3 minor units
    "BHD": 3,
    "IQD": 3,
    "JOD": 3,
    "KWD": 3,
    "LYD": 3,
    "OMR": 3,
    "TND": 3,
    # 4 minor units
    "CLF": 4,
    "UYW": 4,
}

I64_MIN = -(1 << 63)
I64_MAX = (1 << 63) - 1

_CURRENCY_SYMBOLS_RE = re.compile(r"[\$€£¥₽₫₸₴₺₹₩₪฿₱]")
_WHITESPACE_SEP_RE = re.compile(r"[\s\u00a0\u202f'_]+")
_DECIMAL_NUMBER_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_COMMA_GROUPING_RE = re.compile(r"^[+-]?[1-9]\d{0,2}(?:,\d{3})+$")
_DOT_GROUPING_RE = re.compile(r"^[+-]?[1-9]\d{0,2}(?:\.\d{3})+$")
_PLAIN_INT_RE = re.compile(r"^[+-]?\d+$")


def minor_units_for(currency: str) -> int:
    """Return the ISO-4217 minor-unit exponent for a validated 3-letter currency code."""
    return ISO_4217_MINOR_UNITS.get(currency, 2)


def validate_currency(
    raw: str,
    *,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> str:
    code = raw.strip().upper()
    if not CURRENCY_RE.match(code):
        raise MigrationError(
            f"Invalid ISO-4217 currency code {raw!r}; expected 3 uppercase ASCII letters",
            code="invalid_currency",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    return code


def parse_decimal_amount(
    raw: str | int | Decimal,
    *,
    currency: str | None = None,
    from_excel_numeric_xml: bool = False,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> Decimal:
    """Parse a raw string, int, or Decimal into an exact Decimal. Never accepts float."""
    if isinstance(raw, bool):
        raise MigrationError(
            f"Boolean value {raw!r} is not a valid monetary amount",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    if isinstance(raw, float):
        raise MigrationError(
            f"Floating-point value {raw!r} is strictly forbidden for monetary amounts",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    if isinstance(raw, Decimal):
        if not raw.is_finite():
            raise MigrationError(
                f"Non-finite Decimal {raw!r} is not a valid monetary amount",
                code="invalid_amount",
                file_path=file_path,
                sheet=sheet,
                row=row,
            )
        return raw
    if isinstance(raw, int):
        return Decimal(raw)
    if not isinstance(raw, str):
        raise MigrationError(
            f"Unsupported monetary value type {type(raw).__name__}: {raw!r}",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    text = raw.strip()
    if not text:
        raise MigrationError(
            "Empty monetary amount",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    # Support accounting-style negative parentheses e.g. "(1,250.50)".
    negative_parens = text.startswith("(") and text.endswith(")")
    if negative_parens:
        text = text[1:-1].strip()

    # Strip known currency code suffix/prefix if matching the sheet currency.
    if currency:
        text = re.sub(rf"(?i)^(?:{re.escape(currency)})\s*", "", text)
        text = re.sub(rf"(?i)\s*(?:{re.escape(currency)})$", "", text)

    text = _CURRENCY_SYMBOLS_RE.sub("", text)
    text = text.replace("\u2212", "-")  # Unicode minus sign
    text = _WHITESPACE_SEP_RE.sub("", text)

    if not text:
        raise MigrationError(
            f"No numeric digits found in amount {raw!r}",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    normalized = _normalize_separators(
        text,
        raw=raw,
        currency=currency,
        from_excel_numeric_xml=from_excel_numeric_xml,
        file_path=file_path,
        sheet=sheet,
        row=row,
    )
    if negative_parens:
        if normalized.startswith("-"):
            raise MigrationError(
                f"Ambiguous double negative in amount {raw!r}",
                code="invalid_amount",
                file_path=file_path,
                sheet=sheet,
                row=row,
            )
        normalized = f"-{normalized.lstrip('+')}"

    if not _DECIMAL_NUMBER_RE.match(normalized):
        raise MigrationError(
            f"Malformed monetary amount {raw!r}",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    try:
        dec = Decimal(normalized)
    except InvalidOperation as exc:
        raise MigrationError(
            f"Invalid decimal amount {raw!r}: {exc}",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        ) from exc

    if not dec.is_finite():
        raise MigrationError(
            f"Non-finite amount {raw!r}",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    return dec


def _normalize_separators(
    text: str,
    *,
    raw: str,
    currency: str | None = None,
    from_excel_numeric_xml: bool = False,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> str:
    """Normalize thousand/decimal separators without silently rescaling ambiguous amounts."""
    if from_excel_numeric_xml or "e" in text or "E" in text:
        return text

    has_comma = "," in text
    has_dot = "." in text

    if has_comma and has_dot:
        if text.rfind(",") > text.rfind("."):
            # European/VN style: 1.234,56 -> 1234.56; validate dot grouping first.
            int_part = text[: text.rfind(",")]
            if not (_DOT_GROUPING_RE.match(int_part) or _PLAIN_INT_RE.match(int_part)):
                raise MigrationError(
                    f"Malformed thousands grouping in amount {raw!r}",
                    code="invalid_amount",
                    file_path=file_path,
                    sheet=sheet,
                    row=row,
                )
            return text.replace(".", "").replace(",", ".")
        # US/MISA style: 1,234.56 -> 1234.56; validate comma grouping first.
        int_part = text[: text.rfind(".")]
        if not (_COMMA_GROUPING_RE.match(int_part) or _PLAIN_INT_RE.match(int_part)):
            raise MigrationError(
                f"Malformed thousands grouping in amount {raw!r}",
                code="invalid_amount",
                file_path=file_path,
                sheet=sheet,
                row=row,
            )
        return text.replace(",", "")

    if has_comma:
        if text.count(",") > 1:
            if not _COMMA_GROUPING_RE.match(text):
                raise MigrationError(
                    f"Malformed thousands grouping in amount {raw!r}",
                    code="invalid_amount",
                    file_path=file_path,
                    sheet=sheet,
                    row=row,
                )
            return text.replace(",", "")
        int_part, frac = text.split(",", 1)
        int_digits = int_part.lstrip("+-")
        looks_like_thousands = (
            1 <= len(int_digits) <= 3
            and int_digits.isdigit()
            and not int_digits.startswith("0")
            and len(frac) == 3
            and frac.isdigit()
        )
        if looks_like_thousands:
            if currency is not None and minor_units_for(currency) >= 3:
                raise MigrationError(
                    f"Ambiguous comma separator in {currency} amount {raw!r}: "
                    "cannot distinguish thousands grouping from 3-decimal fractional part; "
                    "use '.' for decimals or include explicit decimal digits",
                    code="invalid_amount",
                    file_path=file_path,
                    sheet=sheet,
                    row=row,
                )
            return text.replace(",", "")
        return text.replace(",", ".")

    if has_dot:
        if text.count(".") > 1:
            # Multiple dots are thousands separators (e.g. 1.000.000); validate grouping.
            if not _DOT_GROUPING_RE.match(text):
                raise MigrationError(
                    f"Malformed thousands grouping in amount {raw!r}",
                    code="invalid_amount",
                    file_path=file_path,
                    sheet=sheet,
                    row=row,
                )
            return text.replace(".", "")
        if _DOT_GROUPING_RE.match(text) and (currency is None or minor_units_for(currency) < 3):
            raise MigrationError(
                f"Ambiguous dot separator in {currency or 'monetary'} amount {raw!r}: "
                "cannot distinguish thousands grouping from 3-decimal fractional part; "
                "remove the thousands separator or include explicit decimals",
                code="invalid_amount",
                file_path=file_path,
                sheet=sheet,
                row=row,
            )

    return text


_EXCEL_XML_NOISE_TOLERANCE = Decimal("1e-9")


def decimal_to_minor(
    amount: Decimal,
    currency: str,
    *,
    allow_zero: bool = True,
    allow_negative: bool = True,
    from_excel_numeric_xml: bool = False,
    file_path: Path | str | None = None,
    sheet: str | None = None,
    row: int | None = None,
) -> int:
    """Convert an exact Decimal amount into an exact 64-bit integer in minor units."""
    exponent = minor_units_for(currency)
    scale = Decimal(10) ** exponent
    scaled = amount * scale
    nearest = scaled.to_integral_value(rounding=ROUND_HALF_EVEN)

    # Excel/openpyxl stores numeric XML cells as IEEE-754 text (e.g. 80.09999999999999).
    # Recover sub-nanocent XML noise only; reject any real excess fractional precision.
    if scaled != nearest and not (
        from_excel_numeric_xml and abs(scaled - nearest) <= _EXCEL_XML_NOISE_TOLERANCE
    ):
        raise MigrationError(
            f"Amount {amount} has more fractional precision than {currency} allows "
            f"({exponent} minor-unit decimals)",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    minor = int(nearest)

    if not allow_zero and minor == 0:
        raise MigrationError(
            "Transaction amount_minor must be strictly positive (> 0), got 0",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    if not allow_negative and minor < 0:
        raise MigrationError(
            f"Monetary amount must not be negative, got {amount}",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )
    if minor < I64_MIN or minor > I64_MAX:
        raise MigrationError(
            f"Amount {minor} minor units exceeds signed 64-bit integer range",
            code="invalid_amount",
            file_path=file_path,
            sheet=sheet,
            row=row,
        )

    return minor
