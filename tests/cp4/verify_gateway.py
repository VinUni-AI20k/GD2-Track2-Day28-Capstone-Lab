"""Run from repository root with python -m tests.cp4.verify_gateway."""
import asyncio
import sys
from pathlib import Path
from datetime import datetime, timezone

from dotenv import dotenv_values
from fastapi import HTTPException
from fastapi.testclient import TestClient
from shared.auth import issue_token
from shared.mcp_gateway import Gateway


async def main():
    env = dotenv_values(".env")
    secret = env["JWT_SECRET"]
    gateway = Gateway("http://127.0.0.1:28108", env["AGENT_LLM_KEY"], secret)
    analyst = issue_token("analyst", "analyst", secret, 180)
    viewer = issue_token("viewer", "viewer", secret, 180)
    print(datetime.now(timezone.utc).isoformat(), "LiteLLM MCP / agent virtual key")
    async with gateway.session(analyst) as session:
        names = sorted(tool.name for tool in (await session.list_tools()).tools)
        print("tools/list:", names)
    tools = await gateway.tools(analyst)
    assert len(tools) == 8
    visible = await gateway.tools(viewer)
    assert len(visible) == 6 and "read_erp" not in visible and "create_credit_request" not in visible
    print("PASS role cache: analyst 8, viewer 6")
    for name, args in [("read_crm", {"limit": 1}), ("read_erp", {"limit": 1}),
                       ("search_documents", {"query": "Điều kiện nâng hạn mức tín dụng", "top_k": 1})]:
        result = await gateway.call(analyst, name, args)
        assert result["documents" if name == "search_documents" else "rows"], name
        print("PASS analyst", name)
    try:
        await gateway.call(viewer, "read_erp", {})
    except HTTPException as exc:
        assert exc.status_code == 403
    else:
        raise AssertionError("Expected local 403")
    print("PASS local viewer denied ERP")
    async with gateway.session(viewer) as session:
        for name, args in [("read_erp", {}), ("create_credit_request", {
            "account_id": "C-00000000000000", "requested_vnd": 1,
            "reason": "permission check", "idempotency_key": "cp47-no-write"})]:
            result = await session.call_tool(tools[name].name, args)
            assert result.isError and "403" in str(result.content), name
            print("PASS forwarded viewer denied", name)
    research = Gateway("http://127.0.0.1:28108", env["RESEARCH_LLM_KEY"], secret,
                       servers=("mcp_knowledge",))
    token = issue_token("research-agent", "research", secret, 180)
    async with research.session(token) as session:
        names = {t.name for t in (await session.list_tools()).tools}
        assert names == {"mcp_knowledge-search_documents", "mcp_knowledge-get_document"}, names
        print("PASS research key sees only two Knowledge tools")
    assert len(await research.tools(token)) == 2


def verify_backend():
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services/agent-api"))
    from main import app
    env = dotenv_values(".env")
    with TestClient(app) as client:
        for role in ("viewer", "analyst"):
            auth = client.post("/auth/login", json={"username": role, "password": env[role.upper() + "_PASSWORD"]})
            assert auth.status_code == 200
            headers = {"Authorization": "Bearer " + auth.json()["access_token"]}
            for tool, expected in [("read_crm", 200), ("read_erp", 403 if role == "viewer" else 200),
                                   ("create_credit_request", 403), ("unknown", 404)]:
                r = client.post("/tools/call", headers=headers, json={"tool": tool, "args": {"limit": 1}})
                assert r.status_code == expected, (tool, r.status_code)
                if expected == 200:
                    assert r.json()["result"]["rows"]
            print("PASS API login, /tools/call", role)


if __name__ == "__main__":
    asyncio.run(main())
    verify_backend()
