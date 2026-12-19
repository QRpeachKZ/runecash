"""CLI entry point for `mk-to-runecash`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mk_to_runecash.category_map import extract_category_draft
from mk_to_runecash.converter import convert_workbooks, write_json_atomic
from mk_to_runecash.errors import MigrationError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mk-to-runecash",
        description=(
            "Convert MISA Money Keeper .xlsx exports to canonical runecash_snapshot.json v1"
        ),
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_extract = sub.add_parser(
        "extract-categories",
        help="Scan .xlsx exports and generate an editable 2-level category map draft JSON",
    )
    p_extract.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="One or more Money Keeper .xlsx export files",
    )
    p_extract.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output path for the draft category_map.json",
    )

    p_convert = sub.add_parser(
        "convert",
        help="Convert Money Keeper .xlsx exports into verified runecash_snapshot.json v1",
    )
    p_convert.add_argument(
        "inputs",
        nargs="+",
        type=Path,
        help="One or more Money Keeper .xlsx export files",
    )
    p_convert.add_argument(
        "--map",
        dest="category_map",
        required=True,
        type=Path,
        help="Path to user-approved category_map.json",
    )
    p_convert.add_argument(
        "--tz",
        required=True,
        help="Explicit IANA timezone for Money Keeper local timestamps (e.g. Asia/Almaty)",
    )
    p_convert.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output path for canonical runecash_snapshot.json",
    )
    p_convert.add_argument(
        "--exported-at",
        default=None,
        help="Optional UTC RFC 3339 ms timestamp override for exported_at/updated_at",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "extract-categories":
            draft = extract_category_draft(args.inputs)
            write_json_atomic(draft, args.out)
            print(f"Extracted {len(draft['mappings'])} unique category pairs -> {args.out}")
            return 0

        if args.command == "convert":
            result = convert_workbooks(
                args.inputs,
                category_map_path=args.category_map,
                tz_name=args.tz,
                exported_at=args.exported_at,
            )
            write_json_atomic(result.snapshot, args.out)
            print(
                f"Converted {result.accounts_count} accounts, "
                f"{result.categories_count} categories, "
                f"{result.transactions_count} transactions "
                f"(deduplicated {result.deduplicated_rows_count} overlapping rows) -> {args.out}"
            )
            return 0

        parser.error(f"Unknown command: {args.command}")
        return 2
    except MigrationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
