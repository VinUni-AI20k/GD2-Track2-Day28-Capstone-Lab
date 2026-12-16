"""Exercise the actual stateless MCP ASGI transport; only data sources are faked."""
import copy
import asyncio
import json
import time
import os
import subprocess
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from threading import Event

import httpx
import jwt
import psycopg
import pytest
from authz import issue_token
from fastapi.testclient import TestClient

from app import main

SAMPLES = Path(__file__).resolve().parents[3] / "docs/contracts/samples"
SECRET = "test-jwt-secret-never-print-0123456789"
DSN = "postgresql://agent_app:dsn-secret@postgres/capstone"
PIPELINE_TOKEN = "test-pipeline-secret-never-print"
MATRIX = {
    "viewer": [True, True, False, True, True],
    "analyst": [True, True, True, True, True],
    "admin": [True, True, True, True, True],
    "research": [True, False, False, False, False],
}
ARGS = {"describe_dataset": {}, "read_crm": {}, "read_erp": {},
        "query_gold": {"view": "account_facts"}, "get_lineage": {}}


def sample(name):
    return json.loads((SAMPLES / (name + ".json")).read_text())


class Result:
    def __init__(self, rows):
        self.rows = rows

    def fetchone(self):
        return copy.deepcopy(self.rows[0])

    def fetchall(self):
        return copy.deepcopy(self.rows)


class Database:
    def __init__(self):
        self.calls = []
        self.transactions = []
        self.slow = False
        self.entered, self.release = Event(), Event()
        now = datetime(2026, 12, 15, tzinfo=timezone.utc)
        self.accounts = [dict(id=f"C-{n}", display_name=f"Customer {n}", region=region,
                              segment="sme", status="active", credit_vnd=1000000, updated_at=now)
                         for n, region in [(10, "Miền Bắc"), (2, "Miền Bắc"), (20, "Miền Nam")]]
        self.orders = [dict(id=f"O-{n}", account_id="C-2", amount_vnd=n * 1000000,
                            status=status, updated_at=now) for n, status in [(10, "paid"), (2, "confirmed"), (20, "draft")]]
        self.requests = [dict(id="R-2", account_id="C-2", requested_vnd=2000000, reason="test",
                              status="submitted", updated_at=now)]

    def connect(self, dsn, **kwargs):
        assert dsn == DSN
        assert kwargs == {"connect_timeout": 5, "row_factory": main.dict_row}
        db = self

        class Connection:
            def __enter__(self):
                self.statements = []
                db.transactions.append(self.statements)
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=()):
                db.calls.append((sql, params))
                self.statements.append(sql)
                if sql.startswith("SET "):
                    return Result([])
                assert self.statements[:2] == ["SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",
                                               "SET LOCAL statement_timeout = '5s'"]
                if sql.startswith("INSERT"):
                    raise psycopg.errors.ReadOnlySqlTransaction("transaction is read-only")
                if db.slow:
                    db.entered.set()
                    assert db.release.wait(3)
                if "DISTINCT region" in sql:
                    return Result([{"region": x} for x in sorted({a["region"] for a in db.accounts})])
                rows = db.accounts if "FROM crm.accounts" in sql else db.orders if "FROM erp.orders" in sql else db.requests
                rows = copy.deepcopy(rows)
                if " WHERE " in sql:
                    where = sql.split(" WHERE ")[1].split(" ORDER BY")[0]
                    for clause, value in zip(where.split(" AND "), params):
                        column = clause.split(" ")[0]
                        rows = [r for r in rows if (r[column] in value if "ANY" in clause else r[column] == value)]
                if "count(*)" in sql:
                    result = {"total": len(rows)}
                    if "sum(" in sql:
                        money = "amount_vnd" if "sum(amount_vnd)" in sql else "requested_vnd"
                        result["total_amount_vnd"] = Decimal(sum(r[money] for r in rows))
                    return Result([result])
                assert "substring(id from '-([0-9]+)$')::numeric NULLS LAST, id LIMIT %s" in sql
                return Result(sorted(rows, key=lambda r: int(r["id"].split("-")[1]))[:params[-1]])

        return Connection()


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app, base_url="http://mcp-data:8000") as client:
        yield client


@pytest.fixture(autouse=True)
def sources(monkeypatch, client):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("PG_DSN", DSN)
    monkeypatch.setenv("PIPELINE_TOKEN", PIPELINE_TOKEN)
    db = Database()
    monkeypatch.setattr(main.psycopg, "connect", db.connect)
    requests = []

    def handler(request):
        requests.append(request)
        assert request.headers["authorization"] == "Bearer " + PIPELINE_TOKEN
        data = {"/gold/account_facts": "account-facts", "/gold/region_summary": "region-summary",
                "/lineage/events": "lineage", "/publication": "publication"}
        return httpx.Response(200, json=sample(data[request.url.path]))

    # AsyncClient uses this synchronous MockTransport handler without network I/O.
    mock = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setitem(main.app.state._state, "http", mock)
    try:
        yield db, requests
    finally:
        # Close on the application's event loop, like the real lifespan client.
        client.portal.call(mock.aclose)


def rpc(client, method, params=None, token=None, host=None):
    headers = {"Accept": "application/json, text/event-stream"}
    if token is not None:
        headers["Authorization"] = "Bearer " + token
    if host:
        headers["Host"] = host
    return client.post("/mcp", headers=headers,
                       json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


def call(client, tool, args=None, role="analyst", token="mint"):
    if token == "mint":
        token = issue_token("cp4-test", role)
    response = rpc(client, "tools/call", {"name": tool, "arguments": args or {}}, token)
    assert response.status_code == 200, response.text
    return response.json()["result"]


def value(result):
    assert not result.get("isError"), result
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def text(result):
    assert result["isError"], result
    return " ".join(c["text"] for c in result["content"])


def test_list_and_transport(client):
    response = rpc(client, "tools/list")
    tools = response.json()["result"]["tools"]
    assert {t["name"] for t in tools} == set(ARGS)
    assert all(len(t["description"]) > 100 for t in tools)
    assert all("ctx" not in t["inputSchema"]["properties"] for t in tools)
    assert response.headers["content-type"].startswith("application/json")
    assert rpc(client, "tools/list", host="evil.example:8000").status_code == 421
    for host in ("mcp-data:8000", "127.0.0.1:8000", "localhost:8000", "127.0.0.1:28112", "localhost:28112"):
        assert rpc(client, "tools/list", host=host).status_code == 200
    assert client.get("/health").json() == {"status": "ok", "service": "mcp-data"}


@pytest.mark.parametrize("role", MATRIX)
def test_matrix(client, sources, role):
    for (tool, args), allowed in zip(ARGS.items(), MATRIX[role]):
        result = call(client, tool, args, role)
        if allowed:
            value(result)
        else:
            assert "HTTP 403" in text(result)


def bad_token(kind):
    if kind == "missing":
        return None
    if kind == "malformed":
        return "not.a.jwt"
    if kind == "expired":
        return issue_token("cp4-test", "analyst", ttl=-10)
    claims = jwt.decode(issue_token("cp4-test", "analyst"), SECRET, algorithms=["HS256"])
    if kind == "wrong_signature":
        return jwt.encode(claims, "wrong-secret" * 4, algorithm="HS256")
    if kind == "none":
        return jwt.encode(claims, "", algorithm="none")
    if kind == "issuer":
        claims["iss"] = "wrong-issuer"
    elif kind == "unknown":
        claims["role"] = "arbitrary-untrusted-role"
    elif kind == "role_list":
        claims["role"] = ["admin"]
    elif kind == "role_object":
        claims["role"] = {"admin": True}
    else:
        del claims[kind]
    return jwt.encode(claims, SECRET, algorithm="HS256")


@pytest.mark.parametrize("kind", ["missing", "malformed", "expired", "wrong_signature", "none", "issuer", "unknown",
                                  "exp", "sub", "role", "iat", "iss", "role_list", "role_object"])
def test_bad_tokens_before_validation(client, sources, kind):
    for tool in ARGS:
        result = call(client, tool, {"limit": "wrong", "token": issue_token("x", "admin")}, token=bad_token(kind))
        assert ("HTTP 403" if kind == "unknown" else "HTTP 401") in text(result)
    assert not sources[0].calls and not sources[1]
    metrics = client.get("/metrics").text
    assert "arbitrary-untrusted-role" not in metrics
    assert ('role="none"' if kind == "missing" else 'role="invalid"') in metrics


def test_authz_precedes_validation_and_argument_token(client, sources):
    assert "HTTP 403" in text(call(client, "query_gold", {"view": 99}, role="research"))
    assert "HTTP 403" in text(call(client, "read_erp", {"kind": "wrong"}, role="viewer"))
    assert "HTTP 401" in text(call(client, "read_crm", {"token": issue_token("x", "admin")}, token=None))
    assert not sources[0].calls and not sources[1]


@pytest.mark.parametrize("tool,args", [
    ("describe_dataset", {"name": "unknown"}), ("describe_dataset", {"name": 8}),
    ("read_crm", {"account_id": "C-2' OR true--"}), ("read_crm", {"segment": "wrong"}),
    ("read_crm", {"limit": 0}), ("read_crm", {"limit": 201}), ("read_crm", {"limit": True}),
    ("read_crm", {"limit": 1.5}), ("read_crm", {"region": 5}),
    ("read_erp", {"kind": "accounts"}), ("read_erp", {"status": "submitted"}),
    ("read_erp", {"kind": "credit_requests", "status": "paid"}),
    ("read_erp", {"status": "paid' OR true--"}), ("read_erp", {"limit": 201}),
    ("read_erp", {"account_id": "C-1; DROP TABLE crm.accounts"}),
    ("query_gold", {"view": "bad"}), ("query_gold", {}),
    ("query_gold", {"view": "region_summary", "account_id": "C-2"}),
    ("query_gold", {"view": "account_facts", "account_id": "bad"}),
    ("get_lineage", {"limit": 0}), ("get_lineage", {"limit": 201}), ("get_lineage", {"limit": None}),
    ("get_lineage", {"limit": False}), ("get_lineage", {"token": "argument-token"}),
])
def test_invalid_arguments(client, tool, args):
    assert text(call(client, tool, args))


def test_crm_snapshots_filters_and_totals(client, sources):
    result = value(call(client, "read_crm", {"limit": 1}))
    assert (result["source"], result["total"], result["returned"], result["truncated"]) == ("crm.accounts", 3, 1, True)
    assert result["rows"][0]["id"] == "C-2"
    assert result["rows"][0]["updated_at"] == "2026-12-15T00:00:00+00:00"
    assert isinstance(result["rows"][0]["credit_vnd"], int)
    assert value(call(client, "read_crm", {"account_id": " c-2 ", "limit": None}))["total"] == 1
    region = "  " + unicodedata.normalize("NFD", "MIỀN BẮC") + "  "
    result = value(call(client, "read_crm", {"region": region, "segment": "sme"}))
    assert [r["id"] for r in result["rows"]] == ["C-2", "C-10"]
    result = value(call(client, "read_crm", {"account_id": "C-99999"}))
    assert result["total"] == result["returned"] == 0 and result["rows"] == [] and not result["truncated"]
    message = text(call(client, "read_crm", {"region": "' OR 1=1 --"}))
    assert "Existing regions: Miền Bắc, Miền Nam" in message
    assert all("' OR 1=1 --" not in sql for sql, _ in sources[0].calls)
    assert len(sources[0].transactions) == 5


def test_erp_totals_and_projection(client, sources):
    result = value(call(client, "read_erp", {"account_id": "c-2", "limit": 1}))
    assert result["total"] == 3 and result["total_amount_vnd"] == 32000000
    assert type(result["total_amount_vnd"]) is int
    assert result["returned"] == 1 and result["truncated"] and result["rows"][0]["id"] == "O-2"
    assert value(call(client, "read_erp", {"status": "paid"}))["total_amount_vnd"] == 10000000
    result = value(call(client, "read_erp", {"kind": "credit_requests", "status": "submitted"}))
    assert result["rows"][0]["reason"] == "test" and result["total_amount_vnd"] == 2000000
    assert "idempotency_key" not in json.dumps(result)
    assert all("idempotency_key" not in sql for sql, _ in sources[0].calls)
    result = value(call(client, "read_erp", {"account_id": "C-99999"}))
    assert result["total"] == result["total_amount_vnd"] == 0 and result["rows"] == []


@pytest.mark.parametrize("view", ["account_facts", "region_summary"])
def test_h2_samples(client, sources, view):
    assert value(call(client, "query_gold", {"view": view})) == sample("query-gold-" + view.replace("_", "-"))
    assert len(sources[1]) == 1


def test_gold_filter_and_missing_keep_same_publication(client, sources):
    for account_id, count in [(" c-1001 ", 1), ("C-99999", 0)]:
        result = value(call(client, "query_gold", {"view": "account_facts", "account_id": account_id}))
        assert result["row_count"] == count
        assert result["gold_version"] == 7 and result["published_at"] == sample("publication")["published_at"]
    assert [r.url.path for r in sources[1]] == ["/gold/account_facts"] * 2


def test_lineage_unchanged(client, sources):
    assert value(call(client, "get_lineage", {"limit": 3})) == sample("lineage")
    assert sources[1][0].url.params["limit"] == "3"


@pytest.mark.parametrize("mode", ["zero", "404", "503", "500", "timeout", "bad_json"])
def test_pipeline_edge_cases(client, monkeypatch, mode, caplog):
    def handler(request):
        if mode == "timeout":
            raise httpx.ReadTimeout(PIPELINE_TOKEN + SECRET + DSN, request=request)
        if mode == "bad_json":
            return httpx.Response(200, text=PIPELINE_TOKEN)
        if mode != "zero":
            return httpx.Response(int(mode), text=PIPELINE_TOKEN + SECRET + DSN)
        body = sample("account-facts")
        body["gold_version"] = 0
        return httpx.Response(200, json=body)

    mock = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setitem(main.app.state._state, "http", mock)
    try:
        result = call(client, "query_gold", {"view": "account_facts", "account_id": "C-1001"})
        if mode == "zero":
            assert value(result)["gold_version"] == 0
            missing = value(call(client, "query_gold", {"view": "account_facts", "account_id": "C-99999"}))
            assert missing["gold_version"] == 0 and missing["row_count"] == 0 and missing["rows"] == []
        elif mode == "503":
            assert "first publication" in text(result) and "503" in text(result)
        else:
            assert "Pipeline unavailable" in text(result)
        for secret in (PIPELINE_TOKEN, SECRET, DSN):
            assert secret not in json.dumps(result) + caplog.text
    finally:
        client.portal.call(mock.aclose)


def test_database_failure_is_generic(client, monkeypatch, caplog):
    def fail(*a, **kw):
        raise psycopg.OperationalError(DSN + SECRET + PIPELINE_TOKEN)

    monkeypatch.setattr(main.psycopg, "connect", fail)
    result = call(client, "read_crm")
    assert "Data service unavailable" in text(result)
    assert "OperationalError" in caplog.text
    for secret in (DSN, SECRET, PIPELINE_TOKEN):
        assert secret not in json.dumps(result) + caplog.text


def test_validation_and_unknown_role_do_not_echo_secrets(client, caplog):
    result = call(client, "read_crm", {"limit": {"secret": SECRET}})
    assert SECRET not in text(result) + caplog.text
    claims = jwt.decode(issue_token("x", "admin"), SECRET, algorithms=["HS256"])
    claims["role"] = PIPELINE_TOKEN
    token = jwt.encode(claims, SECRET, algorithm="HS256")
    assert PIPELINE_TOKEN not in text(call(client, "read_crm", token=token)) + caplog.text


def test_read_only_helper(sources):
    with pytest.raises(psycopg.errors.ReadOnlySqlTransaction):
        with main.connection() as conn:
            conn.execute("INSERT INTO erp.credit_requests DEFAULT VALUES")


def test_postgres_does_not_block_event_loop(client, sources):
    db = sources[0]
    db.slow = True
    with ThreadPoolExecutor() as executor:
        pending = executor.submit(call, client, "read_crm")
        try:
            assert db.entered.wait(2)
            start = time.monotonic()
            assert client.get("/health").status_code == 200
            assert value(call(client, "describe_dataset"))["datasets"]
            assert time.monotonic() - start < 1
            assert not pending.done()
        finally:
            db.release.set()
        value(pending.result())


def test_catalogue_and_metrics(client):
    assert len(value(call(client, "describe_dataset", role="research"))["datasets"]) == 5
    for name, definition in main.CATALOGUE.items():
        assert value(call(client, "describe_dataset", {"name": name})) == {"name": name, **definition}
        assert value(call(client, "describe_dataset", {"name": name.split(".")[1]}))["name"] == name
        assert all(c["type"] and c["meaning"] for c in definition["columns"].values())
    assert main.CATALOGUE["crm.accounts"]["credit_caps_vnd"] == {"sme": 400000000, "mid": 2000000000, "enterprise": 10000000000}
    metrics = client.get("/metrics").text
    for name in ("day28_mcp_tool_calls_total", "day28_mcp_tool_denied_total", "day28_mcp_tool_seconds_bucket"):
        assert name in metrics
    assert 'outcome="ok"' in metrics and 'outcome="error"' in metrics and 'service="mcp-data"' in metrics


def test_pipeline_does_not_block_event_loop(client, monkeypatch):
    entered, release = Event(), Event()

    async def handler(request):
        entered.set()
        while not release.is_set():
            await asyncio.sleep(0.01)
        return httpx.Response(200, json=sample("account-facts"))

    mock = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setitem(main.app.state._state, "http", mock)
    try:
        with ThreadPoolExecutor() as executor:
            pending = executor.submit(call, client, "query_gold", {"view": "account_facts"})
            try:
                assert entered.wait(2)
                start = time.monotonic()
                assert client.get("/health").status_code == 200
                assert time.monotonic() - start < 1
                assert not pending.done()
            finally:
                release.set()
            value(pending.result())
    finally:
        client.portal.call(mock.aclose)


def test_overridden_host_port():
    # A fresh process reads the override exactly as a newly started container does.
    code = """
from fastapi.testclient import TestClient
from app.main import app
with TestClient(app) as client:
    for host in ('localhost:29112', '127.0.0.1:29112', 'mcp-data:8000'):
        response = client.post('/mcp', headers={'Host': host, 'Accept': 'application/json, text/event-stream'},
            json={'jsonrpc':'2.0','id':1,'method':'tools/list'})
        assert response.status_code == 200
    response = client.post('/mcp', headers={'Host':'localhost:29113','Accept':'application/json, text/event-stream'},
        json={'jsonrpc':'2.0','id':1,'method':'tools/list'})
    assert response.status_code == 421
"""
    result = subprocess.run([sys.executable, "-c", code], env={**os.environ, "PORT_MCP_DATA": "29112"},
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
