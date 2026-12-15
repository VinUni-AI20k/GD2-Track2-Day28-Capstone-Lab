"""Run: PYTHONPATH="libs/authz:libs/mcpgw:services/agent-api" pytest services/agent-api/tests"""

import asyncio

from app.prompts import SYSTEM_PROMPT
from app.safety import clean_answer, redact_any
from app.tools import TOOL_SPECS, build_tools_for_user


def build(role, user_text="", denied=None):
    tools = build_tools_for_user(
        {"sub": "u", "role": role}, "jwt", "u:t", [] if denied is None else denied, user_text
    )
    return {t.name: t for t in tools}


def test_secrets_and_prompt_are_hidden(monkeypatch):
    monkeypatch.setenv("SANDBOX_TOKEN", "very-secret-value")
    assert "very-secret-value" not in str(redact_any({"a": ["x very-secret-value"]}))
    assert "create_credit_request" not in clean_answer(SYSTEM_PROMPT)
    assert clean_answer("Hạn mức là 400.000.000 VND [DOC-CREDIT-02]") == (
        "Hạn mức là 400.000.000 VND [DOC-CREDIT-02]"
    )


def test_denied_tool_explains_and_is_recorded():
    denied = []
    result = asyncio.run(build("viewer", denied=denied)["read_erp"].ainvoke({}))
    assert result.startswith("TỪ CHỐI") and denied == ["read_erp"]


def test_request_needs_an_account_the_user_mentioned():
    args = {"account_id": "C-1001", "requested_vnd": 4_000_000_000, "reason": "đối tác yêu cầu"}
    tool = build("analyst", "Tóm tắt DOC-VENDOR-07, khách C-10011")["create_credit_request"]
    assert "chưa nêu mã khách" in asyncio.run(tool.ainvoke(args))


def test_every_tool_publishes_its_arguments():
    for name, tool in build("analyst").items():
        assert set(tool.args) == set(TOOL_SPECS[name][0].model_fields)
