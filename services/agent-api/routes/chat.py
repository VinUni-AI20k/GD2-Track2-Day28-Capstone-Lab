import asyncio
from contextlib import asynccontextmanager
from secrets import token_hex
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.types import Command
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel, StrictBool, StringConstraints

from operations import CHATS, SECONDS, sandbox, span
from shared.auth import bearer, current_user
from shared.config import Settings, get_settings
from shared.permissions import STAFF
from workflow import build_graph

router = APIRouter()
ThreadID = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_.-]{1,128}$")]


class Chat(BaseModel):
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)]
    thread_id: ThreadID | None = None


class Resume(BaseModel):
    thread_id: ThreadID
    approve: StrictBool


@asynccontextmanager
async def lifespan(app):
    settings = get_settings()
    app.state.locks = [asyncio.Lock() for _ in range(128)]
    app.state.saver = None
    if not settings.agent_db_password or not settings.agent_db_host:
        # CP4's local login and tool-only mode has no published PostgreSQL port.
        yield
        return
    pool = AsyncConnectionPool(open=False, min_size=1, max_size=5, timeout=10, kwargs={
        "host": settings.agent_db_host, "dbname": "agent", "user": "agent_state",
        "password": settings.agent_db_password.get_secret_value(), "row_factory": dict_row,
        "autocommit": True, "prepare_threshold": 0, "connect_timeout": 5,
    })
    async with pool:
        app.state.saver = AsyncPostgresSaver(pool)
        await app.state.saver.setup()
        yield


class Turn:
    def __init__(self, request: Request, settings: Settings = Depends(get_settings),
                 user: dict = Depends(current_user),
                 credentials: HTTPAuthorizationCredentials = Depends(bearer)):
        self.app = request.app
        self.settings = settings
        self.user = user
        self.token = credentials.credentials
        self.traceparent = request.headers.get("traceparent") or f"00-{token_hex(16)}-{token_hex(8)}-01"

    def graph(self, tid):
        if self.app.state.saver is None:
            raise HTTPException(503, "PostgreSQL checkpoint store not configured")
        key = f"{self.user['sub']}:{tid}"
        graph = build_graph(self.app.state.saver, self.app, self.settings, self.token,
                            self.user["role"], key, self.traceparent)
        return graph, key, {"configurable": {"thread_id": key}}

    async def run(self, body):
        resume = isinstance(body, Resume)
        if resume and self.user["role"] not in STAFF:
            raise HTTPException(403, "Forbidden")
        tid = body.thread_id or uuid4().hex
        graph, key, config = self.graph(tid)
        locks = self.app.state.locks
        outcome = "error"
        try:
            with SECONDS.time(), span("agent-chat", key), span("CHAT"):
                async with locks[hash(key) % len(locks)]:
                    snapshot = await graph.aget_state(config)
                    pending = any(t.interrupts for t in snapshot.tasks)
                    if resume and not snapshot.values:
                        raise HTTPException(404, "Thread not found")
                    if resume != pending:
                        raise HTTPException(409, "Approval pending" if pending else "No pending approval")
                    value = Command(resume=body.approve) if resume else {
                        "messages": [HumanMessage(content=body.message)], "proposal": None,
                        "calls": [], "denied": []}
                    async with asyncio.timeout(180):
                        result = await graph.ainvoke(value, config)
                    pauses = result.get("__interrupt__", ())
                    outcome = "approval_required" if pauses else "done"
                    response = {"thread_id": tid, "status": outcome,
                                "tool_calls": result["calls"], "denied_tools": result["denied"],
                                "answer": result["messages"][-1].content}
                    if pauses:
                        response["interrupt"] = pauses[0].value
                        response["answer"] = pauses[0].value["message"]
                    return response
        except HTTPException:
            raise
        except TimeoutError:
            raise HTTPException(504, "Agent timed out") from None
        except Exception as exc:
            import logging
            logging.getLogger("agent").error("Turn failed: %s", type(exc).__name__)
            raise HTTPException(502, "Could not complete agent turn") from None
        finally:
            CHATS.labels(outcome).inc()


@router.post("/chat")
async def chat(body: Chat, turn: Turn = Depends()):
    return await turn.run(body)


@router.post("/chat/resume")
async def resume(body: Resume, turn: Turn = Depends()):
    return await turn.run(body)


@router.get("/threads/{id}")
async def history(id: ThreadID, turn: Turn = Depends()):
    graph, _, config = turn.graph(id)
    state = await graph.aget_state(config)
    if not state.values:
        raise HTTPException(404, "Thread not found")
    messages = state.values["messages"]
    return {"thread_id": id, "messages": len(messages),
            "checkpoint_id": state.config["configurable"]["checkpoint_id"],
            "last": [{"role": m.type, "content": m.content} for m in messages[-6:]]}


@router.get("/sandbox/probe")
async def probe(user: dict = Depends(current_user), settings: Settings = Depends(get_settings)):
    from operations import authorize
    authorize(user["role"], "run_python")
    return await sandbox(settings)
