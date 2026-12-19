"""FastAPI bearer-token authentication and scope/permission enforcement."""

from __future__ import annotations

from fastapi import Header

from runecash_api.config import TokenRecord, get_settings
from runecash_api.domain import validate_device_id
from runecash_api.errors import ApiError


def _extract_bearer(authorization: str | None) -> TokenRecord:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(
            "unauthorized",
            "Missing or malformed Authorization Bearer token",
            status_code=401,
        )
    token = authorization[len("Bearer ") :].strip()
    if not token:
        raise ApiError(
            "unauthorized",
            "Missing Authorization Bearer token",
            status_code=401,
        )
    record = get_settings().token_registry.lookup(token)
    if record is None:
        raise ApiError(
            "unauthorized",
            "Invalid bearer token",
            status_code=401,
        )
    return record


def require_sync_auth(
    authorization: str | None = Header(default=None),
    x_device_id: str | None = Header(default=None, alias="X-Device-Id"),
) -> tuple[TokenRecord, str]:
    record = _extract_bearer(authorization)
    if record.scope != "sync":
        raise ApiError(
            "forbidden",
            "Sync endpoints require the mobile sync token",
            status_code=403,
        )
    device_id = validate_device_id(x_device_id)
    return record, device_id


def require_agent_read(
    authorization: str | None = Header(default=None),
) -> TokenRecord:
    record = _extract_bearer(authorization)
    if record.scope != "agent":
        raise ApiError(
            "forbidden",
            "Agent endpoints require an agent bearer token",
            status_code=403,
        )
    return record


def require_agent_write(
    authorization: str | None = Header(default=None),
) -> TokenRecord:
    record = require_agent_read(authorization)
    if record.permissions != "read_write":
        raise ApiError(
            "insufficient_permissions",
            f"Token for '{record.origin}' has read_only permissions",
            status_code=403,
        )
    return record
