"""One-shot Connect registration. The worker resolves the password internally."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = "http://connect:8083/connectors/day28-postgres"
CONFIG = {
    "connector.class": "io.debezium.connector.postgresql.PostgresConnector",
    "tasks.max": "1",
    "database.hostname": "postgres",
    "database.port": "5432",
    "database.user": "cdc",
    "database.password": "${env:CDC_PASSWORD}",
    "database.dbname": "capstone",
    "topic.prefix": "vin",
    "plugin.name": "pgoutput",
    "slot.name": "day28_slot",
    "publication.name": "day28_publication",
    "publication.autocreate.mode": "disabled",
    "table.include.list": "crm.accounts,erp.orders,erp.credit_requests",
    "snapshot.mode": "initial",
    "key.converter": "org.apache.kafka.connect.json.JsonConverter",
    "key.converter.schemas.enable": "false",
    "value.converter": "org.apache.kafka.connect.json.JsonConverter",
    "value.converter.schemas.enable": "false",
}


def call(path, payload=None):
    req = Request(URL + path, data=json.dumps(payload).encode() if payload else None,
                  headers={"Content-Type": "application/json"}, method="PUT" if payload else "GET")
    with urlopen(req, timeout=15) as res:
        return json.load(res)


def register():
    for _ in range(30):
        try:
            try:
                existing = call("/config")
            except HTTPError as err:
                if err.code != 404:
                    raise
                existing = {}
            if any(existing.get(k) != v for k, v in CONFIG.items()):
                call("/config", CONFIG)
            status = call("/status")
            states = [task["state"] for task in status["tasks"]]
            if status["connector"]["state"] == "RUNNING" and states == ["RUNNING"]:
                print("day28-postgres: RUNNING, task 0: RUNNING")
                return
            if "FAILED" in states:
                raise SystemExit("CDC task failed. Check connect logs locally.")
        except HTTPError as err:
            if err.code not in (404, 409, 500, 503):
                raise SystemExit(f"Connect rejected configuration: HTTP {err.code}") from None
        except (URLError, TimeoutError):
            pass
        time.sleep(2)
    raise SystemExit("CDC registration timed out")


if __name__ == "__main__":
    register()
