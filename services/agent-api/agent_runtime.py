"""LangGraph agent runtime, Postgres checkpointer, W3C traceparent, and Langfuse tracing."""

from __future__ import annotations

import logging
import os
import secrets
from contextlib import contextmanager
from typing import Any, Iterator

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from mcp_client import MCPGatewayClient
from prompts import AGENT_SYSTEM_PROMPT, EMPTY_SYNTHESIS_NUDGE
from shared.auth import UserClaims, normalize_tool_name, redact_secrets
from tools import TurnTracker, build_agent_tools

logger = logging.getLogger("agent-api.runtime")

LITELLM_BASE_URL = os.environ.get("LITELLM_BASE_URL", "http://litellm:4000").rstrip("/")
LLM_MODEL_ALIAS = os.environ.get("AGENT_LLM_MODEL", "llm")
AGENT_MAX_TOKENS = int(os.environ.get("AGENT_MAX_TOKENS", "4096"))
AGENT_TEMPERATURE = float(os.environ.get("AGENT_TEMPERATURE", "0"))


def _create_langgraph_agent(model: Any, tools: list[Any], checkpointer: Any) -> Any:
    """Use langchain.agents.create_agent when available, else langgraph.prebuilt.create_react_agent."""
    try:
        from langchain.agents import create_agent  # type: ignore

        return create_agent(
            model=model,
            tools=tools,
            system_prompt=AGENT_SYSTEM_PROMPT,
            checkpointer=checkpointer,
        )
    except Exception:
        from langgraph.prebuilt import create_react_agent  # type: ignore

        return create_react_agent(
            model=model,
            tools=tools,
            prompt=AGENT_SYSTEM_PROMPT,
            checkpointer=checkpointer,
        )


def _generate_traceparent() -> tuple[str, str]:
    """Generate a W3C traceparent header and its 32-hex trace_id for Langfuse + LiteLLM correlation."""
    trace_id = secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    return trace_id, f"00-{trace_id}-{span_id}-01"


class LangfuseTracer:
    """Thin optional wrapper around Langfuse SDK with strict secret redaction."""

    def __init__(self) -> None:
        self._client: Any | None = None
        pub = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
        sec = os.environ.get("LANGFUSE_SECRET_KEY", "")
        host = os.environ.get("LANGFUSE_HOST", "")
        if pub and sec and host:
            try:
                from langfuse import Langfuse  # type: ignore

                self._client = Langfuse(public_key=pub, secret_key=sec, host=host)
                logger.info("Langfuse tracing enabled (%s)", host)
            except Exception as exc:
                logger.warning("Langfuse init failed (%s); continuing without trace export", redact_secrets(str(exc)))

    @contextmanager
    def start_chat_trace(
        self,
        trace_id: str,
        session_id: str,
        user_id: str,
        input_text: str,
    ) -> Iterator[Any]:
        if self._client is None:
            yield None
            return
        trace = None
        chat_span = None
        try:
            trace = self._client.trace(
                id=trace_id,
                name="agent-chat",
                session_id=session_id,
                user_id=user_id,
                input=redact_secrets(input_text),
            )
            chat_span = trace.span(name="CHAT", input=redact_secrets(input_text))
            yield trace
        finally:
            if chat_span is not None:
                try:
                    chat_span.end()
                except Exception:
                    pass
            try:
                self._client.flush()
            except Exception:
                pass

    def record_tool_span(
        self,
        trace: Any,
        tool_name: str,
        args: dict[str, Any],
        output: Any,
        error: str | None,
    ) -> None:
        if trace is None:
            return
        try:
            safe_args = {k: redact_secrets(str(v)) for k, v in args.items()}
            span = trace.span(
                name=f"TOOL:{tool_name}",
                input=safe_args,
                output=redact_secrets(str(output)) if output is not None else None,
                level="ERROR" if error else "DEFAULT",
                status_message=redact_secrets(error) if error else None,
            )
            span.end()
        except Exception:
            pass


class AgentRuntime:
    """Holds Postgres checkpointer, MCP client, Langfuse tracer, and invokes LangGraph turns."""

    def __init__(
        self,
        mcp_client: MCPGatewayClient | None = None,
        model_factory: Any | None = None,
        checkpointer: Any | None = None,
    ) -> None:
        self.mcp_client = mcp_client or MCPGatewayClient()
        self._model_factory = model_factory
        self.checkpointer = checkpointer
        self._pool: Any | None = None
        self.tracer = LangfuseTracer()

    def startup(self) -> None:
        """Initialize PostgresSaver checkpointer (or MemorySaver when explicitly allowed for tests)."""
        if self.checkpointer is not None:
            return

        db_url = os.environ.get("AGENT_DB_URL", "").strip()
        allow_memory = os.environ.get("ALLOW_INMEMORY_CHECKPOINTER", "false").lower() == "true"

        if db_url:
            from langgraph.checkpoint.postgres import PostgresSaver  # type: ignore
            from psycopg_pool import ConnectionPool  # type: ignore

            self._pool = ConnectionPool(
                conninfo=db_url,
                max_size=int(os.environ.get("AGENT_DB_POOL_MAX", "10")),
                kwargs={"autocommit": True, "prepare_threshold": 0},
            )
            saver = PostgresSaver(self._pool)
            saver.setup()
            self.checkpointer = saver
            logger.info("Initialized PostgresSaver checkpointer")
        elif allow_memory:
            self.checkpointer = MemorySaver()
            logger.warning("Using in-memory checkpointer (ALLOW_INMEMORY_CHECKPOINTER=true)")
        else:
            raise RuntimeError("AGENT_DB_URL is required for persistent Postgres checkpointing")

    def shutdown(self) -> None:
        if self._pool is not None:
            try:
                self._pool.close()
            except Exception:
                pass
            self._pool = None

    def _build_model(self, traceparent: str) -> Any:
        if self._model_factory is not None:
            return self._model_factory(traceparent)

        api_key = (
            os.environ.get("AGENT_LITELLM_API_KEY")
            or os.environ.get("LITELLM_API_KEY")
            or os.environ.get("LITELLM_MASTER_KEY")
            or "missing-key"
        )
        return ChatOpenAI(
            model=LLM_MODEL_ALIAS,
            base_url=f"{LITELLM_BASE_URL}/v1",
            api_key=api_key,
            temperature=AGENT_TEMPERATURE,
            max_tokens=AGENT_MAX_TOKENS,
            default_headers={"traceparent": traceparent},
        )

    @staticmethod
    def _extract_text_content(message: BaseMessage) -> str:
        content = getattr(message, "content", "")
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                elif isinstance(item, dict) and item.get("type") == "text":
                    parts.append(str(item.get("text", "")))
            return "\n".join(p for p in parts if p).strip()
        return str(content or "").strip()

    @staticmethod
    def _extract_interrupt(result: dict[str, Any], agent: Any = None, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
        interrupts = result.get("__interrupt__") if isinstance(result, dict) else None
        if interrupts:
            first = interrupts[0]
            val = getattr(first, "value", first)
            return val if isinstance(val, dict) else {"message": str(val)}

        # In LangGraph 0.3.x, interrupts are also recorded on graph state tasks
        if agent is not None and config is not None:
            try:
                snapshot = agent.get_state(config)
                for task in getattr(snapshot, "tasks", ()) or ():
                    task_interrupts = getattr(task, "interrupts", ()) or ()
                    if task_interrupts:
                        val = getattr(task_interrupts[0], "value", task_interrupts[0])
                        return val if isinstance(val, dict) else {"message": str(val)}
            except Exception:
                pass
        return None

    @classmethod
    def _extract_final_answer(cls, result: dict[str, Any]) -> str:
        messages = result.get("messages") or []
        for msg in reversed(messages):
            if isinstance(msg, AIMessage):
                text = cls._extract_text_content(msg)
                if text:
                    return text
        return ""

    @staticmethod
    def _dedupe_tool_calls(names: list[str]) -> list[str]:
        seen: list[str] = []
        for raw in names:
            short = normalize_tool_name(raw)
            if short not in seen:
                seen.append(short)
        return seen

    def invoke_turn(
        self,
        claims: UserClaims,
        thread_id: str,
        payload: Any,
        on_tool_denied: Any | None = None,
        trace_input: str = "",
    ) -> dict[str, Any]:
        """Run a /chat or /chat/resume turn and return normalized API fields."""
        if self.checkpointer is None:
            self.startup()

        thread_key = f"{claims.sub}:{thread_id}"
        trace_id, traceparent = _generate_traceparent()
        config = {"configurable": {"thread_id": thread_key}}

        with self.tracer.start_chat_trace(
            trace_id=trace_id,
            session_id=thread_key,
            user_id=claims.sub,
            input_text=trace_input,
        ) as trace:
            tracker = TurnTracker(
                on_tool_denied=on_tool_denied,
                on_tool_span=lambda name, args, out, err: self.tracer.record_tool_span(
                    trace, name, args, out, err
                ),
            )
            tools = build_agent_tools(
                claims=claims,
                thread_key=thread_key,
                mcp_client=self.mcp_client,
                tracker=tracker,
                traceparent=traceparent,
            )
            model = self._build_model(traceparent)
            agent = _create_langgraph_agent(model=model, tools=tools, checkpointer=self.checkpointer)

            result = agent.invoke(payload, config=config)
            interrupt_payload = self._extract_interrupt(result, agent=agent, config=config)
            if interrupt_payload is not None:
                return {
                    "thread_id": thread_id,
                    "status": "approval_required",
                    "answer": "",
                    "tool_calls": self._dedupe_tool_calls(tracker.tool_calls),
                    "denied_tools": tracker.denied_tools,
                    "interrupt": interrupt_payload,
                }

            answer = self._extract_final_answer(result)
            if not answer:
                # Model exhausted tokens on hidden reasoning: nudge once to synthesize final answer
                logger.info("Empty answer on thread %s; sending synthesis nudge", thread_id)
                result = agent.invoke(
                    {"messages": [HumanMessage(content=EMPTY_SYNTHESIS_NUDGE)]},
                    config=config,
                )
                answer = self._extract_final_answer(result)

            if trace is not None:
                try:
                    trace.update(output=redact_secrets(answer))
                except Exception:
                    pass

            return {
                "thread_id": thread_id,
                "status": "done",
                "answer": answer,
                "tool_calls": self._dedupe_tool_calls(tracker.tool_calls),
                "denied_tools": tracker.denied_tools,
                "interrupt": None,
            }

    def chat(
        self,
        claims: UserClaims,
        thread_id: str,
        message: str,
        on_tool_denied: Any | None = None,
    ) -> dict[str, Any]:
        return self.invoke_turn(
            claims=claims,
            thread_id=thread_id,
            payload={"messages": [HumanMessage(content=message)]},
            on_tool_denied=on_tool_denied,
            trace_input=message,
        )

    def resume(
        self,
        claims: UserClaims,
        thread_id: str,
        approve: bool,
        on_tool_denied: Any | None = None,
    ) -> dict[str, Any]:
        return self.invoke_turn(
            claims=claims,
            thread_id=thread_id,
            payload=Command(resume={"approved": approve, "by": claims.sub}),
            on_tool_denied=on_tool_denied,
            trace_input=f"resume:approve={approve}",
        )

    def get_thread_state(self, claims: UserClaims, thread_id: str) -> dict[str, Any] | None:
        """Read checkpoint state strictly scoped to '<sub_claim>:<thread_id>'."""
        if self.checkpointer is None:
            self.startup()

        thread_key = f"{claims.sub}:{thread_id}"
        config = {"configurable": {"thread_id": thread_key}}
        checkpoint_tuple = self.checkpointer.get_tuple(config)
        if checkpoint_tuple is None:
            return None

        checkpoint = checkpoint_tuple.checkpoint or {}
        channel_values = checkpoint.get("channel_values") or {}
        messages = channel_values.get("messages") or []

        last_items: list[dict[str, str]] = []
        for msg in messages[-6:]:
            role = getattr(msg, "type", msg.__class__.__name__.lower())
            text = self._extract_text_content(msg)
            last_items.append({"role": role, "content": text[:500]})

        return {
            "thread_id": thread_id,
            "messages": len(messages),
            "checkpoint_id": str(checkpoint.get("id", "")),
            "last": last_items,
        }
