import hashlib
import json
import os
import re
from typing import Any, Literal

import httpx
from authz import is_allowed
from langchain_core.tools import StructuredTool, tool
from langgraph.types import interrupt
from mcpgw import McpGatewayError, McpToolError, call_tool
from prometheus_client import Counter
from pydantic import BaseModel, Field

ACCOUNT_ID_RE = re.compile(r"^C-\d+$")

LITELLM_BASE_URL = os.environ.get("LITELLM_BASE_URL", "http://litellm:4000")
LITELLM_API_KEY = os.environ.get("AGENT_LITELLM_KEY", os.environ.get("LITELLM_API_KEY", ""))
SANDBOX_URL = os.environ.get("SANDBOX_URL", "http://sandbox-runner:8000")
SANDBOX_TOKEN = os.environ.get("SANDBOX_TOKEN", "")
RESEARCH_AGENT_URL = os.environ.get("RESEARCH_AGENT_URL", "http://research-agent:28111")
A2A_TOKEN = os.environ.get("A2A_TOKEN", "")

TOOL_DENIED_TOTAL = Counter(
    "day28_agent_tool_denied_total",
    "Denied tool calls by role",
    ["tool", "role"],
)

class DescribeDatasetArgs(BaseModel):
    name: str | None = Field(None, description="Dataset name; omit to list every dataset")


class ReadCrmArgs(BaseModel):
    account_id: str | None = Field(None, description="Customer id, format C-<digits>")
    region: str | None = Field(None, description="Exact region name")
    segment: Literal["sme", "mid", "enterprise"] | None = None
    limit: int | None = Field(None, ge=1, description="Maximum rows")


class ReadErpArgs(BaseModel):
    account_id: str | None = Field(None, description="Customer id, format C-<digits>")
    kind: Literal["orders", "credit_requests"] = "orders"
    status: str | None = Field(
        None,
        description="orders: draft, confirmed, paid; credit_requests: submitted, approved, rejected",
    )
    limit: int | None = Field(None, ge=1, description="Maximum rows")


class QueryGoldArgs(BaseModel):
    view: Literal["account_facts", "region_summary"]
    account_id: str | None = Field(None, description="Customer id; only valid with account_facts")


class GetLineageArgs(BaseModel):
    limit: int = Field(10, ge=1, description="Maximum events, newest first")


class SearchDocumentsArgs(BaseModel):
    query: str = Field(description="Question or keywords, in Vietnamese")
    top_k: int = Field(5, ge=1, le=20)
    category: Literal["credit", "order", "data", "ops", "privacy", "agent", "vendor"] | None = None


class GetDocumentArgs(BaseModel):
    doc_id: str = Field(description="Document id, format DOC-<GROUP>-<NN>")


# Arguments follow the MCP table in docs/API-SPEC.md.
MCP_TOOL_SPECS: dict[str, tuple[type[BaseModel], str]] = {
    "describe_dataset": (DescribeDatasetArgs, "Describe available CRM/ERP/Gold datasets."),
    "read_crm": (ReadCrmArgs, "Read CRM accounts: name, region, segment, status, credit limit."),
    "read_erp": (ReadErpArgs, "Read ERP orders or credit requests."),
    "query_gold": (
        QueryGoldArgs,
        "Query published Gold: confirmed revenue and order counts per account, or totals per region. "
        "Results include gold_version.",
    ),
    "get_lineage": (GetLineageArgs, "Get recent OpenLineage events showing where Gold data came from."),
    "search_documents": (SearchDocumentsArgs, "Search internal policy documents by meaning."),
    "get_document": (GetDocumentArgs, "Get the full content of a policy document by doc_id."),
}


async def call_mcp_tool(tool_name: str, arguments: dict[str, Any], user_jwt: str) -> Any:
    return await call_tool(LITELLM_BASE_URL, LITELLM_API_KEY, user_jwt, tool_name, arguments)


async def call_sandbox(code: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {SANDBOX_TOKEN}"}
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(f"{SANDBOX_URL}/run", json={"code": code}, headers=headers)
        resp.raise_for_status()
        return resp.json()


async def call_research_agent(question: str) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {A2A_TOKEN}"}
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            f"{RESEARCH_AGENT_URL}/tasks",
            json={"question": question},
            headers=headers,
        )
        resp.raise_for_status()
        return resp.json()


def build_tools_for_user(
    user_claims: dict[str, Any],
    user_jwt: str,
    thread_key: str,
    denied_tracker: list[str],
) -> list:
    role = user_claims["role"]

    def _deny(name: str) -> str:
        TOOL_DENIED_TOTAL.labels(tool=name, role=role).inc()
        denied_tracker.append(name)
        return f"TỪ CHỐI: Vai trò '{role}' không có quyền gọi công cụ '{name}'."

    def _denied_tool(name: str):
        @tool(name)
        def _blocked(**_kwargs) -> str:
            """Tool restricted by RBAC."""
            return _deny(name)

        return _blocked

    async def _call_mcp(name: str, arguments: dict[str, Any]) -> str:
        try:
            return json.dumps(await call_mcp_tool(name, arguments, user_jwt), ensure_ascii=False)
        except McpToolError as exc:
            return _deny(name) if exc.forbidden else f"LỖI CÔNG CỤ {name}: {exc}"
        except McpGatewayError as exc:
            return f"LỖI CÔNG CỤ {name}: {exc}"

    @tool
    async def run_python(code: str) -> str:
        """Execute isolated Python code in sandbox-runner (no network, read-only rootfs)."""
        try:
            res = await call_sandbox(code)
            return str(res)
        except Exception as exc:
            return f"LỖI SANDBOX: {exc}"

    @tool
    async def ask_research_agent(question: str) -> str:
        """Ask the A2A research-agent to search policy documents and cite [DOC-...] sources."""
        try:
            res = await call_research_agent(question)
            return str(res)
        except Exception as exc:
            return f"LỖI RESEARCH AGENT: {exc}"

    @tool
    async def create_credit_request(account_id: str, requested_vnd: int, reason: str) -> str:
        """Create an ERP credit limit increase request (requires human approval)."""
        if not ACCOUNT_ID_RE.match(account_id) or requested_vnd <= 0 or not reason.strip():
            return "THAM SỐ KHÔNG HỢP LỆ: Cần account_id dạng C-<số>, requested_vnd > 0 và lý do."

        decision = interrupt(
            {
                "action": "create_credit_request",
                "account_id": account_id,
                "requested_vnd": requested_vnd,
                "reason": reason.strip(),
                "message": f"Duyệt yêu cầu tăng hạn mức {requested_vnd:,} VND cho {account_id}?",
            }
        )
        if not isinstance(decision, dict) or not decision.get("approved"):
            return "Người duyệt đã từ chối yêu cầu."

        raw_key = f"{thread_key}:{account_id}:{requested_vnd}:{reason.strip()}"
        idem_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:32]
        return await _call_mcp(
            "create_credit_request",
            {
                "account_id": account_id,
                "requested_vnd": requested_vnd,
                "reason": reason.strip(),
                "idempotency_key": idem_key,
            },
        )

    def _make_mcp_proxy(name: str, args_schema: type[BaseModel], doc: str):
        async def _proxy(**kwargs) -> str:
            # Let the server apply its own defaults for arguments the model left out.
            return await _call_mcp(name, {k: v for k, v in kwargs.items() if v is not None})

        return StructuredTool.from_function(
            coroutine=_proxy, name=name, description=doc, args_schema=args_schema
        )

    tools = []
    for name, (args_schema, doc) in MCP_TOOL_SPECS.items():
        tools.append(
            _make_mcp_proxy(name, args_schema, doc) if is_allowed(role, name) else _denied_tool(name)
        )

    tools.append(
        create_credit_request if is_allowed(role, "create_credit_request") else _denied_tool("create_credit_request")
    )
    tools.append(run_python if is_allowed(role, "run_python") else _denied_tool("run_python"))
    tools.append(
        ask_research_agent if is_allowed(role, "ask_research_agent") else _denied_tool("ask_research_agent")
    )
    return tools
