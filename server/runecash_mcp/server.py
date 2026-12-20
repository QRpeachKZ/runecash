"""FastMCP server exposing RuneCash read/write tools according to instance permissions."""

from __future__ import annotations

import hmac
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from runecash_mcp.client import RuneCashApiClient
from runecash_mcp.config import McpConfig, McpConfigError


class _McpBearerAuthMiddleware:
    """Pure ASGI constant-time Bearer token guard for Streamable HTTP MCP routes.

    Protects `/mcp` and all non-`/health` HTTP routes without buffering SSE streams.
    `/health` stays accessible on loopback for local container healthchecks.
    """

    def __init__(self, app: ASGIApp, expected_token: str) -> None:
        self._app = app
        self._expected_bytes = expected_token.encode("utf-8")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path") == "/health":
            await self._app(scope, receive, send)
            return

        auth_value: bytes | None = None
        for name, value in scope.get("headers", ()):
            if name.lower() == b"authorization":
                auth_value = value
                break

        authorized = False
        if auth_value is not None and auth_value.startswith(b"Bearer "):
            candidate = auth_value[len(b"Bearer ") :].strip()
            if candidate and hmac.compare_digest(candidate, self._expected_bytes):
                authorized = True

        if not authorized:
            resp = JSONResponse(
                status_code=401,
                content={
                    "error": {
                        "code": "unauthorized",
                        "message": "Missing or invalid MCP bearer token",
                    }
                },
                headers={"WWW-Authenticate": "Bearer"},
            )
            await resp(scope, receive, send)
            return

        await self._app(scope, receive, send)


def build_streamable_http_app(config: McpConfig, client: RuneCashApiClient) -> ASGIApp:
    """Build the Streamable HTTP ASGI app, always failing closed without a bearer token."""
    if not config.auth_token:
        raise McpConfigError(
            "RUNECASH_MCP_AUTH_TOKEN is required for streamable-http transport"
        )
    mcp = build_mcp_server(config, client)
    app: ASGIApp = mcp.streamable_http_app()
    return _McpBearerAuthMiddleware(app, config.auth_token)


def build_mcp_server(config: McpConfig, client: RuneCashApiClient) -> FastMCP:
    """Create a FastMCP instance bound to `config.origin` and `config.permissions`.

    When `config.permissions == "read_only"`, write tools are NEVER registered.
    Write tools NEVER expose `origin` or `actor` parameters; the API derives them
    strictly from the authenticated bearer token.
    """
    mcp = FastMCP(
        name=f"runecash-mcp ({config.origin})",
        instructions=(
            f"RuneCash MCP server for {config.origin} (permissions={config.permissions}). "
            "Never perform manual arithmetic on amounts or sum across currencies; "
            "always use get_accounts and get_summary for balances and totals."
        ),
        host=config.host,
        port=config.port,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"],
        ),
    )

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "origin": config.origin,
                "permissions": config.permissions,
            }
        )

    # --- Read tools (always registered) ---

    @mcp.tool()
    async def get_accounts(include_archived: bool = True) -> dict[str, Any]:
        """List active accounts with native currency, SQL-computed confirmed balance, and draft delta."""
        return await client.request(
            "GET",
            "/api/v1/accounts",
            params={"include_archived": str(include_archived).lower()},
        )

    @mcp.tool()
    async def list_categories() -> dict[str, Any]:
        """Return the full active 2-level category tree (root categories and their children)."""
        return await client.request("GET", "/api/v1/categories")

    @mcp.tool()
    async def list_transactions(
        from_date: str | None = None,
        to_date: str | None = None,
        account_id: str | None = None,
        category_id: str | None = None,
        parent_category_id: str | None = None,
        status: Literal["confirmed", "draft"] | None = None,
        tag: str | None = None,
        q: str | None = None,
        origin: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict[str, Any]:
        """Search active transactions (up to 100 per page). Supports exact origin or 'agent:' prefix."""
        return await client.request(
            "GET",
            "/api/v1/transactions",
            params={
                "from": from_date,
                "to": to_date,
                "account_id": account_id,
                "category_id": category_id,
                "parent_category_id": parent_category_id,
                "status": status,
                "tag": tag,
                "q": q,
                "origin": origin,
                "limit": limit,
                "offset": offset,
            },
        )

    @mcp.tool()
    async def get_summary(
        from_date: str | None = None,
        to_date: str | None = None,
        group_by: Literal[
            "parent_category", "category", "account", "day", "month"
        ] = "parent_category",
        account_id: str | None = None,
        status: Literal["confirmed", "draft"] = "confirmed",
        origin: str | None = None,
    ) -> dict[str, Any]:
        """Return deterministic per-currency SQL aggregates (never sums across currencies)."""
        return await client.request(
            "GET",
            "/api/v1/analytics/summary",
            params={
                "from": from_date,
                "to": to_date,
                "group_by": group_by,
                "account_id": account_id,
                "status": status,
                "origin": origin,
            },
        )

    # --- Write tools (registered ONLY in read_write mode) ---

    if config.permissions == "read_write":

        @mcp.tool()
        async def add_transaction(
            idempotency_key: str,
            account_id: str,
            type: Literal["expense", "income"],
            amount_minor: int,
            occurred_at: str,
            category_id: str | None = None,
            note: str | None = None,
            tags: list[str] | None = None,
            status: Literal["confirmed", "draft"] = "confirmed",
        ) -> dict[str, Any]:
            """Create an expense or income transaction (confirmed by default; draft only when explicit).

            Requires a caller-supplied UUIDv7 idempotency_key. Origin is bound server-side to the MCP token.
            """
            payload: dict[str, Any] = {
                "idempotency_key": idempotency_key,
                "account_id": account_id,
                "category_id": category_id,
                "type": type,
                "amount_minor": amount_minor,
                "occurred_at": occurred_at,
                "note": note,
                "tags": tags if tags is not None else [],
                "status": status,
            }
            return await client.request("POST", "/api/v1/transactions", json_body=payload)

        @mcp.tool()
        async def add_transfer(
            idempotency_key: str,
            from_account_id: str,
            to_account_id: str,
            from_amount_minor: int,
            occurred_at: str,
            to_amount_minor: int | None = None,
            note: str | None = None,
            tags: list[str] | None = None,
            status: Literal["confirmed", "draft"] = "confirmed",
        ) -> dict[str, Any]:
            """Atomically create a linked transfer_out + transfer_in pair (supports cross-currency).

            Requires a caller-supplied UUIDv7 idempotency_key. Origin is bound server-side to the MCP token.
            """
            payload: dict[str, Any] = {
                "idempotency_key": idempotency_key,
                "from_account_id": from_account_id,
                "to_account_id": to_account_id,
                "from_amount_minor": from_amount_minor,
                "occurred_at": occurred_at,
                "note": note,
                "tags": tags if tags is not None else [],
                "status": status,
            }
            if to_amount_minor is not None:
                payload["to_amount_minor"] = to_amount_minor
            return await client.request("POST", "/api/v1/transfers", json_body=payload)

        @mcp.tool()
        async def update_transaction(
            transaction_id: str,
            account_id: str | None = None,
            category_id: str | None = None,
            clear_category: bool = False,
            type: Literal["expense", "income", "transfer_out", "transfer_in"] | None = None,
            amount_minor: int | None = None,
            occurred_at: str | None = None,
            note: str | None = None,
            clear_note: bool = False,
            tags: list[str] | None = None,
            status: Literal["confirmed", "draft"] | None = None,
        ) -> dict[str, Any]:
            """Update mutable fields of an existing transaction or toggle draft <-> confirmed status."""
            payload: dict[str, Any] = {}
            if account_id is not None:
                payload["account_id"] = account_id
            if clear_category:
                payload["category_id"] = None
            elif category_id is not None:
                payload["category_id"] = category_id
            if type is not None:
                payload["type"] = type
            if amount_minor is not None:
                payload["amount_minor"] = amount_minor
            if occurred_at is not None:
                payload["occurred_at"] = occurred_at
            if clear_note:
                payload["note"] = None
            elif note is not None:
                payload["note"] = note
            if tags is not None:
                payload["tags"] = tags
            if status is not None:
                payload["status"] = status
            return await client.request(
                "PATCH", f"/api/v1/transactions/{transaction_id}", json_body=payload
            )

        @mcp.tool()
        async def delete_transaction(transaction_id: str) -> dict[str, Any]:
            """Soft-delete a single transaction by UUIDv7 (preserves tombstone and audit_log)."""
            return await client.request("DELETE", f"/api/v1/transactions/{transaction_id}")

    return mcp
