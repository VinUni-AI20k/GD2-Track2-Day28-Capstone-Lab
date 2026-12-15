import hashlib
import logging
import os
import re
from contextlib import asynccontextmanager

import psycopg
from authz import AuthError, ForbiddenError, require, verify_token
from fastapi import FastAPI, Response
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

ACCOUNT_ID_RE = re.compile(r"^C-\d+$")
MAX_CREDIT_VND = 5_000_000_000
LOG = logging.getLogger("uvicorn.error")

SERVICE = "mcp-actions"
TOOL = "create_credit_request"
TOOL_CALLS_TOTAL = Counter(
    "day28_mcp_tool_calls_total", "MCP tool calls", ["service", "tool", "outcome"]
)
TOOL_DENIED_TOTAL = Counter(
    "day28_mcp_tool_denied_total", "MCP tool calls denied by role", ["service", "tool", "role"]
)
TOOL_SECONDS = Histogram("day28_mcp_tool_seconds", "MCP tool latency", ["service", "tool"])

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


def _authorize(ctx: Context) -> None:
    request = ctx.request_context.request
    auth_header = request.headers.get("authorization", "") if request else ""
    if not auth_header.lower().startswith("bearer "):
        raise AuthError("Missing Bearer token")
    claims = verify_token(auth_header.split(" ", 1)[1].strip())
    try:
        require(claims["role"], TOOL)
    except ForbiddenError:
        TOOL_DENIED_TOTAL.labels(SERVICE, TOOL, claims["role"]).inc()
        raise


def _request_id(key: str) -> str:
    digest = hashlib.sha256(key.encode("utf-8")).digest()
    return f"R-{int.from_bytes(digest[:8], 'big') % 10**12:012d}"


def _create(account_id: str, requested_vnd: int, reason: str, key: str) -> dict:
    if not ACCOUNT_ID_RE.match(account_id):
        raise ValueError("account_id must match C-<digits>")
    if not 0 < requested_vnd <= MAX_CREDIT_VND:
        raise ValueError(f"requested_vnd must be between 1 and {MAX_CREDIT_VND}")
    if not reason:
        raise ValueError("reason must not be empty")
    if not 8 <= len(key) <= 80:
        raise ValueError("idempotency_key must be 8 to 80 characters")

    with psycopg.connect(_get_pg_dsn(), connect_timeout=5) as conn:
        if conn.execute("SELECT 1 FROM crm.accounts WHERE id = %s", (account_id,)).fetchone() is None:
            raise ValueError(f"account {account_id} does not exist")
        created = conn.execute(
            """
            INSERT INTO erp.credit_requests (id, account_id, requested_vnd, reason, idempotency_key)
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (idempotency_key) DO NOTHING
            RETURNING id
            """,
            (_request_id(key), account_id, requested_vnd, reason, key),
        ).fetchone()
        request_id, status, saved_account, saved_vnd = conn.execute(
            "SELECT id, status, account_id, requested_vnd FROM erp.credit_requests"
            " WHERE idempotency_key = %s",
            (key,),
        ).fetchone()

    if (saved_account, saved_vnd) != (account_id, requested_vnd):
        raise ValueError("idempotency_key was already used for a different request")
    return {
        "request_id": request_id,
        "status": status,
        "created": created is not None,
        "idempotent_replay": created is None,
    }


@mcp.tool()
def create_credit_request(
    account_id: str,
    requested_vnd: int,
    reason: str,
    idempotency_key: str,
    ctx: Context,
) -> dict:
    """Create a credit limit increase request in ERP. Roles: analyst, admin.

    Use only after a person approved the request. account_id is C-<digits> and must exist;
    0 < requested_vnd <= 5,000,000,000; idempotency_key is 8-80 characters. Sending the same
    key again returns the first request (idempotent_replay=true) and writes nothing.
    """
    outcome = "error"
    with TOOL_SECONDS.labels(SERVICE, TOOL).time():
        try:
            _authorize(ctx)
            result = _create(account_id.strip(), requested_vnd, reason.strip(), idempotency_key.strip())
            outcome = "ok"
            return result
        except (AuthError, ForbiddenError) as exc:
            raise ValueError(f"HTTP {exc.status_code}: {exc}") from exc
        except psycopg.Error as exc:
            LOG.exception("ERP write failed")
            raise RuntimeError("ERP database error; the request may not have been written") from exc
        finally:
            TOOL_CALLS_TOTAL.labels(SERVICE, TOOL, outcome).inc()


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
