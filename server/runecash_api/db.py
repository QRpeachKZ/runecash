"""PostgreSQL connection pool, Alembic auto-migration, write serialization, and error translation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from psycopg import Connection
from psycopg import errors as pg_errors
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from runecash_api.errors import ApiError

_POOL: ConnectionPool[Any] | None = None
SERVER_ROOT = Path(__file__).resolve().parent.parent

# Transaction-scoped advisory lock key ensuring monotonic server_seq commit order
# and serializing concurrent LWW writers (API, Sync Push, CLI Snapshot Import).
RUNECASH_WRITE_LOCK_KEY = 7283947123


def to_sqlalchemy_url(database_url: str) -> str:
    if database_url.startswith("postgresql+psycopg://"):
        return database_url
    if database_url.startswith("postgresql://"):
        return database_url.replace("postgresql://", "postgresql+psycopg://", 1)
    if database_url.startswith("postgres://"):
        return database_url.replace("postgres://", "postgresql+psycopg://", 1)
    return database_url


def to_psycopg_url(database_url: str) -> str:
    if database_url.startswith("postgresql+psycopg://"):
        return database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    return database_url


def run_migrations(database_url: str) -> None:
    """Run `alembic upgrade head` programmatically."""
    alembic_cfg = Config(str(SERVER_ROOT / "alembic.ini"))
    alembic_cfg.set_main_option(
        "script_location", str(SERVER_ROOT / "runecash_api" / "migrations")
    )
    alembic_cfg.set_main_option("sqlalchemy.url", to_sqlalchemy_url(database_url))
    command.upgrade(alembic_cfg, "head")


def init_pool(database_url: str) -> ConnectionPool[Any]:
    global _POOL
    if _POOL is not None:
        return _POOL
    _POOL = ConnectionPool(
        conninfo=to_psycopg_url(database_url),
        min_size=2,
        max_size=16,
        kwargs={"row_factory": dict_row, "autocommit": False},
        open=True,
    )
    return _POOL


def close_pool() -> None:
    global _POOL
    if _POOL is not None:
        _POOL.close()
        _POOL = None


@contextmanager
def get_conn() -> Iterator[Connection[Any]]:
    if _POOL is None:
        raise RuntimeError("Database connection pool is not initialized")
    with _POOL.connection() as conn:
        yield conn


def acquire_write_lock(conn: Connection[Any]) -> None:
    """Serialize mutations at the outer transaction boundary so server_seq commits in order."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (RUNECASH_WRITE_LOCK_KEY,))


def get_schema_version(conn: Connection[Any]) -> str:
    row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
    if row and row["version_num"]:
        return str(row["version_num"])
    return "unknown"


def next_server_seq(conn: Connection[Any]) -> int:
    acquire_write_lock(conn)
    row = conn.execute("SELECT nextval('runecash_server_seq') AS seq").fetchone()
    assert row is not None
    return int(row["seq"])


def translate_pg_error(exc: Exception) -> ApiError | None:
    """Map PostgreSQL constraint/trigger errors into frozen RuneCash domain error codes."""
    msg = str(exc)
    for code in (
        "category_self_parent",
        "category_depth_exceeded",
        "category_has_active_children",
        "category_kind_mismatch",
        "origin_immutable",
        "invalid_transfer",
    ):
        if code in msg:
            status = 403 if code == "origin_immutable" else 400
            return ApiError(code, msg.splitlines()[0], status_code=status)

    if isinstance(exc, pg_errors.ForeignKeyViolation):
        return ApiError(
            "foreign_key_missing",
            "Referenced entity does not exist",
            status_code=400,
        )
    if isinstance(exc, pg_errors.CheckViolation):
        constraint = exc.diag.constraint_name or ""
        if "amount_minor" in constraint:
            return ApiError("invalid_amount", "amount_minor must be > 0", status_code=400)
        if "currency" in constraint:
            return ApiError("invalid_currency", "Invalid ISO-4217 currency", status_code=400)
        if "origin" in constraint:
            return ApiError("invalid_origin", "Invalid origin format", status_code=400)
        if "transfer" in constraint:
            return ApiError("invalid_transfer", "Transfer constraint violated", status_code=400)
        if "self_parent" in constraint:
            return ApiError(
                "category_self_parent", "Category cannot be its own parent", status_code=400
            )
        return ApiError("invalid_field", "Database check constraint violated", status_code=400)
    return None
