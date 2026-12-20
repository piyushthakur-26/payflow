"""The MCP ERP server over streamable HTTP, behind a bearer token. The API mounts this at /mcp; it also runs alone:

    MCP_AUTH_TOKEN=... python -m backend.mcp_erp --port 8002

An MCP client connects to http://host:port/mcp with the header `Authorization: Bearer <MCP_AUTH_TOKEN>`.
"""

from __future__ import annotations

import hmac
import json
from typing import Any

from mcp.server.mcpserver import MCPServer
from starlette.types import ASGIApp, Receive, Scope, Send

from backend.mcp_erp.server import build_erp_server, sql_reader


class BearerTokenMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware) so streamed responses pass through untouched.

    An empty configured token rejects everything: a missing secret must close the door, not open it.
    """

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode() if token else None

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        given = dict(scope["headers"]).get(b"authorization", b"")
        if self.expected is None or not hmac.compare_digest(given, self.expected):
            body = json.dumps({"error": "unauthorized"}).encode()
            await send({"type": "http.response.start", "status": 401, "headers": [
                (b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})  # fmt: skip
            await send({"type": "http.response.body", "body": body})
            return
        await self.app(scope, receive, send)


def build_http_app(
    token: str, server: MCPServer | None = None, host: str = "127.0.0.1", path: str = "/mcp"
) -> Any:
    """Stateless JSON responses: every tool is a single read, so there is no session state worth keeping.

    `path` is "/" when the API mounts the app under /mcp. A local `host` turns on the SDK's DNS-rebinding check
    (Host must be localhost); behind a hosting proxy the API passes 0.0.0.0 and the bearer token is the gate.
    """
    server = server or build_erp_server(sql_reader)
    app = server.streamable_http_app(
        streamable_http_path=path, stateless_http=True, json_response=True, host=host
    )
    app.add_middleware(BearerTokenMiddleware, token=token)
    return app
