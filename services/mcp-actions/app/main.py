import hashlib
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime, timezone

import psycopg
from authz import AuthError, ForbiddenError, require, verify_token
from fastapi import FastAPI, Response
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

ACCOUNT_ID_RE = re.compile(r"^C-\d+$")
MAX_CREDIT_VND = 5_000_000_000

TOOL_CALLS_TOTAL = Counter(
    "vin_mcp_actions_calls_total",
    "Total MCP actions tool calls",
    ["tool", "outcome"],
)
TOOL_DENIED_TOTAL = Counter(
    "day28_agent_tool_denied_total",
    "Denied tool calls by role",
    ["tool", "role"],
)

mcp = FastMCP(
    "mcp-actions",
    stateless_http=True,
    json_response=True,
    # By default FastMCP only accepts localhost Host headers and answers 421 to other containers.
    transport_security=TransportSecuritySettings(
        allowed_hosts=["mcp-actions:28114", "127.0.0.1:28114", "localhost:28114"],
    ),
)


def _get_pg_dsn() -> str:
    dsn = os.environ.get("PG_DSN", "")
    if not dsn:
        raise RuntimeError("PG_DSN is not configured")
    return dsn


def _authorize(ctx: Context, tool_name: str) -> dict:
    request = ctx.request_context.request
    auth_header = request.headers.get("authorization", "") if request else ""
    if not auth_header.lower().startswith("bearer "):
        raise AuthError("Missing Bearer token")
    token = auth_header.split(" ", 1)[1].strip()
    claims = verify_token(token)
    try:
        require(claims["role"], tool_name)
    except ForbiddenError:
        TOOL_DENIED_TOTAL.labels(tool=tool_name, role=claims["role"]).inc()
        raise
    return claims


@mcp.tool()
def create_credit_request(
    account_id: str,
    requested_vnd: int,
    reason: str,
    idempotency_key: str,
    ctx: Context,
) -> dict:
    """Create an ERP credit limit increase request idempotently."""
    try:
        claims = _authorize(ctx, "create_credit_request")
    except (AuthError, ForbiddenError) as exc:
        TOOL_CALLS_TOTAL.labels(tool="create_credit_request", outcome="denied").inc()
        raise ValueError(f"HTTP {exc.status_code}: {exc}") from exc

    if not ACCOUNT_ID_RE.match(account_id):
        TOOL_CALLS_TOTAL.labels(tool="create_credit_request", outcome="invalid").inc()
        raise ValueError("account_id must match C-<digits>")
    if requested_vnd <= 0 or requested_vnd > MAX_CREDIT_VND:
        TOOL_CALLS_TOTAL.labels(tool="create_credit_request", outcome="invalid").inc()
        raise ValueError(f"requested_vnd must be between 1 and {MAX_CREDIT_VND}")
    if not reason or not reason.strip():
        TOOL_CALLS_TOTAL.labels(tool="create_credit_request", outcome="invalid").inc()
        raise ValueError("reason must not be empty")
    if not idempotency_key or len(idempotency_key.strip()) < 8:
        TOOL_CALLS_TOTAL.labels(tool="create_credit_request", outcome="invalid").inc()
        raise ValueError("idempotency_key must be at least 8 characters")

    digest = hashlib.sha256(idempotency_key.strip().encode("utf-8")).digest()
    req_num = int.from_bytes(digest[:4], "big") % 100_000_000
    req_id = f"R-{req_num:08d}"

    with psycopg.connect(_get_pg_dsn()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO erp.credit_requests
                    (id, account_id, requested_vnd, reason, idempotency_key)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (idempotency_key) DO NOTHING
                RETURNING id, status
                """,
                (req_id, account_id, requested_vnd, reason.strip(), idempotency_key.strip()),
            )
            row = cur.fetchone()
            created = row is not None
            if not created:
                cur.execute(
                    "SELECT id, status FROM erp.credit_requests WHERE idempotency_key = %s",
                    (idempotency_key.strip(),),
                )
                row = cur.fetchone()
        conn.commit()

    TOOL_CALLS_TOTAL.labels(tool="create_credit_request", outcome="ok").inc()
    return {
        "id": row[0],
        "account_id": account_id,
        "requested_vnd": requested_vnd,
        "status": row[1],
        "idempotency_key": idempotency_key.strip(),
        "created": created,
        "requested_by": claims["sub"],
    }


@asynccontextmanager
async def lifespan(_app: FastAPI):
    async with mcp.session_manager.run():
        yield


app = FastAPI(title="mcp-actions", lifespan=lifespan)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "mcp-actions"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app.mount("/", mcp.streamable_http_app())
