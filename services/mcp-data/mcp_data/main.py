from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.server.fastmcp.exceptions import ToolError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

from shared.auth import verify_token
from shared.permissions import require_tool
from .config import Settings
from .database import create_pool
from .pipeline_client import Pipeline
from .tools import register_tools

CALLS = Counter("day28_mcp_data_calls", "MCP Data calls", ["tool", "outcome"])


class DataServer(FastMCP):
    async def call_tool(self, name, arguments):
        role = self.get_context().request_context.request.state.role
        try:
            require_tool(role, name)
        except HTTPException as exc:
            CALLS.labels(name if exc.status_code == 403 else "unknown", "denied").inc()
            raise ToolError(f"{exc.status_code} {exc.detail}") from None
        try:
            result = await super().call_tool(name, arguments)
        except Exception:
            CALLS.labels(name, "error").inc()
            raise
        CALLS.labels(name, "ok").inc()
        return result


def create_app():
    settings = Settings()
    pool = create_pool(settings)
    pipeline = Pipeline(settings)
    server = DataServer(
        "mcp-data", stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["mcp-data:8000", "localhost:*", "127.0.0.1:*"],
            allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
        ),
    )
    register_tools(server, pool, pipeline)
    transport = server.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        async with pool, pipeline.client, server.session_manager.run():
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.url.path == "/health":
            return await call_next(request)
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return JSONResponse({"detail": "Missing token"}, status_code=401)
        try:
            claims = verify_token(token, settings.jwt_secret.get_secret_value())
        except HTTPException as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        request.state.role = claims["role"]
        return await call_next(request)

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    app.mount("/", transport)
    return app
