"""Fail-fast configuration for a parameterized runecash_mcp instance."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlparse

AGENT_ORIGIN_RE = re.compile(r"^agent:[a-z0-9][a-z0-9_-]{0,47}$")
Permissions = Literal["read_only", "read_write"]


class McpConfigError(RuntimeError):
    """Raised on missing, invalid, or mismatched MCP startup configuration."""


@dataclass(frozen=True, slots=True)
class McpConfig:
    origin: str
    api_token: str
    api_url: str
    permissions: Permissions
    host: str = "0.0.0.0"
    port: int = 8090
    auth_token: str | None = None


def load_mcp_config(*, require_auth_token: bool = False) -> McpConfig:
    origin = os.environ.get("RUNECASH_MCP_ORIGIN", "").strip()
    if not origin or not AGENT_ORIGIN_RE.fullmatch(origin):
        raise McpConfigError(
            f"Invalid or missing RUNECASH_MCP_ORIGIN={origin!r}: "
            "must match ^agent:[a-z0-9][a-z0-9_-]{0,47}$"
        )

    api_token = os.environ.get("RUNECASH_API_TOKEN", "").strip()
    if not api_token:
        raise McpConfigError("Missing required environment variable RUNECASH_API_TOKEN")

    api_url = os.environ.get("RUNECASH_API_URL", "").strip().rstrip("/")
    parsed = urlparse(api_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise McpConfigError(
            f"Invalid or missing RUNECASH_API_URL={api_url!r}: must be an http(s) URL"
        )

    permissions = os.environ.get("RUNECASH_MCP_PERMISSIONS", "").strip()
    if permissions not in ("read_only", "read_write"):
        raise McpConfigError(
            f"Invalid or missing RUNECASH_MCP_PERMISSIONS={permissions!r}: "
            "must be 'read_only' or 'read_write'"
        )

    host = os.environ.get("RUNECASH_MCP_HOST", "0.0.0.0").strip() or "0.0.0.0"
    raw_port = os.environ.get("RUNECASH_MCP_PORT", "8090").strip() or "8090"
    try:
        port = int(raw_port)
        if not (1 <= port <= 65535):
            raise ValueError
    except ValueError as exc:
        raise McpConfigError(
            f"Invalid RUNECASH_MCP_PORT={raw_port!r}: must be an integer 1..65535"
        ) from exc

    raw_auth = os.environ.get("RUNECASH_MCP_AUTH_TOKEN")
    auth_token: str | None = None
    if raw_auth is not None and raw_auth != "":
        stripped = raw_auth.strip()
        if not stripped:
            raise McpConfigError(
                "RUNECASH_MCP_AUTH_TOKEN cannot be whitespace-only when set"
            )
        auth_token = stripped

    if require_auth_token and not auth_token:
        raise McpConfigError(
            "RUNECASH_MCP_AUTH_TOKEN is required for streamable-http transport"
        )

    return McpConfig(
        origin=origin,
        api_token=api_token,
        api_url=api_url,
        permissions=permissions,
        host=host,
        port=port,
        auth_token=auth_token,
    )
