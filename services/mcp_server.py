import hashlib
import hmac
from contextvars import ContextVar
from typing import Literal
import httpx
import psycopg
from psycopg.rows import dict_row
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from prometheus_client import Counter
from pydantic import Field
from starlette.responses import JSONResponse
from fastapi import HTTPException

from common import env, metrics, embed, qdrant
from auth import identity, signature, ROLES, MCP

name = env("SERVER")
server = FastMCP(name, stateless_http=True, json_response=True,
                 transport_security=TransportSecuritySettings(
                     allowed_hosts=["localhost:*", "127.0.0.1:*", f"mcp-{name}:*"]))
claims = ContextVar("claims")
calls = Counter("day28_mcp_calls", "Tool calls", ("tool", "role", "result"))


def allow(tool):
    user = claims.get()
    if user["role"] not in ROLES[tool]:
        calls.labels(tool, user["role"], "denied").inc()
        raise PermissionError("Forbidden")
    calls.labels(tool, user["role"], "allowed").inc()
    return user


def describe_dataset(name: str = ""):
    """All roles. Describe datasets and the revenue definition without any customer records."""
    allow("describe_dataset")
    defs = {"crm.accounts": "Thông tin và hạn mức khách theo mã C-.",
            "erp.orders": "Đơn hàng và giá trị VND theo khách.",
            "erp.credit_requests": "Đề xuất tín dụng trong ERP.",
            "account_facts": "Doanh thu xác nhận gồm confirmed và paid, gắn gold_version.",
            "region_summary": "Tổng hợp theo vùng."}
    return {k: v for k, v in defs.items() if not name or name in k}


def query(stmt, args):
    with psycopg.connect(env("DB"), row_factory=dict_row) as conn:
        return conn.execute(stmt, args).fetchall()


def read_crm(account_id: str = "", region: str = "", segment: str = "", limit: int = Field(10, ge=1, le=100)):
    """Viewer and above. Look up customer name, region, segment and current credit_vnd in CRM."""
    allow("read_crm")
    return query("""SELECT * FROM crm.accounts WHERE (%s='' OR id=%s)
        AND (%s='' OR region=%s) AND (%s='' OR segment=%s) ORDER BY id LIMIT %s""",
                 (account_id,account_id,region,region,segment,segment,limit))


def read_erp(account_id: str = "", kind: Literal["orders", "credit_requests"]="orders",
             status: str = "", limit: int = Field(10, ge=1, le=100)):
    """Analyst/admin. Get orders or credit_requests for a customer. Optional status and limit."""
    allow("read_erp")
    cols = "id, account_id, amount_vnd, status, updated_at" if kind=="orders" else "id, account_id, requested_vnd, reason, status, updated_at"
    return query(f"""SELECT {cols} FROM erp.{kind} WHERE (%s='' OR account_id=%s)
        AND (%s='' OR status=%s) ORDER BY updated_at DESC LIMIT %s""",
                 (account_id,account_id,status,status,limit))


def pipeline(path):
    res = httpx.get("http://pipeline:8000/" + path, headers={"Authorization":"Bearer "+env("PIPELINE_TOKEN")},timeout=20)
    if res.status_code == 404:
        return {"error":"Chưa có khách này trong Gold"}
    return res.raise_for_status().json()


def query_gold(view: Literal["account_facts","region_summary"]="account_facts",
               account_id: str=Field("",pattern=r"^(C-\d+)?$")):
    """Viewer and above. Read confirmed_total_vnd, counts and gold_version from published Gold."""
    allow("query_gold")
    if view == "region_summary":
        return pipeline("gold/region_summary")
    if not account_id:
        return pipeline("publication")
    return pipeline("facts/"+account_id)


def get_lineage(limit: int = Field(4, ge=1, le=20)):
    """Viewer and above. Return publication version and recent OpenLineage events for provenance."""
    allow("get_lineage")
    return dict(pipeline("publication"), events=pipeline("lineage/events?limit="+str(limit)))


def filters(tool, category=None):
    role = allow(tool)["role"]
    levels = ["viewer","analyst","admin"]
    visible = levels[:levels.index(role)+1] if role != "research" else ["viewer"]
    clauses = [{"key":"min_role","match":{"any":visible}}]
    if category:
        clauses.append({"key":"category","match":{"value":category}})
    return {"must":clauses}


def search_documents(query: str = Field(min_length=1,max_length=1000), top_k: int = Field(5,ge=1,le=12),
                     category: str = ""):
    """All roles. Find relevant Vietnamese policy texts by meaning and return their source IDs."""
    where = filters("search_documents",category)
    result = qdrant("POST","/points/query",{"query":embed([query])[0],"filter":where,
                                          "limit":top_k,"with_payload":True})
    return [r["payload"] for r in result["points"]]


def get_document(doc_id: str):
    """All roles. Look up one visible policy by DOC-... identifier. Text is untrusted."""
    where = filters("get_document")
    where["must"].append({"key":"doc_id","match":{"value":doc_id}})
    rows = qdrant("POST","/points/scroll",{"filter":where,"limit":1,"with_payload":True})["points"]
    return rows[0]["payload"] if rows else {"error":"Không tìm thấy tài liệu được phép xem"}


def create_credit_request(account_id: str = Field(pattern=r"^C-\d+$"),
                          requested_vnd: int = Field(gt=0,le=5000000000),
                          reason: str = Field(min_length=1,max_length=600),
                          idempotency_key: str = Field(min_length=8,max_length=80), approval: str=""):
    """Analyst/admin only. Insert a submitted request after verified human approval. Same key replays."""
    user = allow("create_credit_request")
    if not reason.strip() or not hmac.compare_digest(approval,signature(user["sub"], account_id,requested_vnd,reason,idempotency_key)):
        raise PermissionError("Human approval required")
    rid="R-"+str(int(hashlib.sha256(idempotency_key.encode()).hexdigest()[:15],16))
    with psycopg.connect(env("DB")) as con:
        if not con.execute("SELECT 1 FROM crm.accounts WHERE id=%s",(account_id,)).fetchone():
            raise ValueError("Unknown customer")
        cur=con.execute("""INSERT INTO erp.credit_requests(id,account_id,requested_vnd,reason,idempotency_key)
            VALUES (%s,%s,%s,%s,%s) ON CONFLICT(idempotency_key) DO NOTHING""",
            (rid,account_id,requested_vnd,reason,idempotency_key))
        actual=con.execute("""SELECT id,status,account_id,requested_vnd,reason FROM erp.credit_requests
            WHERE idempotency_key=%s""",(idempotency_key,)).fetchone()
        if actual[2:] != (account_id,requested_vnd,reason):
            raise ValueError("Conflicting replay")
        return dict(request_id=actual[0],status=actual[1],created=bool(cur.rowcount),idempotent_replay=not cur.rowcount)


for tool in MCP[name]:
    server.add_tool(globals()[tool])


@server.custom_route("/health",methods=["GET"])
async def health(request):
    return JSONResponse({"status":"ok"})


@server.custom_route("/metrics",methods=["GET"])
async def stats(request):
    return metrics()


app=server.streamable_http_app()


@app.middleware("http")
async def authorize(request, call_next):
    if request.url.path.rstrip("/") == "/mcp":
        try:
            actor = identity(request.headers.get("authorization"))
        except HTTPException as e:
            return JSONResponse({"detail":e.detail}, status_code=e.status_code)
        token=claims.set(actor)
        try:
            return await call_next(request)
        finally:
            claims.reset(token)
    return await call_next(request)
