"""Run inside mcp-data with docker compose exec -T mcp-data python -."""
import os
from datetime import datetime, timezone

import httpx
import psycopg
from psycopg.rows import dict_row

from shared.auth import issue_token

env = os.environ
mcp = "http://127.0.0.1:8000/mcp"


def rpc(method, role="analyst", **params):
    token = issue_token(role, role, env["JWT_SECRET"], ttl=120)
    response = httpx.post(mcp, timeout=25, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
    }, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    response.raise_for_status()
    return response.json()["result"]


def call(name, **args):
    result = rpc("tools/call", name=name, arguments=args)
    assert not result["isError"], (name, result["content"][0]["text"][:160])
    return result["structuredContent"]


def pipeline(path):
    response = httpx.get(env["PIPELINE_URL"] + path, timeout=20,
                         headers={"Authorization": "Bearer " + env["PIPELINE_TOKEN"]})
    response.raise_for_status()
    return response.json()


print(datetime.now(timezone.utc).isoformat(), "CP4 MCP Data / live")
tools = {tool["name"] for tool in rpc("tools/list")["tools"]}
assert tools == {"read_crm", "read_erp", "query_gold", "get_lineage", "describe_dataset"}
print("PASS tools/list", sorted(tools))

with psycopg.connect(host="postgres", dbname="capstone", user="agent_app",
                     password=env["APP_DB_PASSWORD"], row_factory=dict_row,
                     options="-c default_transaction_read_only=on") as db:
    customer = db.execute("""
        SELECT id, display_name, credit_vnd, region FROM crm.accounts a
        WHERE EXISTS (SELECT 1 FROM erp.orders WHERE account_id=a.id)
          AND EXISTS (SELECT 1 FROM erp.credit_requests WHERE account_id=a.id)
        ORDER BY id LIMIT 1
    """).fetchone()
    assert customer, "No seeded customer with both orders and credit requests"
    account = customer["id"]
    row = call("read_crm", account_id=account)["rows"][0]
    assert customer.items() <= row.items()
    print("PASS read_crm", account, "credit_vnd", row["credit_vnd"])
    for kind, query in [
        ("orders", "SELECT id, amount_vnd, status FROM erp.orders WHERE account_id=%s ORDER BY id LIMIT 20"),
        ("credit_requests", "SELECT id, requested_vnd, status FROM erp.credit_requests WHERE account_id=%s ORDER BY id LIMIT 20"),
    ]:
        expected = db.execute(query, (account,)).fetchall()
        actual = call("read_erp", kind=kind, account_id=account)["rows"]
        assert expected and len(expected) == len(actual)
        assert all(e.items() <= a.items() for e, a in zip(expected, actual))
        print("PASS read_erp", kind, "rows checked", len(actual))
    revenue = db.execute("""
        SELECT coalesce(sum(amount_vnd), 0) AS total FROM erp.orders
        WHERE account_id=%s AND status IN ('confirmed','paid')
    """, (account,)).fetchone()["total"]

denied = rpc("tools/call", role="viewer", name="read_erp", arguments={"account_id": account})
assert denied["isError"] and "403" in denied["content"][0]["text"]
print("PASS viewer denied read_erp (MCP error 403)")

tables = call("describe_dataset")["tables"]
assert tables == pipeline("/tables")
print("PASS describe_dataset", len(tables), "tables")
facts = call("query_gold", view="account_facts", account_id=account)
assert facts == pipeline("/facts/" + account)
assert facts["confirmed_total_vnd"] == revenue, "Gold differs from PostgreSQL; check publication"
print("PASS query_gold account_facts", "gold_version", facts["gold_version"], "confirmed_total_vnd", revenue)
regions = call("query_gold", view="region_summary")
assert regions == pipeline("/gold/region_summary") and regions["rows"]
print("PASS query_gold region_summary", len(regions["rows"]), "regions")
lineage = call("get_lineage", limit=3)
assert lineage["events"] and len(lineage["events"]) <= 3
assert lineage["gold_version"] == pipeline("/publication")["gold_version"]
print("PASS get_lineage", len(lineage["events"]), "events, gold_version", lineage["gold_version"])
