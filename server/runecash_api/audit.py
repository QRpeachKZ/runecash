"""Append-only audit_log writer."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from psycopg import Connection
from psycopg.types.json import Jsonb

from runecash_api.domain import generate_uuidv7, now_utc_ms


def write_audit_log(
    conn: Connection[Any],
    *,
    entity_type: str,
    entity_id: str,
    action: str,
    actor: str,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    metadata: dict[str, Any] | None = None,
    created_at: datetime | None = None,
) -> str:
    """Append an immutable entry to audit_log inside the current transaction."""
    audit_id = generate_uuidv7()
    ts = created_at or now_utc_ms()
    conn.execute(
        """
        INSERT INTO audit_log (
            id, entity_type, entity_id, action, actor, before, after, metadata, created_at
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            audit_id,
            entity_type,
            entity_id,
            action,
            actor,
            Jsonb(before) if before is not None else None,
            Jsonb(after) if after is not None else None,
            Jsonb(metadata) if metadata is not None else None,
            ts,
        ),
    )
    return audit_id
