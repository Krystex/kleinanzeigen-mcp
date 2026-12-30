"""Optional API-key authentication for the HTTP transport.

Set ``MCP_API_KEY`` (comma-separated values allowed) to require a key on
all MCP requests, sent as ``Authorization: Bearer <key>`` or
``X-API-Key: <key>``. Unset means no auth (local/private-network use only).
``/healthz`` is always exempt so container healthchecks keep working.
"""

from __future__ import annotations

import hmac
import json
import os
from collections.abc import Iterable

EXEMPT_PATHS = frozenset({"/healthz"})


def load_api_keys(env: dict[str, str] | None = None) -> list[str]:
    """Read ``MCP_API_KEY`` from the environment (comma-separated)."""
    raw = (env if env is not None else os.environ).get("MCP_API_KEY", "")
    return [key.strip() for key in raw.split(",") if key.strip()]


def _extract_key(headers: dict[str, str]) -> str | None:
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return headers.get("x-api-key") or None


class ApiKeyMiddleware:
    """Pure ASGI middleware that rejects unauthenticated HTTP requests."""

    def __init__(
        self,
        app,
        api_keys: Iterable[str],
        exempt_paths: Iterable[str] = EXEMPT_PATHS,
    ) -> None:
        self.app = app
        self._keys = list(api_keys)
        self._exempt = set(exempt_paths)

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or scope.get("path", "") in self._exempt:
            await self.app(scope, receive, send)
            return
        headers = {
            name.decode("latin-1").lower(): value.decode("latin-1")
            for name, value in scope.get("headers", [])
        }
        provided = _extract_key(headers)
        if provided is None or not any(
            hmac.compare_digest(provided, key) for key in self._keys
        ):
            body = json.dumps(
                {"error": "unauthorized", "detail": "Valid API key required."}
            ).encode()
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"www-authenticate", b'Bearer realm="kleinanzeigen-mcp"'),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)
