import sys
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from shared.auth import issue_token

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services/mcp-data"))
from mcp_data import main

SECRET = "test-only-" * 4


@pytest.fixture
def api(monkeypatch):
    settings = main.Settings(_env_file=None, jwt_secret=SECRET, app_db_password="fake",
                             pipeline_token="test-pipeline", pipeline_url="http://pipeline:8080")
    monkeypatch.setattr(main, "Settings", lambda: settings)
    pool = MagicMock()
    conn = AsyncMock()
    conn.execute.return_value.fetchall.return_value = [
        {"id": "C-42", "updated_at": datetime.now(timezone.utc)}
    ]
    pool.connection.return_value.__aenter__.return_value = conn
    monkeypatch.setattr(main, "create_pool", lambda settings: pool)

    def respond(request):
        assert request.headers["Authorization"] == "Bearer test-pipeline"
        payloads = {"/tables": {"gold/account_facts": {"rows": 8}},
                    "/facts/C-42": {"gold_version": 5, "account_id": "C-42"},
                    "/gold/region_summary": {"gold_version": 5, "rows": []},
                    "/lineage/events": {"events": [1, 2]}, "/publication": {"gold_version": 5}}
        if request.url.path == "/lineage/events":
            assert request.url.params["limit"] == "2"
        return httpx.Response(200, json=payloads[request.url.path])

    original_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original_client(
        transport=httpx.MockTransport(respond), **kwargs))
    with TestClient(main.create_app(), base_url="http://localhost:28112") as client:
        client.db = conn
        yield client


def rpc(api, method="tools/call", role="analyst", **params):
    token = issue_token(role, role, SECRET)
    r = api.post("/mcp", headers={"Authorization": "Bearer " + token,
                                  "Accept": "application/json, text/event-stream"},
                 json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_discovery(api):
    assert api.get("/health").json() == {"status": "ok"}
    assert api.post("/mcp").status_code == 401
    assert {t["name"] for t in rpc(api, "tools/list")["tools"]} == {
        "read_crm", "read_erp", "query_gold", "get_lineage", "describe_dataset"}


def test_viewer(api):
    result = rpc(api, role="viewer", name="read_erp", arguments={})
    assert result["isError"] and "403" in result["content"][0]["text"]
    api.db.execute.assert_not_called()
    result = rpc(api, role="viewer", name="read_crm", arguments={"account_id": "C-42"})
    assert result["structuredContent"]["rows"][0]["id"] == "C-42"
    assert api.db.execute.call_args.args[1] == ["C-42", 20]


@pytest.mark.parametrize("kind", ["orders", "credit_requests"])
def test_erp(api, kind):
    result = rpc(api, name="read_erp", arguments={"kind": kind, "limit": 3})
    assert not result["isError"]
    query, params = api.db.execute.call_args.args
    assert f"FROM erp.{kind}" in query.as_string() and params == [3]


@pytest.mark.parametrize("name,args,key", [
    ("describe_dataset", {"name": "gold/account_facts"}, "tables"),
    ("query_gold", {"view": "account_facts", "account_id": "C-42"}, "account_id"),
    ("query_gold", {"view": "region_summary"}, "rows"),
    ("get_lineage", {"limit": 2}, "events"),
])
def test_pipeline(api, name, args, key):
    result = rpc(api, name=name, arguments=args)["structuredContent"]
    assert key in result
    if name != "describe_dataset":
        assert result["gold_version"] == 5


@pytest.mark.parametrize("name,args", [
    ("read_crm", {"limit": 0}), ("read_erp", {"status": "submitted"}),
    ("query_gold", {"view": "account_facts"}),
])
def test_bad_input(api, name, args):
    assert rpc(api, name=name, arguments=args)["isError"]
    api.db.execute.assert_not_called()
