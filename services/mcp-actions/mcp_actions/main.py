from contextlib import asynccontextmanager
from typing import Annotated, Any

import psycopg
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from psycopg_pool import PoolTimeout
from pydantic import Field, SecretStr, StringConstraints
from pydantic_settings import BaseSettings, SettingsConfigDict

from shared.auth import verify_token
from shared.permissions import require_tool
from .repository import create_pool, submit

CALLS = Counter("day28_mcp_actions_calls", "Credit request calls", ["outcome"])
Account = Annotated[str, Field(pattern=r"^C-[0-9]+$")]
Amount = Annotated[int, Field(strict=True, gt=0, le=5_000_000_000)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Key = Annotated[str, StringConstraints(strip_whitespace=True, min_length=8, max_length=80)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8-sig",
                                      extra="ignore", hide_input_in_errors=True)
    jwt_secret: SecretStr = Field(min_length=24)
    app_db_password: SecretStr = Field(min_length=1)


def create_app():
    settings = Settings()
    pool = create_pool(settings)
    server = FastMCP(
        "mcp-actions", stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["mcp-actions:8000", "localhost:*", "127.0.0.1:*"],
            allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
        ),
    )

    @server.tool()
    async def create_credit_request(ctx: Context, account_id: Account, requested_vnd: Amount,
                                    reason: Reason, idempotency_key: Key) -> dict[str, Any]:
        """Analyst/admin. Chỉ gọi sau khi người dùng duyệt đề xuất nâng hạn mức.
        Cần mã C-..., số VND nguyên từ 1 đến 5 tỷ, lý do và khóa 8–80 ký tự
        giữ nguyên khi gửi lại. Chỉ tạo đề nghị submitted, không đổi hạn mức.
        """
        role = ctx.request_context.request.state.role
        outcome = "error"
        try:
            require_tool(role, "create_credit_request")
            result = await submit(pool, account_id, requested_vnd, reason, idempotency_key)
            outcome = "created" if result["created"] else "replay"
            return result
        except HTTPException:
            outcome = "denied"
            raise ValueError("403 Forbidden") from None
        except (psycopg.Error, PoolTimeout):
            raise ValueError("Không thể ghi yêu cầu vào ERP") from None
        finally:
            CALLS.labels(outcome).inc()

    transport = server.streamable_http_app()

    @asynccontextmanager
    async def lifespan(app):
        async with pool, server.session_manager.run():
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.url.path != "/health":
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
        async with pool.connection() as conn:
            await conn.execute("SELECT id FROM erp.credit_requests LIMIT 0")
        return {"status": "ok"}

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    app.mount("/", transport)
    return app
