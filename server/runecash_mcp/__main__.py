"""CLI entrypoint for runecash_mcp supporting Streamable HTTP and stdio transports."""

from __future__ import annotations

import argparse
import sys

from runecash_mcp.client import RuneCashApiClient
from runecash_mcp.config import McpConfigError, load_mcp_config
from runecash_mcp.server import build_mcp_server


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="runecash-mcp",
        description="RuneCash universal parameterized MCP server",
    )
    parser.add_argument(
        "--transport",
        choices=("streamable-http", "stdio"),
        default="streamable-http",
        help="MCP transport mode (default: streamable-http)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Validate configuration and startup /api/v1/whoami probe, then exit 0",
    )
    args = parser.parse_args(argv)

    try:
        config = load_mcp_config()
        client = RuneCashApiClient(config)
        client.verify_startup_identity()
    except McpConfigError as exc:
        sys.stderr.write(f"FATAL runecash_mcp startup error: {exc}\n")
        return 1

    if args.check_only:
        sys.stdout.write(
            f"OK origin={config.origin} permissions={config.permissions}\n"
        )
        return 0

    mcp = build_mcp_server(config, client)
    mcp.run(transport=args.transport)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
