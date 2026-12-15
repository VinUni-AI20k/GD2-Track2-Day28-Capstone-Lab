"""Khung chung cho MCP server: xác thực JWT ở cổng HTTP + kiểm quyền từng công cụ.

Hai lớp trong cùng service (không tin backend/LiteLLM):
  1. ASGI middleware: verify JWT -> 401; với `tools/call` kiểm ma trận quyền -> 403.
  2. Decorator `service.tool()`: kiểm lại quyền trong thân công cụ qua contextvar (fail-closed),
     đếm metric và đo thời gian.
"""
from __future__ import annotations

import contextvars
import functools
import json
import time
from typing import Awaitable, Callable

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import auth
from .metrics import TOOL_CALLS, TOOL_DENIED, TOOL_SECONDS

_claims_var: contextvars.ContextVar[auth.Claims | None] = contextvars.ContextVar("claims", default=None)
PUBLIC_PATHS = {"/health", "/metrics"}


def current_claims() -> auth.Claims:
    claims = _claims_var.get()
    if claims is None:
        raise auth.AuthError("không có danh tính trong ngữ cảnh lời gọi")
    return claims


def set_claims_for_test(claims: auth.Claims | None):
    return _claims_var.set(claims)


class McpService:
    def __init__(self, name: str, instructions: str):
        self.name = name
        self.mcp = FastMCP(
            name, instructions=instructions, host="0.0.0.0", stateless_http=True, json_response=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )

    def tool(self, description: str | None = None):
        """Đăng ký công cụ; docstring/description là hợp đồng với mô hình."""
        def deco(fn: Callable[..., Awaitable[dict]]):
            tool_name = fn.__name__

            @functools.wraps(fn)
            async def wrapper(*args, **kwargs):
                started = time.perf_counter()
                try:
                    claims = current_claims()
                    try:
                        auth.require_tool(claims, tool_name)
                    except auth.Forbidden:
                        TOOL_DENIED.labels(self.name, tool_name, claims.role).inc()
                        raise
                    result = await fn(*args, **kwargs)
                    TOOL_CALLS.labels(self.name, tool_name, "ok").inc()
                    return result
                except (auth.AuthError, auth.Forbidden):
                    TOOL_CALLS.labels(self.name, tool_name, "denied").inc()
                    raise
                except Exception:
                    TOOL_CALLS.labels(self.name, tool_name, "error").inc()
                    raise
                finally:
                    TOOL_SECONDS.labels(self.name, tool_name).observe(time.perf_counter() - started)

            self.mcp.tool(name=tool_name, description=description)(wrapper)
            return wrapper
        return deco

    def build_app(self):
        app = self.mcp.streamable_http_app()

        async def health(_: Request) -> Response:
            return JSONResponse({"status": "ok", "server": self.name})

        async def metrics(_: Request) -> Response:
            return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

        app.add_route("/health", health, methods=["GET"])
        app.add_route("/metrics", metrics, methods=["GET"])
        return AuthMiddleware(app, self.name)


class AuthMiddleware:
    """ASGI thuần (không BaseHTTPMiddleware) để không phá streaming và contextvar."""

    def __init__(self, app, server_name: str):
        self.app, self.server_name = app, server_name

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in PUBLIC_PATHS:
            return await self.app(scope, receive, send)

        headers = {k.decode().lower(): v.decode() for k, v in scope["headers"]}
        try:
            claims = auth.verify(auth.bearer_from_header(headers.get("authorization")))
        except auth.AuthError as exc:
            return await _reply(send, scope, 401, str(exc))
        except auth.Forbidden as exc:
            return await _reply(send, scope, 403, str(exc))

        if scope["method"] == "POST":
            body = b""
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                body += msg.get("body", b"")
                if not msg.get("more_body", False):
                    break
            denied = _check_tool_calls(body, claims)
            if denied:
                tool, role = denied
                TOOL_DENIED.labels(self.server_name, tool, role).inc()
                return await _reply(send, scope, 403, f"vai trò '{role}' không được dùng công cụ '{tool}'")
            delivered = False

            async def replay():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": body, "more_body": False}
                return await receive()

            receive_ = replay
        else:
            receive_ = receive

        token = _claims_var.set(claims)
        try:
            await self.app(scope, receive_, send)
        finally:
            _claims_var.reset(token)


def _check_tool_calls(body: bytes, claims: auth.Claims) -> tuple[str, str] | None:
    try:
        payload = json.loads(body or b"null")
    except ValueError:
        return None  # để MCP tự báo lỗi cú pháp
    for msg in payload if isinstance(payload, list) else [payload]:
        if isinstance(msg, dict) and msg.get("method") == "tools/call":
            name = (msg.get("params") or {}).get("name")
            if name in auth.TOOL_ROLES and claims.role not in auth.TOOL_ROLES[name]:
                return name, claims.role
    return None


async def _reply(send, scope, status: int, message: str):
    resp = JSONResponse({"error": message}, status_code=status,
                        headers={"WWW-Authenticate": "Bearer"} if status == 401 else None)
    await resp({**scope, "type": "http"}, _noop_receive, send)


async def _noop_receive():
    return {"type": "http.request", "body": b"", "more_body": False}
