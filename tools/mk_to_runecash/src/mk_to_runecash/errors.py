"""Structured error types for Money Keeper migration."""

from __future__ import annotations

from pathlib import Path


class MigrationError(Exception):
    """Raised when parsing, reconciling, mapping, or validating migration data fails."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "migration_error",
        file_path: Path | str | None = None,
        sheet: str | None = None,
        row: int | None = None,
    ) -> None:
        self.code = code
        self.file_path = str(file_path) if file_path is not None else None
        self.sheet = sheet
        self.row = row
        self.detail = message

        parts: list[str] = [f"[{code}]"]
        if self.file_path is not None:
            parts.append(f"file={Path(self.file_path).name}")
        if self.sheet is not None:
            parts.append(f"sheet={self.sheet!r}")
        if self.row is not None:
            parts.append(f"row={self.row}")
        prefix = " ".join(parts)
        super().__init__(f"{prefix}: {message}")
