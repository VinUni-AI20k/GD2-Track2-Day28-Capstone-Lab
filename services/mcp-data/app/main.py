import logging
import os
import re
import unicodedata
from contextlib import asynccontextmanager, contextmanager
from typing import Literal

import httpx
import psycopg
from authz import AuthError, ForbiddenError, require, verify_token
from fastapi import FastAPI, Response
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from psycopg.rows import dict_row
from pydantic import StrictInt, ValidationError
from starlette.concurrency import run_in_threadpool

from .catalogue import CATALOGUE

SERVICE = "mcp-data"
LOG = logging.getLogger(SERVICE)
CALLS = Counter("day28_mcp_tool_calls_total", "MCP tool calls", ["service", "tool", "outcome"])
DENIED = Counter("day28_mcp_tool_denied_total", "MCP tool calls denied", ["service", "tool", "role"])
SECONDS = Histogram("day28_mcp_tool_seconds", "MCP tool latency", ["service", "tool"])


class ArgumentError(ValueError):
    """A safe, public argument error (never include argument values)."""


class DataError(RuntimeError):
    """A safe, public data source error."""


def error(text):
    return CallToolResult(isError=True, content=[TextContent(type="text", text=text)])


class DataMCP(FastMCP):
    async def call_tool(self, name, arguments):
        # MCP 1.30 validates arguments before calling the Python function. Authorize
        # here so even malformed arguments cannot bypass or precede JWT/RBAC checks.
        tool = self._tool_manager.get_tool(name)
        if tool is None:
            return error("Unknown tool")
        outcome, role = "error", "invalid"
        with SECONDS.labels(SERVICE, name).time():
            try:
                request = self.get_context().request_context.request
                header = request.headers.get("authorization", "") if request else ""
                if not header.lower().startswith("bearer "):
                    role = "none"
                    raise AuthError()
                try:
                    claims = verify_token(header[7:].strip())
                except (TypeError, ValueError):
                    # authz's role membership check can reject malformed claim types
                    # with TypeError (e.g. a list). These are invalid credentials too.
                    raise AuthError() from None
                role = claims["role"]  # Only a verified, supported role becomes a label.
                require(role, name)
                if set(arguments) - set(tool.fn_metadata.arg_model.model_fields):
                    raise ArgumentError("Unexpected arguments; consult the tool schema")
                result = await super().call_tool(name, arguments)
                outcome = "ok"
                return result
            except (AuthError, ForbiddenError) as exc:
                DENIED.labels(SERVICE, name, role).inc()
                return error(f"HTTP {exc.status_code}: Unauthorized or forbidden")
            except Exception as exc:
                # FastMCP wraps exceptions in ToolError. Never echo Pydantic input
                # values or upstream exception text, which may contain credentials.
                cause = exc
                while cause.__cause__ is not None:
                    cause = cause.__cause__
                if isinstance(cause, (ArgumentError, DataError)):
                    return error(str(cause))
                if isinstance(cause, ValidationError):
                    # Field names and reasons only: never the rejected values.
                    problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in cause.errors())
                    return error("Invalid arguments: " + problems)
                LOG.error("Tool %s failed (%s)", name, type(cause).__name__)
                return error("Data service unavailable")
            finally:
                CALLS.labels(SERVICE, name, outcome).inc()


host_port = os.environ.get("PORT_MCP_DATA", "28112")
mcp = DataMCP(
    SERVICE, stateless_http=True, json_response=True,
    transport_security=TransportSecuritySettings(allowed_hosts=list(dict.fromkeys(
        ["mcp-data:8000"] + [f"{host}:{port}" for host in ("127.0.0.1", "localhost")
                               for port in ("8000", "28112", host_port)]))),
)


def account(value):
    if value is None:
        return None
    value = value.strip().upper()
    if not re.fullmatch(r"C-\d+", value):
        raise ArgumentError("account_id must match C-<digits>")
    return value


def bounded_limit(value, default=20):
    value = default if value is None else value
    if not 1 <= value <= 200:
        raise ArgumentError("limit must be between 1 and 200")
    return value


def normal_region(value):
    return unicodedata.normalize("NFC", value.strip()).casefold()


@contextmanager
def connection():
    """One snapshot per call; also enforces read-only for agent_app's INSERT grant."""
    with psycopg.connect(os.environ["PG_DSN"], connect_timeout=5, row_factory=dict_row) as conn:
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        conn.execute("SET LOCAL statement_timeout = '5s'")
        yield conn


def read_source(source, account_id, limit, region=None, segment=None, status=None):
    clauses, params = [], []
    if account_id is not None:
        clauses.append("id = %s" if source == "crm.accounts" else "account_id = %s")
        params.append(account_id)
    with connection() as conn:
        if region is not None:
            regions = [r["region"] for r in conn.execute("SELECT DISTINCT region FROM crm.accounts ORDER BY region").fetchall()]
            matches = [r for r in regions if normal_region(r) == normal_region(region)]
            if not matches:
                raise ArgumentError("Unknown region. Existing regions: " + ", ".join(regions))
            clauses.append("region = ANY(%s)")
            params.append(matches)
        for column, value in (("segment", segment), ("status", status)):
            if value is not None:
                clauses.append(f"{column} = %s")
                params.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        money = "amount_vnd" if source == "erp.orders" else "requested_vnd"
        aggregate = "count(*) AS total"
        if source != "crm.accounts":
            aggregate += f", coalesce(sum({money}), 0) AS total_amount_vnd"
        totals = conn.execute(f"SELECT {aggregate} FROM {source}{where}", params).fetchone()
        columns = ("id, display_name, region, segment, status, credit_vnd, updated_at"
                   if source == "crm.accounts" else f"id, account_id, {money}, "
                   + ("reason, " if source == "erp.credit_requests" else "") + "status, updated_at")
        rows = conn.execute(f"SELECT {columns} FROM {source}{where} "
                            "ORDER BY substring(id from '-([0-9]+)$')::numeric NULLS LAST, id LIMIT %s",
                            [*params, limit]).fetchall()
    for row in rows:
        row["updated_at"] = row["updated_at"].isoformat()
    # PostgreSQL sum(bigint) is Decimal; MCP money and counts must be integers.
    return {"source": source, **{k: int(v) for k, v in totals.items()},
            "returned": len(rows), "truncated": totals["total"] > len(rows), "rows": rows}


async def pipeline(path, params=None):
    try:
        response = await app.state.http.get(
            os.environ.get("PIPELINE_URL", "http://pipeline:28116").rstrip("/") + path,
            headers={"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]}, params=params)
        if response.status_code == 503:
            LOG.warning("Pipeline has no available publication")
            raise DataError("Gold is unavailable before the first publication (HTTP 503)")
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        LOG.error("Pipeline read failed (%s)", type(exc).__name__)
        raise DataError("Pipeline unavailable") from None


@mcp.tool()
async def describe_dataset(name: str | None = None) -> dict:
    """Discover dataset definitions before choosing a data tool; does not read live rows.

    Roles: viewer, analyst, admin, research (research can only use this data tool).
    name: full dataset name or short name; omit to list all five with tools and roles.
    Returns columns with types/meanings, domains, revenue definition and segment caps.
    Use read_crm/read_erp for live records and query_gold for published aggregates.
    """
    if name is None:
        return {"datasets": [{"name": n, "tool": d["tool"], "roles": d["roles"]} for n, d in CATALOGUE.items()]}
    name = name.strip().lower()
    name = next((n for n in CATALOGUE if name in (n, n.split(".")[1])), name)
    if name not in CATALOGUE:
        raise ArgumentError("Unknown dataset. Valid names: " + ", ".join(CATALOGUE))
    return {"name": name, **CATALOGUE[name]}


@mcp.tool()
async def read_crm(account_id: str | None = None, region: str | None = None,
                   segment: Literal["sme", "mid", "enterprise"] | None = None,
                   limit: StrictInt | None = 20) -> dict:
    """Read live CRM accounts for names, regions, segments, status and credit limits.

    Roles: viewer, analyst, admin. Optional account_id: C-<digits> (trimmed/uppercased);
    region: exact name ignoring case, surrounding spaces and Unicode composition;
    segment: sme|mid|enterprise; limit: 1..200, default 20 (also when null).
    Returns source, total matching rows, returned, truncated, rows ordered by numeric id.
    Use total for counts; never count a truncated page. Use query_gold for published revenue.
    """
    return await run_in_threadpool(read_source, "crm.accounts", account(account_id),
                                   bounded_limit(limit), region=region, segment=segment)


@mcp.tool()
async def read_erp(account_id: str | None = None, kind: Literal["orders", "credit_requests"] = "orders",
                   status: str | None = None, limit: StrictInt | None = 20) -> dict:
    """Read live ERP orders or credit requests; never writes or returns idempotency keys.

    Roles: analyst, admin. account_id: optional C-<digits> (trimmed/uppercased).
    kind defaults to orders; status: draft|confirmed|paid for orders, or
    submitted|approved|rejected for credit_requests. limit: 1..200, default 20/null.
    Returns source, total, returned, truncated, rows in numeric id order and
    total_amount_vnd over ALL matches (amount_vnd or requested_vnd). Use those totals
    instead of counting/summing a truncated page. Use query_gold for published revenue.
    """
    account_id, limit = account(account_id), bounded_limit(limit)
    statuses = ("draft", "confirmed", "paid") if kind == "orders" else ("submitted", "approved", "rejected")
    if status is not None and status not in statuses:
        raise ArgumentError("status must be one of: " + ", ".join(statuses))
    return await run_in_threadpool(read_source, "erp." + kind, account_id, limit, status=status)


@mcp.tool()
async def query_gold(view: Literal["account_facts", "region_summary"], account_id: str | None = None) -> dict:
    """Read a published Gold snapshot for confirmed+paid revenue and credit aggregates.

    Roles: viewer, analyst, admin. view: account_facts or region_summary. Optional
    account_id: C-<digits>, only for account_facts. Do not use for live CRM/ERP records.
    Returns view, gold_version (0 is valid), published_at, row_count and rows; an unknown
    account returns zero rows with publication metadata. Before first publication: error.
    """
    account_id = account(account_id)
    if view == "region_summary" and account_id is not None:
        raise ArgumentError("account_id is only valid for account_facts")
    # A single snapshot avoids mixing /facts and /publication across concurrent publishes.
    result = await pipeline("/gold/" + view)
    rows = [r for r in result["rows"] if account_id is None or r["account_id"] == account_id]
    return {"view": view, "gold_version": result["gold_version"], "published_at": result["published_at"],
            "row_count": len(rows), "rows": rows}


@mcp.tool()
async def get_lineage(limit: StrictInt = 10) -> dict:
    """Inspect recent OpenLineage events to explain Gold provenance, not live business rows.

    Roles: viewer, analyst, admin. limit: 1..200, default 10, newest first.
    Returns the pipeline response unchanged: gold_version and events, including run,
    input/output datasets and version facets. Use query_gold for published data values.
    """
    return await pipeline("/lineage/events", {"limit": bounded_limit(limit, 10)})


@asynccontextmanager
async def lifespan(app):
    async with httpx.AsyncClient(timeout=httpx.Timeout(5, connect=2), trust_env=False) as client:
        app.state.http = client
        async with mcp.session_manager.run():
            yield


app = FastAPI(title=SERVICE, lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok", "service": SERVICE}


@app.get("/metrics")
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


app.mount("/", mcp.streamable_http_app())
