import hmac
import logging
import os
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

import httpx
from authz import AuthError, ForbiddenError, issue_token, require, verify_token
from fastapi import FastAPI, Header, HTTPException, Response
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.prebuilt import create_react_agent
from langgraph.types import Command
from mcpgw import McpGatewayError, McpToolError
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, Field, ValidationError

from app import tracing
from app.prompts import SYSTEM_PROMPT
from app.safety import clean_answer, redact
from app.tools import (
    LITELLM_API_KEY,
    LITELLM_BASE_URL,
    TOOL_DENIED_TOTAL,
    TOOL_SPECS,
    build_tools_for_user,
    call_mcp_tool,
    call_research_agent,
    call_sandbox,
    probe_sandbox,
)

AGENT_CHATS_TOTAL = Counter(
    "day28_agent_chats_total",
    "Total agent chat requests",
    ["outcome"],
)
AGENT_CHAT_SECONDS = Histogram(
    "day28_agent_chat_seconds",
    "Latency of agent chat requests",
    buckets=(0.5, 1, 2, 3, 5, 8, 12, 20, 30, 60, 120),
)
LOG = logging.getLogger("uvicorn.error")
NUDGE = "nudge"  # name of the follow-up message sent when the model returned an empty answer

_checkpointer: AsyncPostgresSaver | None = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global _checkpointer
    async with AsyncConnectionPool(
        conninfo=os.environ["AGENT_STATE_PG_DSN"],
        max_size=10,
        open=False,
        # setup() runs CREATE INDEX CONCURRENTLY, which cannot run inside a transaction.
        kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
        # Replace connections that died while Postgres restarted.
        check=AsyncConnectionPool.check_connection,
    ) as pool:
        _checkpointer = AsyncPostgresSaver(pool)
        await _checkpointer.setup()
        tracing.start()
        yield
        tracing.stop()


app = FastAPI(title="agent-api", lifespan=lifespan)


class LoginRequest(BaseModel):
    username: str
    password: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)
    thread_id: str | None = Field(None, min_length=1, max_length=128)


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
    password, role = users.get(req.username, ("", ""))
    if not password or not hmac.compare_digest(req.password.encode(), password.encode()):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    token = issue_token(sub=req.username, role=role, ttl=3600)
    return {"access_token": token, "token_type": "bearer", "role": role}


@app.post("/tools/call")
async def direct_tool_call(
    req: ToolCallRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims, token = _auth_user(authorization)
    role = claims["role"]
    if req.tool not in TOOL_SPECS:
        raise HTTPException(status_code=404, detail=f"Unknown tool: {req.tool}")
    try:
        require(role, req.tool)
    except ForbiddenError as exc:
        TOOL_DENIED_TOTAL.labels(tool=req.tool, role=role).inc()
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    try:
        if req.tool in ("run_python", "ask_research_agent"):
            args = TOOL_SPECS[req.tool][0].model_validate(req.args)
            if req.tool == "run_python":
                return {"tool": req.tool, "result": await call_sandbox(args.code)}
            return {"tool": req.tool, "result": await call_research_agent(args.question)}
        return {"tool": req.tool, "result": await call_mcp_tool(req.tool, req.args, token)}
    except ValidationError as exc:
        detail = exc.errors(include_url=False, include_context=False, include_input=False)
        raise HTTPException(status_code=400, detail=detail) from exc
    except McpToolError as exc:
        if exc.forbidden:
            TOOL_DENIED_TOTAL.labels(tool=req.tool, role=role).inc()
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except (McpGatewayError, httpx.HTTPError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail=redact(str(exc))) from exc


@app.get("/sandbox/probe")
async def sandbox_probe(authorization: str | None = Header(default=None)) -> dict[str, Any]:
    _auth_user(authorization)
    try:
        return await probe_sandbox()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Sandbox unavailable: {exc}") from exc


def _thread_config(sub: str, thread_id: str) -> dict[str, Any]:
    return {"configurable": {"thread_id": f"{sub}:{thread_id}"}}


async def _load_thread(config: dict[str, Any]) -> tuple[str, list[AnyMessage]] | None:
    """Return (checkpoint_id, messages), or None when this user has no such thread."""
    saved = await _checkpointer.aget_tuple(config)
    if saved is None:
        return None
    messages = saved.checkpoint["channel_values"].get("messages", [])
    return saved.config["configurable"]["checkpoint_id"], messages


def _text(message: AnyMessage) -> str:
    content = message.content
    if isinstance(content, str):
        return content
    return "".join(part if isinstance(part, str) else part.get("text", "") for part in content)


def _turn_messages(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Messages since the user's latest question, so earlier turns do not leak into tool_calls."""
    for index in range(len(messages) - 1, -1, -1):
        if isinstance(messages[index], HumanMessage) and messages[index].name != NUDGE:
            return messages[index + 1 :]
    return messages


def _build_agent(
    claims: dict[str, Any], token: str, thread_key: str, denied: list[str], user_text: str
):
    llm = ChatOpenAI(
        model="llm",
        base_url=f"{LITELLM_BASE_URL}/v1",
        api_key=LITELLM_API_KEY or "dummy",
        max_tokens=4096,
        temperature=0,
        timeout=120,
    )
    return create_react_agent(
        llm,
        tools=build_tools_for_user(claims, token, thread_key, denied, user_text),
        prompt=SYSTEM_PROMPT,
        checkpointer=_checkpointer,
    )


async def _run_agent_turn(
    claims: dict[str, Any],
    token: str,
    thread_id: str,
    message: str | None = None,
    approve: bool | None = None,
) -> dict[str, Any]:
    """Run a new user message, or answer the pending approval when `approve` is set."""
    config = _thread_config(claims["sub"], thread_id)
    thread_key = config["configurable"]["thread_id"]
    denied: list[str] = []

    def _reply(status: str, answer: str, messages: list[AnyMessage], **extra: Any) -> dict[str, Any]:
        calls = [
            call["name"]
            for m in _turn_messages(messages)
            if isinstance(m, AIMessage)
            for call in m.tool_calls
        ]
        return {
            "thread_id": thread_id,
            "status": status,
            "answer": answer,
            "tool_calls": calls,
            "denied_tools": list(dict.fromkeys(denied)),
            **extra,
        }

    saved = await _load_thread(config)
    history = saved[1] if saved else []
    user_text = "\n".join([_text(m) for m in history if isinstance(m, HumanMessage)] + [message or ""])
    agent = _build_agent(claims, token, thread_key, denied, user_text)
    pending = (await agent.aget_state(config)).interrupts if saved else ()

    if approve is not None:
        if not pending:
            raise HTTPException(status_code=409, detail="No request is waiting for approval in this thread")
        # One decision answers one request, even if the model proposed several at once.
        payload: Any = Command(resume={pending[0].id: {"approved": approve, "by": claims["sub"]}})
    elif pending:
        # The graph is paused inside a tool call; a new message would corrupt the history.
        answer = "Hội thoại đang có một yêu cầu chờ duyệt. Hãy duyệt hoặc từ chối trước khi hỏi tiếp."
        return _reply("approval_required", answer, history, interrupt=pending[0].value)
    else:
        payload = {"messages": [HumanMessage(message)]}

    trace_input = message if approve is None else {"approve": approve}
    with tracing.turn(claims["sub"], thread_key, claims["role"], trace_input) as root:
        with tracing.span("chat", input=trace_input) as current:
            await agent.ainvoke(payload, config=config)
            state = await agent.aget_state(config)
            if not state.interrupts and not _text(state.values["messages"][-1]).strip():
                # Reasoning models can spend the whole budget and return nothing.
                nudge = HumanMessage("Hãy tổng hợp câu trả lời từ các kết quả ở trên.", name=NUDGE)
                await agent.ainvoke({"messages": [nudge]}, config=config)
                state = await agent.aget_state(config)
            messages = state.values["messages"]
            if state.interrupts:
                request = state.interrupts[0].value
                reply = _reply("approval_required", request["message"], messages, interrupt=request)
            else:
                reply = _reply("done", clean_answer(_text(messages[-1])), messages)
            current.update(output=reply["answer"])
        tracing.finish(root, reply)
    return reply


async def _measured_turn(*args: Any, **kwargs: Any) -> dict[str, Any]:
    start = time.perf_counter()
    outcome = "error"
    try:
        reply = await _run_agent_turn(*args, **kwargs)
        outcome = "ok"
        return reply
    except HTTPException:
        outcome = ""  # the caller's mistake (nothing to approve), not an agent failure
        raise
    except Exception as exc:
        LOG.error("Agent turn failed: %s: %s", type(exc).__name__, redact(str(exc)))
        raise HTTPException(status_code=500, detail="Agent failed; see agent-api logs") from exc
    finally:
        if outcome:
            AGENT_CHATS_TOTAL.labels(outcome=outcome).inc()
            AGENT_CHAT_SECONDS.observe(time.perf_counter() - start)


@app.post("/chat")
async def chat(
    req: ChatRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims, token = _auth_user(authorization)
    return await _measured_turn(claims, token, req.thread_id or uuid.uuid4().hex, message=req.message)


@app.post("/chat/resume")
async def chat_resume(
    req: ResumeRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims, token = _auth_user(authorization)
    if claims["role"] not in ("analyst", "admin"):
        raise HTTPException(status_code=403, detail="Only analyst or admin can approve")
    return await _measured_turn(claims, token, req.thread_id, approve=req.approve)


@app.get("/threads/{thread_id}")
async def get_thread(
    thread_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    claims, _ = _auth_user(authorization)
    saved = await _load_thread(_thread_config(claims["sub"], thread_id))
    if saved is None:
        raise HTTPException(status_code=404, detail="Thread not found")
    checkpoint_id, messages = saved
    return {
        "thread_id": thread_id,
        "messages": len(messages),
        "checkpoint_id": checkpoint_id,
        "last": [{"role": m.type, "content": clean_answer(_text(m))[:1000]} for m in messages[-5:]],
    }
