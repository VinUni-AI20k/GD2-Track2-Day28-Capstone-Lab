"""Persist only conversation state. Each resumed invocation uses fresh request credentials."""
import re
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, BaseMessage
from langgraph.graph import END, START, StateGraph, add_messages
from langgraph.types import interrupt

from assistant_agent import answer_read
from credit import intent_key, is_write, proposal
from operations import DENIED, authorize, get_gateway, span
from shared.permissions import TOOL_ROLES


class State(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    calls: list[str]
    denied: list[str]
    proposal: dict | None


def done(text, calls=None, denied=None):
    return {"messages": [AIMessage(content=text)], "calls": calls or [],
            "denied": denied or [], "proposal": None}


def build_graph(checkpointer, app, settings, token, role, thread, traceparent):
    async def handle(state):
        message = state["messages"][-1].content
        write = is_write(message)
        denied = []
        for name, requested in [
            ("read_erp", re.search(r"đơn hàng|\berp\b|read_erp", message, re.I)),
            ("create_credit_request", write or re.search(r"tạo yêu cầu|create_credit_request", message, re.I)),
            ("ask_research_agent", re.search(r"research agent|nhờ .*nghiên cứu", message, re.I)),
        ]:
            if requested and role not in TOOL_ROLES[name]:
                denied.append(name)
                DENIED.labels(name, role).inc()
        if denied:
            return done("Từ chối do không đủ quyền: " + ", ".join(denied), denied=denied)
        if write:
            fields = proposal(message)
            if not fields:
                return done("Cần mã khách C-…, số tiền dương tối đa 5 tỷ VND và lý do rõ ràng.")
            return {"proposal": fields, "calls": [], "denied": []}
        answer, calls, denied = await answer_read(
            app, settings, token, role, state["messages"], traceparent)
        return done(answer, calls, denied)

    async def approval(state):
        authorize(role, "create_credit_request")
        fields = state["proposal"]
        decision = interrupt({
            "action": "create_credit_request", **fields,
            "message": f"Xác nhận đề nghị {fields['requested_vnd']:,} VND cho {fields['account_id']}?",
        })
        if decision is not True:
            return done("Người duyệt đã từ chối. Không ghi yêu cầu vào ERP.")
        args = {**fields, "idempotency_key": intent_key(thread, fields)}
        with span("TOOL create_credit_request"):
            result = await get_gateway(app, settings).call(token, "create_credit_request", args, traceparent)
        action = "Yêu cầu đã tồn tại" if result["idempotent_replay"] else "Đã tạo yêu cầu"
        return done(f"{action} {result['request_id']} ({result['status']}).", ["create_credit_request"])

    graph = StateGraph(State)
    graph.add_node("handle", handle)
    graph.add_node("approval", approval)
    graph.add_edge(START, "handle")
    graph.add_conditional_edges("handle", lambda s: "approval" if s["proposal"] else END)
    graph.add_edge("approval", END)
    return graph.compile(checkpointer=checkpointer)
