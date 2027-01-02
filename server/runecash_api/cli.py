"""Local-only CLI for RuneCash snapshot export/import (never exposed over HTTP)."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from runecash_api.db import run_migrations, to_psycopg_url
from runecash_api.errors import ApiError
from runecash_api.snapshot import export_snapshot, import_snapshot


def _get_db_url(cli_url: str | None) -> str:
    url = (cli_url or os.environ.get("RUNECASH_DATABASE_URL", "")).strip()
    if not url:
        raise RuntimeError("RUNECASH_DATABASE_URL (or --database-url) is required")
    return url


def _cmd_export(args: argparse.Namespace) -> int:
    db_url = _get_db_url(args.database_url)
    try:
        with psycopg.connect(to_psycopg_url(db_url), row_factory=dict_row) as conn:
            snap = export_snapshot(conn, include_deleted=not args.exclude_deleted)
    except ApiError as err:
        sys.stderr.write(json.dumps(err.to_envelope(), ensure_ascii=False) + "\n")
        return 1
    encoded = json.dumps(snap, ensure_ascii=False, indent=2) + "\n"
    if args.output == "-":
        sys.stdout.write(encoded)
    else:
        Path(args.output).write_text(encoded, encoding="utf-8")
    return 0


def _cmd_import(args: argparse.Namespace) -> int:
    db_url = _get_db_url(args.database_url)
    if args.migrate:
        run_migrations(db_url)

    raw_text = (
        sys.stdin.read()
        if args.input == "-"
        else Path(args.input).read_text(encoding="utf-8")
    )
    try:
        payload = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        err = ApiError("invalid_json", f"Snapshot is not valid JSON: {exc}")
        sys.stderr.write(json.dumps(err.to_envelope(), ensure_ascii=False) + "\n")
        return 1

    try:
        with psycopg.connect(to_psycopg_url(db_url), row_factory=dict_row) as conn:
            summary = import_snapshot(conn, payload)
    except ApiError as err:
        sys.stderr.write(json.dumps(err.to_envelope(), ensure_ascii=False) + "\n")
        return 1

    sys.stdout.write(json.dumps(summary, ensure_ascii=False) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="runecash-cli", description="RuneCash server CLI")
    parser.add_argument("--database-url", default=None, help="PostgreSQL connection URL")
    sub = parser.add_subparsers(dest="command", required=True)

    snap_parser = sub.add_parser("snapshot", help="Export or import canonical runecash_snapshot.json")
    snap_sub = snap_parser.add_subparsers(dest="snapshot_cmd", required=True)

    exp = snap_sub.add_parser("export", help="Export deterministic snapshot JSON")
    exp.add_argument("--output", "-o", default="-", help="Output file path or '-' for stdout")
    exp.add_argument(
        "--exclude-deleted",
        action="store_true",
        help="Omit soft-deleted tombstones from the exported snapshot",
    )
    exp.set_defaults(func=_cmd_export)

    imp = snap_sub.add_parser("import", help="Validate and import snapshot atomically")
    imp.add_argument("--input", "-i", required=True, help="Input snapshot file path or '-' for stdin")
    imp.add_argument(
        "--migrate",
        action="store_true",
        help="Run Alembic migrations before importing",
    )
    imp.set_defaults(func=_cmd_import)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
