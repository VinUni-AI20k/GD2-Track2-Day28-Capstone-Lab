"""Kiểm thử services/gateway_client.py (client của agent-api). Không cần Docker: remote MCP được thay bằng bản giả."""
import asyncio
import os
import pathlib
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "services"), str(ROOT / "scripts")]
os.environ.update(JWT_SECRET="j" * 40, APPROVAL_SECRET="approval-secret-0123456789abcdef",
                  AGENT_LLM_KEY="sk-test", A2A_TOKEN="t" * 24)

import gateway_client as gc  # noqa: E402
from auth import ROLES  # noqa: E402

FULL = {"describe_dataset": "data", "read_crm": "data", "read_erp": "data", "query_gold": "data", "get_lineage": "data",
        "search_documents": "knowledge", "get_document": "knowledge", "create_credit_request": "actions"}


class FakeRemote:
    def __init__(self):
        self.listed, self.calls = 0, []
        self.reply = NS(structuredContent=None, content=[NS(text='{"ok": true}')], isError=False)

    async def list_tools(self):
        self.listed += 1
        props = {"account_id": {"type": "string"}}
        if True:
            props["approval"] = {"type": "string"}
        return [NS(name=f"{srv}-{n}", description=f"mô tả {n}", inputSchema={"type": "object", "properties": dict(props),
                "required": ["account_id", "approval"]}) for n, srv in FULL.items()]

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return self.reply


def session(role="analyst", remote=None):
    gc.clear_cache()
    return gc.GatewaySession(user_jwt="jwt", sub="u1", role=role, _remote=remote or FakeRemote())


def run(coro):
    return asyncio.run(coro)


def test_short_name_and_parse():
    assert gc.short_name("data-read_crm") == "read_crm" and gc.short_name("knowledge-get_document") == "get_document"
    assert gc.short_name("read_crm") == "read_crm" and gc.short_name("lạ-read_crm") == "lạ-read_crm"
    assert gc.parse_result(NS(structuredContent={"result": [1, 2]}, content=[])) == [1, 2]
    assert gc.parse_result(NS(structuredContent={"a": 1}, content=[])) == {"a": 1}
    assert gc.parse_result(NS(structuredContent=None, content=[NS(text='{"a":1}'), NS(text='{"a":2}')])) == [{"a": 1}, {"a": 2}]
    assert gc.parse_result(NS(structuredContent=None, content=[NS(text='{"a":1}')])) == {"a": 1}
    assert gc.parse_result(NS(structuredContent=None, content=[])) == []


def test_idempotency_key_is_stable_per_intent():
    a = gc.idempotency_key("u:t1", "C-1001", 5_000_000, "mở rộng kho")
    assert a == gc.idempotency_key("u:t1", "C-1001", 5_000_000, " mở rộng kho ")
    assert a != gc.idempotency_key("u:t2", "C-1001", 5_000_000, "mở rộng kho")
    assert a != gc.idempotency_key("u:t1", "C-1001", 6_000_000, "mở rộng kho")
    assert 8 <= len(a) <= 80


@pytest.mark.parametrize("args,ok", [
    (dict(account_id="C-1001", requested_vnd=1, reason="x"), True),
    (dict(account_id="N/A", requested_vnd=1_000_000, reason="x"), False),
    (dict(account_id="C-1001", requested_vnd=0, reason="x"), False),
    (dict(account_id="C-1001", requested_vnd=5_000_000_001, reason="x"), False),
    (dict(account_id="C-1001", requested_vnd=1_000_000, reason="  "), False),
    (dict(account_id="C-1001", requested_vnd="5", reason="x"), False),
])
def test_validate_credit_args(args, ok):
    assert (gc.validate_credit_args(args) is None) == ok


def test_tools_short_names_roles_and_cache():
    remote = FakeRemote()
    s = session("viewer", remote)
    specs = run(s.tools())
    assert {t.name for t in specs} == set(FULL)
    allowed = {t.name for t in specs if t.allowed}
    assert allowed == {n for n in FULL if "viewer" in ROLES[n]} and "read_erp" not in allowed
    run(s.tools()), run(s.tools())
    assert remote.listed == 1                       # cache theo vai trò
    run(session("admin", remote).tools())
    assert remote.listed == 2                       # vai trò khác -> nạp lại


def test_denied_tool_is_refused_counted_and_never_reaches_gateway():
    remote = FakeRemote()
    s = session("viewer", remote)
    before = gc.TOOL_DENIED.labels("read_erp", "viewer")._value.get()
    out = run(s.call("read_erp", {"account_id": "C-1001"}))
    assert out.startswith("TỪ CHỐI") and s.denied == ["read_erp"] and remote.calls == []
    assert gc.TOOL_DENIED.labels("read_erp", "viewer")._value.get() == before + 1
    out = run(s.call("create_credit_request", {"account_id": "C-1001"}, approved=True))
    assert out.startswith("TỪ CHỐI") and remote.calls == []


def test_allowed_call_uses_prefixed_name_and_reports_errors_honestly():
    remote = FakeRemote()
    s = session("analyst", remote)
    assert run(s.call("read_erp", {"account_id": "C-1001"})) == '{"ok": true}'
    assert remote.calls == [("data-read_erp", {"account_id": "C-1001"})] and s.called == ["read_erp"]
    remote.reply = NS(structuredContent=None, content=[NS(text="Forbidden")], isError=True)
    assert run(s.call("read_crm", {})).startswith("LỖI CÔNG CỤ read_crm")
    assert run(s.call("khong_co", {})).startswith("LỖI")


def test_write_requires_human_approval_and_signs_server_side():
    remote = FakeRemote()
    s = session("analyst", remote)
    args = dict(account_id="C-1001", requested_vnd=5_000_000, reason="mở rộng kho", idempotency_key="ik-12345678")
    assert run(s.call("create_credit_request", args)).startswith("CẦN DUYỆT") and remote.calls == []
    assert run(s.call("create_credit_request", {**args, "requested_vnd": 0}, approved=True)).startswith("THAM SỐ KHÔNG HỢP LỆ")
    run(s.create_credit_request(**args))
    name, sent = remote.calls[-1]
    assert name == "actions-create_credit_request"
    assert sent["approval"] == gc.sign_approval("u1", "C-1001", 5_000_000, "mở rộng kho", "ik-12345678")
    # mô hình không được tự đặt chữ ký
    run(s.call("create_credit_request", {**args, "approval": "gia-mao"}, approved=True))
    assert remote.calls[-1][1]["approval"] != "gia-mao"


def test_signature_matches_check_tools_and_binds_user():
    import check_tools
    check_tools.env = {"APPROVAL_SECRET": os.environ["APPROVAL_SECRET"]}
    a = ("cp4-check", "C-1001", 5_000_000, "lý do", "ik-12345678")
    assert gc.sign_approval(*a) == check_tools.approval(*a)
    assert gc.sign_approval("khac", *a[1:]) != gc.sign_approval(*a)


def test_langchain_tools_hide_approval_and_route_write_to_handler():
    remote, seen = FakeRemote(), []

    async def handler(args):
        seen.append(args)
        return "đã chuyển cho người duyệt"
    s = session("analyst", remote)
    tools = {t.name: t for t in run(s.langchain_tools(write_handler=handler))}
    assert set(tools) == set(FULL)
    for t in tools.values():
        assert "approval" not in t.args and "approval" not in t.args_schema.get("required", [])
    assert run(tools["create_credit_request"].ainvoke({"account_id": "C-1001"})) == "đã chuyển cho người duyệt"
    assert seen == [{"account_id": "C-1001"}] and remote.calls == []
    assert run(tools["read_crm"].ainvoke({"account_id": "C-1001"})) == '{"ok": true}'
    viewer = {t.name: t for t in run(session("viewer").langchain_tools())}
    assert "không được dùng" in viewer["read_erp"].description
    assert run(viewer["read_erp"].ainvoke({"account_id": "C-1001"})).startswith("TỪ CHỐI")


def test_ask_research_tool_enforces_role(monkeypatch):
    async def fake(question, timeout=150.0):
        return dict(state="completed", answer="sme 400 triệu [DOC-CREDIT-01]", sources=["DOC-CREDIT-01"], error="")
    monkeypatch.setattr(gc, "ask_research_agent", fake)
    v = session("viewer")
    assert run(gc.ask_research_tool(v, "trần?")).startswith("TỪ CHỐI") and v.denied == ["ask_research_agent"]
    a = session("analyst")
    assert "DOC-CREDIT-01" in run(gc.ask_research_tool(a, "trần?")) and a.called == ["ask_research_agent"]

    async def failed(question, timeout=150.0):
        return dict(state="failed", answer="", sources=[], error="hết thời gian")
    monkeypatch.setattr(gc, "ask_research_agent", failed)
    assert run(gc.ask_research_tool(session("admin"), "x")).startswith("LỖI research-agent")


def test_ask_research_agent_unreachable_returns_failed_not_raise(monkeypatch):
    monkeypatch.setenv("RESEARCH_AGENT_URL", "http://127.0.0.1:1")
    r = run(gc.ask_research_agent("x", timeout=5))
    assert r["state"] == "failed" and "research-agent" in r["error"]
