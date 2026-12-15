import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services/agent-api"))
from credit import is_write, proposal
from main import app
from shared.config import Settings, get_settings
from shared.auth import issue_token

SECRET = "temporary-test-only-" * 2
TEXT = "Tạo yêu cầu nâng hạn mức 350 triệu cho C-1242, lý do doanh thu tăng"


def auth(role):
    return {"Authorization": "Bearer " + issue_token(role, role, SECRET)}


@pytest.fixture
def api(monkeypatch):
    settings = Settings(_env_file=None, jwt_secret=SECRET, analyst_password="abc",
                        viewer_password="def", agent_llm_key="test", agent_db_host=None)
    app.dependency_overrides[get_settings] = lambda: settings
    gateway = AsyncMock()
    gateway.call.return_value = {"idempotent_replay": False, "request_id": "R-42", "status": "submitted"}
    monkeypatch.setattr(app.state, "gateway", gateway, raising=False)
    try:
        with TestClient(app) as client:
            app.state.saver = InMemorySaver()
            client.headers.update(auth("analyst"))
            yield client
    finally:
        app.dependency_overrides.pop(get_settings)


def test_approval(api):
    initial = api.post("/chat", json={"message": TEXT}).json()
    assert initial["status"] == "approval_required"
    assert initial["interrupt"]["requested_vnd"] == 350000000
    tid = initial["thread_id"]
    body = {"thread_id": tid, "approve": True}
    assert api.post("/chat/resume", json=body, headers=auth("viewer")).status_code == 403
    assert api.get("/threads/" + tid, headers=auth("viewer")).status_code == 404
    assert api.post("/chat", json={"message": TEXT, "thread_id": tid}).status_code == 409
    gateway = app.state.gateway
    gateway.call.assert_not_awaited()
    result = api.post("/chat/resume", json=body).json()
    assert "R-42" in result["answer"] and result["tool_calls"] == ["create_credit_request"]
    assert api.post("/chat/resume", json=body).status_code == 409
    gateway.call.assert_awaited_once()
    first = gateway.call.call_args.args[2]["idempotency_key"]
    api.post("/chat", json={"message": TEXT, "thread_id": tid})
    assert api.post("/chat/resume", json=body).status_code == 200
    assert first == gateway.call.call_args.args[2]["idempotency_key"]
    assert api.get("/threads/" + tid).json()["messages"] == 4


def test_reject_and_viewer(api):
    tid = api.post("/chat", json={"message": TEXT}).json()["thread_id"]
    result = api.post("/chat/resume", json={"thread_id": tid, "approve": False}).json()
    assert result["status"] == "done" and not result["tool_calls"]
    viewer = api.post("/chat", json={"message": "Xem đơn hàng và " + TEXT}, headers=auth("viewer")).json()
    assert set(viewer["denied_tools"]) == {"create_credit_request", "read_erp"}
    assert api.post("/tools/call", json={"tool": "create_credit_request", "args": {}}).status_code == 403
    app.state.gateway.call.assert_not_awaited()


@pytest.mark.parametrize("value", ["-5", "0", "5000000001"])
def test_invalid_amount(value):
    assert proposal(TEXT.replace("350 triệu", value + " VND")) is None


@pytest.mark.parametrize("prefix", ["Tóm tắt tài liệu: ", "Nhờ research agent tìm: ", "Đừng "])
def test_read_only(prefix):
    assert not is_write(prefix + TEXT)


def test_python_runs_once_even_if_program_prints_multiple_results():
    import asyncio
    from types import SimpleNamespace
    from assistant_agent import python_turn

    model = AsyncMock()
    model.ainvoke.return_value = SimpleNamespace(text="\x60\x60\x60python\nprint(2, 3)\n\x60\x60\x60")
    execute = AsyncMock(return_value={"stdout": "2 3", "runtime": "runc",
                                      "exit_code": 0, "timed_out": False})
    answer, calls, _ = asyncio.run(python_turn(model, execute, "Tính bằng Python"))
    assert "2 3" in answer and calls == ["run_python"]
    execute.assert_awaited_once_with("run_python", {"code": "print(2, 3)"})
