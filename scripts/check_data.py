import json
import time
import uuid
import sys
from datetime import datetime, timezone
from runtime import sql, http, values, ENV
from lab import check, verify

env = values(ENV)
request_id = "verify-" + uuid.uuid4().hex[:10]


def api(path, data=None):
    return http(28116, path, env["PIPELINE_TOKEN"], data)[1]


def run(step):
    return api("/steps/" + step, {"airflow_run_id": request_id})


def wait(read, test, timeout=155):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = read()
        if test(value):
            return value
        time.sleep(4)
    raise RuntimeError("Timed out waiting for scheduled pipeline: " + str(value)[:300])


def summary():
    print("Manifest:", api("/publication"))
    print("Tables:", api("/tables"))
    print(sql("""SELECT dag_id,task_id,state,try_number, start_date FROM task_instance
        WHERE dag_id LIKE 'day28%' ORDER BY start_date DESC NULLS LAST LIMIT 15""", "airflow"))
    print("Last steps:", [(i["job"]["name"],i["eventType"]) for i in api("/lineage/events?limit=10")])


def validate(log):
    log(f"CP3 check {request_id}, Airflow scheduled CDC with no manual publish")
    baseline = wait(lambda: api("/publication"), bool)
    initial = api("/tables")
    log(json.dumps(initial))
    docs = api("/contracts/latest")["docs"]
    if not docs:
        for step in ("docs_bronze","docs_silver","docs_contract","docs_embed"):
            log(f"{step}: {run(step)}")
    counts = api("/contracts/latest")
    log(f"Contracts: {len(counts['valid']['checks'])} CDC, {len(counts['docs']['checks'])} documents")
    for _ in range(2):
        result = run("bronze")
        check(result["rows"] == 0, "Replay duplicated events or source is not idle")
        log(f"Replay: {result}")
    check(api("/tables")["bronze/cdc"] == initial["bronze/cdc"], "Bronze changed")
    check(api("/publication") == baseline, "Replay changed publication")
    customer, old, timestamp = sql("""SELECT id,credit_vnd,updated_at FROM crm.accounts
        WHERE credit_vnd>1000000 AND segment='sme' ORDER BY id LIMIT 1;""").split("|")
    test_id = "C-" + str(uuid.uuid4().int % 10**12 + 100000)
    def version():
        return api("/publication")["gold_version"]
    def next_version(v):
        return wait(version, lambda n: n > v)
    def fact(cid):
        return http(28116, "/facts/"+cid, env["PIPELINE_TOKEN"], allowed=(200,404))
    def restore():
        sql(f"""BEGIN; UPDATE crm.accounts SET credit_vnd={old}, updated_at='{timestamp}' WHERE id='{customer}';
               DELETE FROM crm.accounts WHERE id='{test_id}'; COMMIT;""")
    restored = False
    try:
        v = version()
        t = time.monotonic()
        changed = int(old)-1000000
        sql(f"""BEGIN; UPDATE crm.accounts SET credit_vnd={changed}, updated_at=now() WHERE id='{customer}';
        INSERT INTO crm.accounts(id,display_name,region,segment,status,credit_vnd)
        VALUES ('{test_id}','Công ty kiểm tra CDC','Hà Nội','sme','active',10000000); COMMIT;""")
        v1 = next_version(v)
        check(fact(customer)[1]["credit_vnd"] == changed and fact(test_id)[0] == 200, "Update/insert missing")
        zero = fact(test_id)[1]
        check(all(zero[field] == 0 for field in ("confirmed_orders", "confirmed_total_vnd", "open_requests")),
              "Customer without transactions must have zero counts and revenue")
        log("Customer without transactions: confirmed_orders=0, confirmed_total_vnd=0, open_requests=0")
        log(f"CRM {customer} {old} -> {changed}, inserted {test_id}, Gold v{v} -> v{v1} after {time.monotonic()-t:.1f}s")
        start = datetime.now(timezone.utc).isoformat()
        sql(f"UPDATE crm.accounts SET credit_vnd=401000000, updated_at=now() WHERE id='{customer}';")
        rejected = wait(lambda: api("/contracts/latest")["rejected"],
                        lambda x: x.get("version",-1)>api("/publication")["source_version"])
        check("credit_cap" in rejected["failed"], "Missing credit_cap error")
        check(version()==v1 and fact(customer)[1]["credit_vnd"] == changed, "Invalid data published")
        check(sql(f"SELECT credit_vnd FROM serving.account_features WHERE account_id='{customer}'")==str(changed),
              "Serving changed")
        status = wait(lambda: sql(f"""SELECT task_id,state,try_number FROM task_instance WHERE dag_id='day28_cdc'
                        AND run_id IN (SELECT run_id FROM task_instance WHERE task_id='contract_check' AND state='failed'
                        AND start_date>='{start}') ORDER BY task_id""","airflow"),
                      lambda text: "silver_to_gold|upstream_failed" in text, 45)
        log(f"Over cap, {rejected['failed']}, unchanged Gold v{v1}, quarantine={api('/contracts/latest')['quarantine'][0]}")
        log(status)
        restore()
        restored = True
        v2 = next_version(v1)
        check(fact(customer)[1]["credit_vnd"]==int(old) and fact(test_id)[0]==404, "Recovery/delete missing")
        check(sql(f"SELECT count(*) FROM serving.account_features WHERE account_id='{test_id}'")=="0", "Delete missing")
        check(api("/tables")["silver/accounts"]["rows"]==initial["silver/accounts"]["rows"],"Silver delete missing")
        log(f"Restored {customer}, deleted {test_id}, Gold v{v1} -> v{v2}, Gold 404 and serving count=0 for deleted ID")
        events = api("/lineage/events?limit=60")
        for e in events:
            if e["eventType"] != "START" and e["job"]["name"] in ("contract","publish"):
                log(f"{e['eventTime']} {e['run']['runId']} {e['job']['name']} {e['eventType']} rows={e['outputs'][0]['facets']['outputStatistics']['rowCount']}")
        check(any(e["eventType"]=="FAIL" for e in events),"Missing failure lineage")
    finally:
        if not restored:
            restore()
    return True


if __name__ == "__main__":
    if "--run" in sys.argv:
        sys.exit(not verify("cp3-lakehouse.txt",validate))
    summary()
