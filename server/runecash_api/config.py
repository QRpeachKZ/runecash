"""Fail-fast configuration and immutable token registry for runecash_api."""

from __future__ import annotations

import hmac
import json
import os
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

from runecash_api.domain import AGENT_ORIGIN_RE

Scope = Literal["sync", "agent"]
Permissions = Literal["read_only", "read_write"]


@dataclass(frozen=True, slots=True)
class TokenRecord:
    token: str
    origin: str
    permissions: Permissions
    scope: Scope


class TokenRegistry:
    """In-memory immutable token registry verified with constant-time comparison."""

    def __init__(self, records: tuple[TokenRecord, ...]) -> None:
        self._records = records

    def lookup(self, candidate: str) -> TokenRecord | None:
        matched: TokenRecord | None = None
        for rec in self._records:
            if hmac.compare_digest(candidate.encode("utf-8"), rec.token.encode("utf-8")):
                matched = rec
        return matched


@dataclass(frozen=True, slots=True)
class Settings:
    database_url: str
    mobile_token: str
    token_registry: TokenRegistry
    auto_migrate: bool = True


def _parse_agent_tokens(raw_json: str, mobile_token: str) -> list[TokenRecord]:
    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"RUNECASH_AGENT_TOKENS_JSON is not valid JSON: {exc}") from exc

    if not isinstance(parsed, dict):
        raise RuntimeError("RUNECASH_AGENT_TOKENS_JSON must be a JSON object mapping token -> config")

    records: list[TokenRecord] = []
    for token, meta in parsed.items():
        if not isinstance(token, str) or not token.strip():
            raise RuntimeError("Agent token keys in RUNECASH_AGENT_TOKENS_JSON must be non-empty strings")
        if hmac.compare_digest(token.encode("utf-8"), mobile_token.encode("utf-8")):
            raise RuntimeError("Agent token must not collide with RUNECASH_MOBILE_TOKEN")
        if not isinstance(meta, dict):
            raise RuntimeError("Each agent token value must be an object with 'origin' and 'permissions'")
        origin = meta.get("origin")
        permissions = meta.get("permissions")
        if not isinstance(origin, str) or not AGENT_ORIGIN_RE.fullmatch(origin):
            raise RuntimeError(
                f"Invalid agent origin '{origin}': must match ^agent:[a-z0-9][a-z0-9_-]{{0,47}}$"
            )
        if permissions not in ("read_only", "read_write"):
            raise RuntimeError(
                f"Invalid agent permissions '{permissions}': must be 'read_only' or 'read_write'"
            )
        records.append(
            TokenRecord(
                token=token,
                origin=origin,
                permissions=permissions,
                scope="agent",
            )
        )
    return records


def load_settings() -> Settings:
    database_url = os.environ.get("RUNECASH_DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("RUNECASH_DATABASE_URL environment variable is required")

    mobile_token = os.environ.get("RUNECASH_MOBILE_TOKEN", "").strip()
    if not mobile_token:
        raise RuntimeError("RUNECASH_MOBILE_TOKEN environment variable is required")

    agent_tokens_raw = os.environ.get("RUNECASH_AGENT_TOKENS_JSON", "").strip()
    if not agent_tokens_raw:
        raise RuntimeError("RUNECASH_AGENT_TOKENS_JSON environment variable is required")

    records: list[TokenRecord] = [
        TokenRecord(
            token=mobile_token,
            origin="mobile",
            permissions="read_write",
            scope="sync",
        )
    ]
    records.extend(_parse_agent_tokens(agent_tokens_raw, mobile_token))

    auto_migrate = os.environ.get("RUNECASH_AUTO_MIGRATE", "true").lower() not in (
        "0",
        "false",
        "no",
    )
    return Settings(
        database_url=database_url,
        mobile_token=mobile_token,
        token_registry=TokenRegistry(tuple(records)),
        auto_migrate=auto_migrate,
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
