import copy
import asyncio
import json
import sys
from pathlib import Path

import pytest
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.model import TOPICS
from app.pipeline import Pipeline
from app.storage import Lake

ROOT = Path(__file__).resolve().parents[3]
STAMP = "2026-12-15T00:00:00Z"


class ApiClient:
    """Run ASGI lifespan explicitly with the pinned httpx transport."""
    def __init__(self, app):
        self.app = app

    def __enter__(self):
        self.runner = asyncio.Runner()
        self.lifespan = self.app.router.lifespan_context(self.app)
        try:
            self.runner.run(self.lifespan.__aenter__())
        except Exception:
            self.runner.close()
            raise
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://test")
        return self

    def __exit__(self, *args):
        self.runner.run(self.client.aclose())
        self.runner.run(self.lifespan.__aexit__(*args))
        self.runner.close()

    def get(self, *args, **kwargs):
        return self.runner.run(self.client.get(*args, **kwargs))

    def post(self, *args, **kwargs):
        return self.runner.run(self.client.post(*args, **kwargs))


class FakeKafka:
    def __init__(self):
        self.events = {topic: [] for topic in TOPICS}

    def add(self, table, after=None, op="c", key=None, value=None):
        topic = next(t for t, name in TOPICS.items() if name == table)
        key = key or {"id": after["id"]}
        if value is None:
            value = {"op": op, "after": after, "source": {"ts_ms": 1797292800000}}
        self.raw(topic, json.dumps(key).encode(), json.dumps(value).encode())

    def raw(self, topic, key, value):
        self.events[topic].append((topic, len(self.events[topic]), key, value))

    def batch(self, processed):
        result = []
        for topic in TOPICS:
            if topic not in self.events or processed[topic] + 1 > len(self.events[topic]):
                raise RuntimeError("Topic recreated/missing: see infra/debezium/README.md")
            result.extend(self.events[topic][processed[topic] + 1:])
        return result


class FakeServing:
    def __init__(self):
        self.rows = []
        self.calls = 0

    def sync(self, rows, version, published_at):
        self.calls += 1
        if len(self.rows) == len(rows) and all(r["gold_version"] == version for r in self.rows):
            return False
        # Fake the atomic commit, retaining the production skip/repair decision.
        self.rows = [{**copy.deepcopy(r), "gold_version": version, "published_at": published_at} for r in rows]
        return True


def account(id="C-1", **changes):
    return {"id": id, "display_name": "Công ty Giấy", "region": "Miền Bắc", "segment": "sme",
            "status": "active", "credit_vnd": 100000000, "updated_at": STAMP, **changes}


@pytest.fixture
def pipeline(tmp_path):
    kafka = FakeKafka()
    kafka.add("accounts", account())
    kafka.add("accounts", account("C-2", region="Miền Nam", status="paused"))
    for index, status in enumerate(("draft", "confirmed", "paid"), 1):
        kafka.add("orders", {"id": f"O-{index}", "account_id": "C-1", "amount_vnd": index * 1000000,
                             "status": status, "updated_at": STAMP})
    kafka.add("credit_requests", {"id": "R-1", "account_id": "C-1", "requested_vnd": 1000000,
                                 "reason": "Mở rộng", "status": "submitted", "idempotency_key": "key-0001", "updated_at": STAMP})
    contract = tmp_path / "crm_erp.yaml"
    contract.write_bytes((ROOT / "contracts/crm_erp.yaml").read_bytes())
    return Pipeline(Lake(str(tmp_path / "lake")), kafka, FakeServing(), contract, cdc_probe=lambda: True)


def run_all(pipeline):
    return {step: pipeline.execute(step, "test-run") for step in ("bronze", "silver", "contract", "gold", "publish")}


def restart(pipeline):
    return Pipeline(pipeline.lake, pipeline.kafka, pipeline.serving, pipeline.contract_path, cdc_probe=lambda: True)
