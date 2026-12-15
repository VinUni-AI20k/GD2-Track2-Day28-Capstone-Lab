"""Read-only gateway and local tools. ERP submission is confined to the approval node."""
import os
from contextlib import contextmanager

import httpx
from fastapi import HTTPException
from prometheus_client import Counter, Histogram

from shared.mcp_gateway import Gateway
from shared.permissions import require_tool
from shared.research import ask_research_agent

CHATS = Counter("day28_agent_chats", "Agent turns", ["outcome"])
SECONDS = Histogram("day28_agent_chat_seconds", "Agent latency", buckets=(1, 2, 5, 10, 20, 30, 60, 120))
DENIED = Counter("day28_agent_tool_denied", "Rejected calls", ["tool", "role"])


@contextmanager
def span(name, thread=None):
    if not os.getenv("LANGFUSE_PUBLIC_KEY") or not os.getenv("LANGFUSE_SECRET_KEY"):
        yield
        return
    from langfuse import get_client
    with get_client().start_as_current_span(name=name) as observation:
        if thread:
            observation.update_trace(name="agent-chat", session_id=thread)
        yield


def authorize(role, name):
    try:
        require_tool(role, name)
    except HTTPException as exc:
        if exc.status_code == 403:
            DENIED.labels(name, role).inc()
        raise


def get_gateway(app, settings):
    if not settings.agent_llm_key:
        raise HTTPException(503, "Agent gateway not configured")
    if not hasattr(app.state, "gateway"):
        app.state.gateway = Gateway(settings.litellm_url, settings.agent_llm_key.get_secret_value(),
                                    settings.jwt_secret.get_secret_value())
    return app.state.gateway


async def sandbox(settings, code=None):
    if not settings.sandbox_token:
        raise HTTPException(503, "Sandbox not configured")
    headers = {"Authorization": "Bearer " + settings.sandbox_token.get_secret_value()}
    async with httpx.AsyncClient(base_url=settings.sandbox_url, headers=headers,
                                 timeout=30, trust_env=False) as client:
        r = await client.get("/probe") if code is None else await client.post("/run", json={"code": code})
        r.raise_for_status()
        return r.json()


async def invoke(app, settings, token, role, name, args, traceparent=None):
    authorize(role, name)
    if name == "create_credit_request":
        raise HTTPException(403, "Credit requests require approval through chat")
    with span("TOOL " + name):
        if name == "run_python":
            code = args.get("code")
            if set(args) != {"code"} or not isinstance(code, str) or not 1 <= len(code) <= 8000:
                raise HTTPException(422, "Invalid Python input")
            return await sandbox(settings, code)
        if name == "ask_research_agent":
            question = args.get("question")
            if not isinstance(question, str) or not 1 <= len(question.strip()) <= 2000:
                raise HTTPException(422, "Invalid question")
            if not settings.a2a_token:
                raise HTTPException(503, "A2A not configured")
            return await ask_research_agent(question, settings.research_url,
                                            settings.a2a_token.get_secret_value())
        gateway = get_gateway(app, settings)
        return await gateway.call(token, name, args, traceparent)
