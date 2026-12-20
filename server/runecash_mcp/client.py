"""HTTP client for runecash_api with fail-fast startup identity verification."""

from __future__ import annotations

from typing import Any

import httpx

from runecash_mcp.config import McpConfig, McpConfigError


class ApiClientError(RuntimeError):
    """Structured error raised when runecash_api rejects a request."""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(f"[{status_code} {code}] {message}")
        self.status_code = status_code
        self.code = code
        self.message = message


class RuneCashApiClient:
    """Thin authenticated client speaking exclusively to runecash_api."""

    def __init__(self, config: McpConfig, *, timeout: float = 15.0) -> None:
        self.config = config
        self._timeout = timeout
        self._headers = {
            "Authorization": f"Bearer {config.api_token}",
            "Accept": "application/json",
        }

    def verify_startup_identity(self) -> dict[str, Any]:
        """Synchronously probe /api/v1/whoami and fail fast on any mismatch."""
        url = f"{self.config.api_url}/api/v1/whoami"
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.get(url, headers=self._headers)
        except httpx.HTTPError as exc:
            raise McpConfigError(
                f"Failed to probe runecash_api at {url}: {exc}"
            ) from exc

        if resp.status_code != 200:
            raise McpConfigError(
                f"Startup probe {url} rejected token with HTTP {resp.status_code}: {resp.text}"
            )

        data = resp.json()
        if data.get("scope") != "agent":
            raise McpConfigError(
                f"Startup probe returned non-agent scope={data.get('scope')!r}"
            )
        if data.get("origin") != self.config.origin:
            raise McpConfigError(
                f"Origin mismatch: RUNECASH_MCP_ORIGIN={self.config.origin!r} "
                f"does not match API token origin={data.get('origin')!r}"
            )
        if data.get("permissions") != self.config.permissions:
            raise McpConfigError(
                f"Permissions mismatch: RUNECASH_MCP_PERMISSIONS={self.config.permissions!r} "
                f"does not match API token permissions={data.get('permissions')!r}"
            )
        return data

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        clean_params = (
            {k: v for k, v in params.items() if v is not None} if params else None
        )
        url = f"{self.config.api_url}{path}"
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            resp = await client.request(
                method,
                url,
                headers=self._headers,
                params=clean_params,
                json=json_body,
            )

        if resp.status_code >= 400:
            try:
                err_body = resp.json().get("error", {})
                code = str(err_body.get("code", "api_error"))
                message = str(err_body.get("message", resp.text))
            except Exception:
                code = "api_error"
                message = resp.text
            raise ApiClientError(resp.status_code, code, message)

        return resp.json()
