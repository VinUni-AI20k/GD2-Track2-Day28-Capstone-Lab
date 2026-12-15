"""Run via verify-actions.ps1 against an empty, temporary PostgreSQL database."""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import httpx
import psycopg

from shared.auth import issue_token

if not re.fullmatch(r"cp46-check-[a-f0-9]{32}", os.getenv("CP4_TEST_PROJECT", "")):
    raise SystemExit("Requires isolated Compose project")

url = "http://127.0.0.1:8000/mcp"
arguments = dict(account_id="C-42", requested_vnd=250_000_000,
                 reason="CP4 integration test", idempotency_key="test-request-001")


def rpc(role, method="tools/call", **changes):
    token = issue_token(role, role, os.environ["JWT_SECRET"], ttl=90)
    params = {"name": "create_credit_request", "arguments": {**arguments, **changes}}
    response = httpx.post(url, timeout=20, headers={
        "Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"
    }, json={"jsonrpc": "2.0", "method": method, "id": 1,
             "params": params if method == "tools/call" else {}})
    response.raise_for_status()
    return response.json()["result"]


def success(result):
    assert not result["isError"], result["content"][0]["text"][:120]
    return result["structuredContent"]


def count(db):
    return db.execute("SELECT count(*) FROM erp.credit_requests").fetchone()[0]


print(datetime.now(timezone.utc).isoformat(), "CP4 MCP Actions / isolated PostgreSQL")
with psycopg.connect(host="postgres", dbname="capstone", user="agent_app",
                     password=os.environ["APP_DB_PASSWORD"], autocommit=True) as db:
    assert count(db) == 0
    assert httpx.post(url).status_code == 401
    assert [t["name"] for t in rpc("analyst", "tools/list")["tools"]] == ["create_credit_request"]
    for role in ["viewer", "research"]:
        result = rpc(role)
        assert result["isError"] and "403" in result["content"][0]["text"]
    assert count(db) == 0
    print("PASS tools/list, missing JWT, viewer and research denied; 0 rows")

    cases = [{"requested_vnd": n} for n in [0, -1, 5_000_000_001, 5.5, True]]
    cases += [{"account_id": "invalid"}, {"account_id": "C-999"}, {"reason": "  "},
              {"idempotency_key": "x" * 7}, {"idempotency_key": "x" * 81}]
    for changes in cases:
        assert rpc("analyst", **changes)["isError"], changes
    assert count(db) == 0
    print("PASS", len(cases), "invalid inputs including missing account; 0 rows")

    with ThreadPoolExecutor(max_workers=4) as executor:
        results = [success(r) for r in executor.map(rpc, ["analyst"] * 4)]
    assert sum(r["created"] for r in results) == 1
    assert sum(r["idempotent_replay"] for r in results) == 3
    request_id = results[0]["request_id"]
    assert re.fullmatch(r"R-[0-9]+", request_id)
    assert all(r["request_id"] == request_id and r["status"] == "submitted" for r in results)
    assert count(db) == 1
    row = db.execute("SELECT id, account_id, requested_vnd, reason, status FROM erp.credit_requests").fetchone()
    assert row == (request_id, "C-42", 250_000_000, arguments["reason"], "submitted")
    print("PASS 4 concurrent calls: 1 created, 3 replayed, 1 submitted row", request_id)
    assert success(rpc("analyst"))["idempotent_replay"]
    assert rpc("analyst", requested_vnd=300_000_000)["isError"]
    assert rpc("analyst", reason="Different intent")["isError"]
    assert count(db) == 1
    print("PASS sequential replay and key conflicts")
    for amount, length in [(1, 8), (5_000_000_000, 80)]:
        assert success(rpc("admin", requested_vnd=amount, idempotency_key="a"*length))["created"]
    assert count(db) == 3
    assert db.execute("SELECT credit_vnd FROM crm.accounts WHERE id='C-42'").fetchone() == (100_000_000,)
    print("PASS admin boundaries, CRM credit unchanged")
