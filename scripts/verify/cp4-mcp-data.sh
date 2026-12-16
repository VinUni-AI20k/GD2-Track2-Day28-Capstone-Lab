#!/usr/bin/env bash
# Run against an existing stack. Bash 3.2; jq on host; all credentials stay in container.
set +x
set -uo pipefail
COMPOSE="${COMPOSE:-docker compose}"
compose() { $COMPOSE "$@"; }
pass() { printf 'PASS %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1"; }
for tool in docker jq; do
    if ! command -v "$tool" >/dev/null 2>&1; then fail "required tool: $tool"; exit 1; fi
done
# Only safe check labels and booleans leave this process. Never print exception
# text, source rows, HTTP bodies, DSNs, tokens, or pipeline credentials.
report=$(compose exec -T mcp-data python - <<'PY'
import json
import logging
import os
import unicodedata
import httpx
import jwt
import psycopg
from authz import issue_token
from psycopg.rows import dict_row

logging.disable(logging.CRITICAL)
checks = []


def check(label, fn):
    try:
        ok = bool(fn())
    except Exception:
        ok = False
    checks.append({"label": label, "ok": ok})


def require(condition):
    if not condition:
        raise AssertionError()
    return True


def run():
    token = issue_token("cp4-verifier", "analyst", ttl=300)
    headers = {"Accept": "application/json, text/event-stream"}
    with httpx.Client(timeout=10, trust_env=False) as client:
        def rpc(method, params=None, bearer=token):
            auth = {"Authorization": "Bearer " + bearer} if bearer else {}
            response = client.post("http://127.0.0.1:8000/mcp", headers={**headers, **auth},
                                   json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
            response.raise_for_status()
            return response.json()["result"]

        def call(tool, args=None, bearer=token):
            return rpc("tools/call", {"name": tool, "arguments": args or {}}, bearer)

        def value(result):
            require(not result.get("isError"))
            if "structuredContent" in result:
                return result["structuredContent"]
            return json.loads(result["content"][0]["text"])

        def denied(result, code=None):
            text = " ".join(c.get("text", "") for c in result.get("content", []))
            return result.get("isError") is True and (f"HTTP {code}" in text if code else "HTTP 401" in text or "HTTP 403" in text)

        arguments = {"describe_dataset": {}, "read_crm": {}, "read_erp": {},
                     "query_gold": {"view": "account_facts"}, "get_lineage": {"limit": 10}}
        tools = rpc("tools/list")["tools"]
        check("tools/list: exactly five tools with descriptions", lambda: len(tools) == 5 and
              {t["name"] for t in tools} == set(arguments) and all(t.get("description") for t in tools))

        # Literal API-SPEC permission table, deliberately independent of authz.TOOL_ROLES.
        # Columns: describe_dataset, read_crm, read_erp, query_gold, get_lineage.
        matrix = {
            "viewer":   (True, True, False, True, True),
            "analyst":  (True, True, True, True, True),
            "admin":    (True, True, True, True, True),
            "research": (True, False, False, False, False),
        }
        for role, permissions in matrix.items():
            bearer = issue_token("cp4-verifier", role, ttl=300)
            for (tool, args), allowed in zip(arguments.items(), permissions):
                def permission(tool=tool, args=args, bearer=bearer, allowed=allowed):
                    result = call(tool, args, bearer)
                    return not result.get("isError") if allowed else denied(result, 403)
                check(f"matrix {role} {tool}", permission)

        claims = jwt.decode(token, os.environ["JWT_SECRET"], algorithms=["HS256"])
        bad = {
            "missing": None,
            "expired": issue_token("cp4-verifier", "analyst", ttl=-10),
            "wrong signature": jwt.encode(claims, "cp4-wrong-signature-secret-123456789", algorithm="HS256"),
            "alg=none": jwt.encode(claims, "", algorithm="none"),
            "wrong issuer": jwt.encode({**claims, "iss": "wrong"}, os.environ["JWT_SECRET"], algorithm="HS256"),
            "unknown role": jwt.encode({**claims, "role": "untrusted-role"}, os.environ["JWT_SECRET"], algorithm="HS256"),
        }
        for label, bearer in bad.items():
            check("JWT denied: " + label, lambda bearer=bearer, label=label:
                  denied(call("read_crm", bearer=bearer), 403 if label == "unknown role" else 401))
        check("JWT argument cannot authorize", lambda: denied(call("read_crm", {"token": token}, bearer=None), 401))
        check("RBAC precedes argument validation", lambda: denied(call("read_erp", {"kind": "invalid"},
              issue_token("cp4-verifier", "viewer", ttl=300)), 403))

        # Independent SQL, separate from the server's helpers, and always rolled back.
        with psycopg.connect(os.environ["PG_DSN"], connect_timeout=5, row_factory=dict_row) as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout = '5s'")
            require(db.execute("SELECT current_user AS name").fetchone()["name"] == "agent_app")
            chosen = db.execute("SELECT id, region, segment FROM crm.accounts WHERE id ~ '^C-[0-9]+$' ORDER BY substring(id from '[0-9]+$')::numeric, id LIMIT 1").fetchone()
            require(chosen is not None)

            def sql_read(source, account_id=None, limit=1, region=None, segment=None, status=None):
                # No use of the server's query builder/projection/order expression.
                fields = {
                    "crm.accounts": "id,display_name,region,segment,status,credit_vnd,updated_at",
                    "erp.orders": "id,account_id,amount_vnd,status,updated_at",
                    "erp.credit_requests": "id,account_id,requested_vnd,reason,status,updated_at",
                }
                filters, params = [], []
                for col, val in (("id" if source == "crm.accounts" else "account_id", account_id),
                                 ("region", region), ("segment", segment), ("status", status)):
                    if val is not None:
                        filters.append(col + "=%s")
                        params.append(val)
                where = " WHERE " + " AND ".join(filters) if filters else ""
                rows = db.execute("SELECT " + fields[source] + " FROM " + source + where, params).fetchall()
                rows.sort(key=lambda r: (int(r["id"].rsplit("-", 1)[1]), r["id"]))
                for row in rows:
                    row["updated_at"] = row["updated_at"].isoformat()
                result = {"source": source, "total": len(rows), "returned": min(len(rows), limit),
                          "truncated": len(rows) > limit, "rows": rows[:limit]}
                if source != "crm.accounts":
                    money = "amount_vnd" if source == "erp.orders" else "requested_vnd"
                    result["total_amount_vnd"] = sum(int(r[money]) for r in rows)
                return result

            def crm(args, **filters):
                return value(call("read_crm", args)) == sql_read("crm.accounts", **filters)

            check("CRM chosen account equals independent SQL", lambda: crm(
                  {"account_id": " " + chosen["id"].lower() + " ", "limit": 1}, account_id=chosen["id"]))
            check("CRM total and truncated page equal independent SQL", lambda:
                  crm({"limit": 1}) and sql_read("crm.accounts")["truncated"])
            check("CRM Unicode/case region and segment equal SQL", lambda: crm(
                  {"region": " " + unicodedata.normalize("NFD", chosen["region"].swapcase()) + " ",
                   "segment": chosen["segment"], "limit": 1}, region=chosen["region"], segment=chosen["segment"]))

            for kind in ("orders", "credit_requests"):
                source = "erp." + kind
                account_id = db.execute("SELECT account_id FROM " + source + " GROUP BY account_id ORDER BY count(*) DESC,account_id LIMIT 1").fetchone()["account_id"]
                status = db.execute("SELECT status FROM " + source + " WHERE account_id=%s ORDER BY id LIMIT 1", (account_id,)).fetchone()["status"]

                def erp_account(kind=kind, source=source, account_id=account_id):
                    actual = value(call("read_erp", {"kind": kind, "account_id": account_id, "limit": 1}))
                    expected = sql_read(source, account_id)
                    return actual == expected and expected["truncated"] and "idempotency_key" not in json.dumps(actual)

                check("ERP " + kind + " chosen account, totals and truncated page equal SQL", erp_account)
                check("ERP " + kind + " status equals SQL", lambda kind=kind, source=source, account_id=account_id, status=status:
                      value(call("read_erp", {"kind": kind, "account_id": account_id, "status": status, "limit": 1})) ==
                      sql_read(source, account_id, status=status))

            unknown = "C-" + "9" * 60
            check("unknown account returns empty CRM/ERP with zero totals", lambda: all(
                  value(call(tool, {"account_id": unknown, "limit": 1})) == sql_read(source, unknown)
                  for tool, source in (("read_crm", "crm.accounts"), ("read_erp", "erp.orders"))))
            # read-only server helper check cannot persist anything, even if a regression
            # accidentally permits INSERT: the deliberately raised sentinel rolls it back.
            def readonly():
                from app.main import connection

                class Rollback(Exception):
                    pass

                try:
                    with connection() as conn:
                        require(conn.execute("SHOW transaction_read_only").fetchone()["transaction_read_only"] == "on")
                        require(conn.execute("SHOW transaction_isolation").fetchone()["transaction_isolation"] == "repeatable read")
                        conn.execute("INSERT INTO erp.credit_requests (id,account_id,requested_vnd,reason,idempotency_key) VALUES (%s,%s,%s,%s,%s)",
                                     ("R-999999999999999999999999999999999999", chosen["id"], 1, "CP4 rollback probe", "cp4-rollback-probe"))
                        raise Rollback()
                except psycopg.errors.ReadOnlySqlTransaction:
                    return True
                except Rollback:
                    return False

            check("server connection enforces REPEATABLE READ READ ONLY", readonly)
            db.rollback()

        def pipeline(path):
            response = client.get(os.environ.get("PIPELINE_URL", "http://pipeline:28116") + path,
                                  headers={"Authorization": "Bearer " + os.environ["PIPELINE_TOKEN"]})
            response.raise_for_status()
            return response.json()

        def gold(view, filtered=False):
            # Retry if a publish races this independent multi-request comparison.
            for _ in range(3):
                before = pipeline("/publication")
                expected = pipeline("/gold/" + view)
                require(expected["rows"])
                account_id = expected["rows"][0]["account_id"] if filtered else None
                args = {"view": view}
                rows = expected["rows"]
                if filtered:
                    args["account_id"] = account_id
                    fact = pipeline("/facts/" + account_id)
                    rows = [{k: v for k, v in fact.items() if k not in ("gold_version", "published_at")}]
                    require(fact["gold_version"] == expected["gold_version"])
                actual = value(call("query_gold", args))
                after = pipeline("/publication")
                if before != after:
                    continue
                return actual == {"view": view, "gold_version": expected["gold_version"],
                                  "published_at": expected["published_at"], "row_count": len(rows), "rows": rows} and \
                    actual["gold_version"] == after["gold_version"] and actual["published_at"] == after["published_at"]
            return False

        check("Gold chosen account equals pipeline facts and publication", lambda: gold("account_facts", True))
        check("Gold regions equal pipeline and publication", lambda: gold("region_summary"))
        check("Gold all accounts equal pipeline and publication", lambda: gold("account_facts"))
        check("lineage unchanged from pipeline", lambda:
              value(call("get_lineage", {"limit": 10})) == pipeline("/lineage/events?limit=10"))

        invalid = [
            ("read_crm", {"account_id": "C-1' OR 1=1--"}),
            ("read_crm", {"region": "' OR 1=1--"}),
            ("read_erp", {"status": "paid' OR 1=1--"}),
            ("read_erp", {"account_id": "C-1; DROP TABLE erp.orders"}),
            ("read_crm", {"limit": 0}), ("read_crm", {"limit": 201}),
            ("read_crm", {"segment": "invalid"}), ("read_erp", {"kind": "invalid"}),
            ("read_erp", {"kind": "credit_requests", "status": "paid"}),
            ("query_gold", {"view": "invalid"}),
            ("query_gold", {"view": "region_summary", "account_id": "C-1"}),
            ("get_lineage", {"limit": 201}), ("get_lineage", {"limit": 0}),
            ("describe_dataset", {"name": "invalid"}),
        ]
        for number, (tool, args) in enumerate(invalid, 1):
            check(f"invalid/injection arguments {number}: {tool}", lambda tool=tool, args=args:
                  call(tool, args).get("isError") is True)
        check("metrics expose H6 calls, denied and latency", lambda: all(name in
              client.get("http://127.0.0.1:8000/metrics").text for name in (
                  "day28_mcp_tool_calls_total", "day28_mcp_tool_denied_total", "day28_mcp_tool_seconds_bucket")))


try:
    run()
except Exception:
    checks.append({"label": "verification completed without infrastructure errors", "ok": False})
print(json.dumps(checks))
PY
) || { fail 'mcp-data container verification process'; exit 1; }

if ! jq -e 'type=="array" and length>0 and all(.[]; (.label|type)=="string" and (.ok|type)=="boolean")' <<<"$report" >/dev/null; then
    fail 'invalid verifier report'; exit 1
fi
jq -r '.[] | (if .ok then "PASS " else "FAIL " end) + .label' <<<"$report"
status=0
jq -e 'all(.[]; .ok)' <<<"$report" >/dev/null || status=1

# Gateway path, exactly as the agent uses it: agent-api holds the LiteLLM key and mcpgw.
if [ "$(compose ps --status running --services 2>/dev/null | grep -cx -e litellm -e agent-api)" -ne 2 ]; then
    printf 'SKIP LiteLLM gateway: litellm and agent-api are not both running\n'
    exit "$status"
fi
if compose exec -T agent-api python - >/dev/null 2>&1 <<'PY'
import asyncio
from authz import issue_token
from mcpgw import McpToolError
from app.tools import LITELLM_API_KEY, LITELLM_BASE_URL, call_tool

async def main():
    async def call(role, tool, args):
        return await call_tool(LITELLM_BASE_URL, LITELLM_API_KEY, issue_token("cp4-verifier", role, ttl=300), tool, args)
    crm = await call("viewer", "read_crm", {"limit": 1})
    assert crm["returned"] == 1 and crm["total"] > 1
    gold = await call("viewer", "query_gold", {"view": "account_facts", "account_id": crm["rows"][0]["id"]})
    assert gold["row_count"] == 1 and type(gold["gold_version"]) is int
    assert (await call("analyst", "read_erp", {"limit": 1}))["returned"] == 1
    try:
        await call("viewer", "read_erp", {})
    except McpToolError as exc:
        assert exc.forbidden
    else:
        raise AssertionError("viewer reached read_erp")

asyncio.run(main())
PY
then pass 'LiteLLM gateway: viewer reads CRM and Gold, analyst reads ERP, viewer denied ERP'
else fail 'LiteLLM gateway'; status=1; fi
exit "$status"
