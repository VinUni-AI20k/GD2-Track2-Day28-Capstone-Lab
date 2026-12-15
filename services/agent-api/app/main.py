import hmac
import os
import time
from contextlib import asynccontextmanager
from typing import Any

from authz import AuthError, ForbiddenError, issue_token, require, verify_token
from fastapi import FastAPI, Header, HTTPException, Response
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.prebuilt import create_react_agent
from langgraph.types import Command
from mcpgw import McpGatewayError, McpToolError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field

from app.prompts import SYSTEM_PROMPT
from app.tools import (
    LITELLM_API_KEY,
    LITELLM_BASE_URL,
    TOOL_DENIED_TOTAL,
    build_tools_for_user,
    call_mcp_tool,
    call_research_agent,
    call_sandbox,
)

AGENT_CHATS_TOTAL = Counter(
    "day28_agent_chats_total",
    "Total agent chat requests",
    ["outcome"],
)
AGENT_CHAT_SECONDS = Histogram(
    "day28_agent_chat_seconds",
    "Latency of agent chat requests",
)

_pool: AsyncConnectionPool | None = None
_checkpointer: AsyncPostgresSaver | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _pool, _checkpointer
    dsn = os.environ.get("AGENT_STATE_PG_DSN", "")
    if dsn:
        _pool = AsyncConnectionPool(
            conninfo=dsn,
            max_size=10,
            open=False,
            # setup() runs CREATE INDEX CONCURRENTLY, which cannot run inside a transaction.
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        )
        await _pool.open()
        _checkpointer = AsyncPostgresSaver(_pool)
        await _checkpointer.setup()
    yield
    if _pool is not None:
        await _pool.close()


app = FastAPI(title="agent-api", lifespan=lifespan)


class LoginRequest(BaseModel):
    username: str
    password: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: str = Field(..., min_length=1, max_length=128)


class ResumeRequest(BaseModel):
    thread_id: str = Field(..., min_length=1, max_length=128)
    approve: bool


class ToolCallRequest(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)


def _auth_user(authorization: str | None) -> tuple[dict[str, Any], str]:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    token = authorization.split(" ", 1)[1].strip()
    try:
        claims = verify_token(token)
    except AuthError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ForbiddenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return claims, token


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "agent-api"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/auth/login")
def login(req: LoginRequest) -> dict[str, str]:
    users = {
        "analyst": (os.environ.get("ANALYST_PASSWORD", ""), "analyst"),
        "viewer": (os.environ.get("VIEWER_PASSWORD", ""), "viewer"),
    }
    entry = users.get(req.username)
    if not entry or not entry[0] or not hmac.compare_digest(req.password, entry[0]):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = issue_token(sub=req.username, role=entry[1], ttl=3600)
    return {"access_token": token, "token_type": "bearer", "role": entry[1]}


@app.post("/tools/call")
async def direct_tool_call(
    req: ToolCallRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims, token = _auth_user(authorization)
    role = claims["role"]
    try:
        require(role, req.tool)
    except ForbiddenError as exc:
        TOOL_DENIED_TOTAL.labels(tool=req.tool, role=role).inc()
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    if req.tool == "run_python":
        return {"tool": req.tool, "result": await call_sandbox(req.args.get("code", ""))}
    if req.tool == "ask_research_agent":
        return {"tool": req.tool, "result": await call_research_agent(req.args.get("question", ""))}
    try:
        return {"tool": req.tool, "result": await call_mcp_tool(req.tool, req.args, token)}
    except McpToolError as exc:
        if exc.forbidden:
            TOOL_DENIED_TOTAL.labels(tool=req.tool, role=role).inc()
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except McpGatewayError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


async def _run_agent_turn(
    claims: dict[str, Any],
    token: str,
    thread_id: str,
    input_payload: Any,
) -> dict[str, Any]:
    start = time.perf_counter()
    thread_key = f"{claims['sub']}:{thread_id}"
    denied_tracker: list[str] = []

    llm = ChatOpenAI(
        model="llm",
        base_url=f"{LITELLM_BASE_URL}/v1",
        api_key=LITELLM_API_KEY or "dummy",
        max_tokens=2048,
        temperature=0,
    )
    tools = build_tools_for_user(claims, token, thread_key, denied_tracker)
    agent = create_react_agent(
        llm,
        tools=tools,
        prompt=SYSTEM_PROMPT,
        checkpointer=_checkpointer,
    )
    config = {"configurable": {"thread_id": thread_key}}

    try:
        result = await agent.ainvoke(input_payload, config=config)
        state = await agent.aget_state(config)
        if state.tasks and state.tasks[0].interrupts:
            AGENT_CHATS_TOTAL.labels(outcome="approval_required").inc()
            return {
                "status": "approval_required",
                "interrupt": state.tasks[0].interrupts[0].value,
            }

        messages = result.get("messages", [])
        answer = messages[-1].content if messages else ""
        tool_calls = [
            tc["name"]
            for m in messages
            for tc in (getattr(m, "tool_calls", None) or [])
        ]
        AGENT_CHATS_TOTAL.labels(outcome="done").inc()
        return {
            "status": "done",
            "answer": answer,
            "tool_calls": tool_calls,
            "denied_tools": denied_tracker,
        }
    except Exception as exc:
        AGENT_CHATS_TOTAL.labels(outcome="error").inc()
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    finally:
        AGENT_CHAT_SECONDS.observe(time.perf_counter() - start)


@app.post("/chat")
async def chat(
    req: ChatRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims, token = _auth_user(authorization)
    return await _run_agent_turn(
        claims,
        token,
        req.thread_id,
        {"messages": [("user", req.message)]},
    )


@app.post("/chat/resume")
async def chat_resume(
    req: ResumeRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims, token = _auth_user(authorization)
    if claims["role"] not in ("analyst", "admin"):
        raise HTTPException(status_code=403, detail="Only analyst or admin can approve")
    return await _run_agent_turn(
        claims,
        token,
        req.thread_id,
        Command(resume={"approved": req.approve, "by": claims["sub"]}),
    )
