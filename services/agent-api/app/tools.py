import hashlib
import os
import re
from typing import Any

import httpx
from authz import is_allowed
from langchain_core.tools import tool
from langgraph.types import interrupt
from prometheus_client import Counter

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

MCP_SERVER_BY_TOOL = {
    "describe_dataset": "mcp-data",
    "read_crm": "mcp-data",
    "read_erp": "mcp-data",
    "query_gold": "mcp-data",
    "get_lineage": "mcp-data",
    "search_documents": "mcp-knowledge",
    "get_document": "mcp-knowledge",
    "create_credit_request": "mcp-actions",
}


async def call_mcp_tool(tool_name: str, arguments: dict[str, Any], user_jwt: str) -> Any:
    server = MCP_SERVER_BY_TOOL.get(tool_name, "mcp-data")
    headers = {
        "Authorization": f"Bearer {LITELLM_API_KEY}",
        f"x-mcp-{server}-authorization": f"Bearer {user_jwt}",
        "Content-Type": "application/json",
    }
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(f"{LITELLM_BASE_URL}/mcp", json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
    if "error" in data:
        raise RuntimeError(str(data["error"]))
    return data.get("result", data)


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

    def _denied_tool(name: str):
        @tool(name)
        def _blocked(**_kwargs) -> str:
            """Tool restricted by RBAC."""
            TOOL_DENIED_TOTAL.labels(tool=name, role=role).inc()
            denied_tracker.append(name)
            return f"TỪ CHỐI: Vai trò '{role}' không có quyền gọi công cụ '{name}'."

        return _blocked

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
        res = await call_mcp_tool(
            "create_credit_request",
            {
                "account_id": account_id,
                "requested_vnd": requested_vnd,
                "reason": reason.strip(),
                "idempotency_key": idem_key,
            },
            user_jwt,
        )
        return str(res)

    def _make_mcp_proxy(name: str, doc: str):
        @tool(name)
        async def _proxy(**kwargs) -> str:
            try:
                res = await call_mcp_tool(name, kwargs, user_jwt)
                return str(res)
            except Exception as exc:
                return f"LỖI CÔNG CỤ {name}: {exc}"

        _proxy.__doc__ = doc
        return _proxy

    mcp_specs = {
        "describe_dataset": "Describe available CRM/ERP/Gold datasets.",
        "read_crm": "Read CRM accounts data.",
        "read_erp": "Read ERP orders and credit requests.",
        "query_gold": "Query Gold tables (account_facts, region_summary).",
        "get_lineage": "Get OpenLineage metadata for datasets.",
        "search_documents": "Search internal policy documents.",
        "get_document": "Get full content of a policy document by doc_id.",
    }

    tools = []
    for name, doc in mcp_specs.items():
        tools.append(_make_mcp_proxy(name, doc) if is_allowed(role, name) else _denied_tool(name))

    tools.append(
        create_credit_request if is_allowed(role, "create_credit_request") else _denied_tool("create_credit_request")
    )
    tools.append(run_python if is_allowed(role, "run_python") else _denied_tool("run_python"))
    tools.append(
        ask_research_agent if is_allowed(role, "ask_research_agent") else _denied_tool("ask_research_agent")
    )
    return tools
