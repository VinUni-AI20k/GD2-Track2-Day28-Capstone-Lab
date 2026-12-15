import json
import threading

import pytest
import yaml

from app.main import create_app
from app.model import TOPICS, TABLES
from app.pipeline import LOCK, StepError
from conftest import ApiClient, account, restart, run_all, STAMP


def versions(p):
    return {name: p.lake.version(name) for name in TABLES}


def test_real_delta_version_zero_replay_and_idle(pipeline):
    p = pipeline
    result = run_all(p)
    assert result["publish"]["gold_version"] == 0
    assert all(p.lake.version(name) == 0 for name in TABLES if name != "quarantine/cdc_events")
    rows = p.gold_rows("account_facts")["rows"]
    assert rows[0]["confirmed_orders"] == 2
    assert rows[0]["confirmed_total_vnd"] == 5000000
    assert rows[0]["open_credit_requests"] == 1
    assert rows[1]["confirmed_orders"] == 0
    assert p.gold_rows("region_summary")["rows"][1]["active_accounts"] == 0
    before_versions = versions(p)
    before_manifest = p.publication()
    before_lineage = p.lake.lineage(200)
    for _ in range(2):
        assert p.execute("bronze", "idle") == {"changed": False, "rows": 0, "quarantined": 0, "bronze_version": 0}
    assert p.lake.lineage(200) == before_lineage
    assert not run_all(p)["publish"]["changed"]
    assert versions(p) == before_versions
    assert p.publication() == before_manifest
    assert p.metrics.steps.labels("bronze", "ok")._value.get() == 4


@pytest.mark.parametrize("point", ["after_quarantine", "after_bronze", "after_gold", "after_postgres"])
def test_crash_recovery_at_durable_boundaries(pipeline, point):
    p = pipeline
    topic = "vin.crm.accounts"
    # bad/good/bad/good/bad: after quarantine a max(quarantine) checkpoint
    # would lose the good interleaved rows. Contiguous extension must stop.
    p.kafka.raw(topic, b'{"id":"bad"}', b'{}')
    p.kafka.add("accounts", account("C-3"))
    p.kafka.raw(topic, b'{"id":"bad"}', b'{}')
    p.kafka.add("accounts", account("C-4"))
    p.kafka.raw(topic, b'{"id":"bad"}', b'{}')
    def crash(where):
        if where == point:
            raise RuntimeError("simulated crash")
    p.fault = crash
    with pytest.raises(RuntimeError, match="simulated"):
        run_all(p)
    before = versions(p)
    if point == "after_quarantine":
        assert p.processed()[0][topic] == -1
    if point == "after_postgres":
        pending = p.lake.get("manifests/pending.json")
        assert p.serving.rows[0]["published_at"] == pending["published_at"]
    p = restart(p)
    assert p.execute("bronze", "recover")["changed"]
    run_all(p)
    assert p.lake.read("quarantine/cdc_events").num_rows == 3
    assert p.lake.read("bronze/cdc").num_rows == 8
    assert p.processed()[0][topic] == 6
    assert [r["account_id"] for r in p.gold_rows("account_facts")["rows"]] == ["C-1", "C-2", "C-3", "C-4"]
    assert all(before[name] is None or p.lake.version(name) == before[name] for name in TABLES)
    assert not p.execute("bronze", "idle")["changed"]
    if point == "after_postgres":
        assert p.publication()["published_at"] == pending["published_at"]


def test_contiguous_quarantine_after_existing_bronze(pipeline):
    p = pipeline
    run_all(p)
    topic = "vin.crm.accounts"
    p.kafka.raw(topic, b'{"id":"bad"}', b'{}')
    p.kafka.add("accounts", account(credit_vnd=200000000), op="u")
    p.kafka.raw(topic, b'{"id":"bad"}', b'{}')
    p.kafka.add("accounts", account("C-3"))
    p.kafka.raw(topic, b'{"id":"C-3"}', None)
    def crash(point):
        if point == "after_quarantine":
            raise RuntimeError("crash")
    p.fault = crash
    with pytest.raises(RuntimeError):
        p.execute("bronze", "crash")
    assert p.processed()[0][topic] == 2
    p = restart(p)
    assert p.execute("bronze", "recover")["rows"] == 2
    assert p.processed()[0][topic] == 6
    assert p.lake.read("quarantine/cdc_events").num_rows == 3
    assert p.metrics.quarantined.labels(topic, "invalid_key")._value.get() == 2
    run_all(p)
    assert not p.execute("bronze", "idle")["changed"]


def test_contract_fail_then_fix_and_persistent_signal(pipeline):
    p = pipeline
    run_all(p)
    old = p.publication()
    p.kafka.add("accounts", account(credit_vnd=401000000), op="u")
    p.execute("bronze", "bad")
    p.execute("silver", "bad")
    with pytest.raises(StepError) as error:
        p.execute("contract", "bad")
    assert error.value.status == 422
    assert error.value.body["failed"][0]["name"] == "accounts_credit_cap"
    assert error.value.body["failed"][0]["keys"] == ["C-1"]
    assert p.lake.children("quarantine/contract")
    assert p.publication() == old
    assert p.gold_rows("account_facts")["rows"][0]["credit_vnd"] == 100000000
    assert not p.execute("bronze", "idle-after-fail")["changed"]
    p = restart(p)
    assert p.metrics.contract._value.get() == 0
    # A contract file change requires re-evaluation even without Kafka events.
    p.contract_path.write_text(p.contract_path.read_text() + "\n# revised\n")
    assert p.execute("bronze", "new-contract")["changed"]
    p.kafka.add("accounts", account(credit_vnd=200000000), op="u")
    run_all(p)
    assert p.publication()["gold_version"] == old["gold_version"] + 1
    assert restart(p).metrics.contract._value.get() == 1


def test_contract_sql_error_is_500_and_try_cast_is_null(pipeline):
    p = pipeline
    p.kafka.add("accounts", account(credit_vnd="nonsense"), op="u")
    p.execute("bronze", "run")
    p.execute("silver", "run")
    assert p.lake.read("silver/accounts").to_pylist()[0]["credit_vnd"] is None
    with pytest.raises(StepError) as error:
        p.execute("contract", "run")
    assert any(c["name"] == "accounts_amount" for c in error.value.body["failed"])
    spec = yaml.safe_load(p.contract_path.read_text())
    spec["datasets"][0]["checks"][0]["sql"] = "SELECT nonexistent FROM accounts"
    p.contract_path.write_text(yaml.safe_dump(spec))
    with ApiClient(create_app(p, "secret")) as client:
        response = client.post("/steps/contract", json={"airflow_run_id": "broken-sql"}, headers={"Authorization": "Bearer secret"})
    assert response.status_code == 500
    assert p.metrics.steps.labels("contract", "error")._value.get() == 1


def test_409_guards_and_contract_hash(pipeline):
    p = pipeline
    for step in ("silver", "contract", "gold", "publish"):
        with pytest.raises(StepError) as error:
            p.execute(step, "early")
        assert error.value.status == 409
    p.execute("bronze", "run")
    p.execute("silver", "run")
    with pytest.raises(StepError):
        p.execute("gold", "no-contract")
    p.execute("contract", "run")
    with pytest.raises(StepError):
        p.execute("publish", "no-gold")
    p.execute("gold", "run")
    p.contract_path.write_text(p.contract_path.read_text() + "\n# changed hash\n")
    for step in ("gold", "publish"):
        with pytest.raises(StepError) as error:
            p.execute(step, "changed-hash")
        assert error.value.status == 409
    run_all(p)
    p.kafka.add("accounts", account(credit_vnd=200000000), op="u")
    p.execute("bronze", "new-bronze")
    with pytest.raises(StepError):
        p.execute("publish", "stale-silver")
    p.execute("silver", "new-silver")
    with pytest.raises(StepError):
        p.execute("gold", "stale-approval")
    p.execute("contract", "approved")
    with pytest.raises(StepError):
        p.execute("publish", "stale-gold")


def test_delete_account_with_cascades(pipeline):
    p = pipeline
    run_all(p)
    # Retain C-2 and seed child rows so the non-empty checks still pass.
    p.kafka.add("orders", {"id": "O-4", "account_id": "C-2", "amount_vnd": 0, "status": "draft", "updated_at": STAMP})
    p.kafka.add("credit_requests", {"id": "R-2", "account_id": "C-2", "requested_vnd": 1, "reason": "ok",
                                   "status": "approved", "idempotency_key": "key-0002", "updated_at": STAMP})
    for name, ids in (("accounts", ["C-1"]), ("orders", ["O-1", "O-2", "O-3"]), ("credit_requests", ["R-1"])):
        for id in ids:
            p.kafka.add(name, op="d", key={"id": id})
    run_all(p)
    assert [r["account_id"] for r in p.serving.rows] == ["C-2"]
    assert p.gold_rows("account_facts")["rows"][0]["confirmed_orders"] == 0
    with ApiClient(create_app(p, "secret")) as client:
        assert client.get("/facts/C-1", headers={"Authorization": "Bearer secret"}).status_code == 404


def test_gold_time_travel_and_pending_publication(pipeline):
    p = pipeline
    run_all(p)
    old = p.gold_rows("account_facts")
    old_regions = p.gold_rows("region_summary")
    p.kafka.add("accounts", account(credit_vnd=200000000), op="u")
    for step in ("bronze", "silver", "contract", "gold"):
        p.execute(step, "not-published")
    assert p.lake.version("gold/account_facts") == 1
    assert p.gold_rows("account_facts") == old
    assert p.gold_rows("region_summary") == old_regions
    assert p.execute("bronze", "recover")["changed"]
    p.execute("publish", "finish")
    assert p.gold_rows("account_facts")["rows"][0]["credit_vnd"] == 200000000


def test_unchanged_gold_new_bronze_serving_repair(pipeline):
    p = pipeline
    run_all(p)
    old = p.publication()
    p.kafka.add("accounts", account(updated_at="2026-12-15T01:00:00Z"), op="u")
    result = run_all(p)
    assert not result["gold"]["changed"]
    assert not result["publish"]["changed"]
    assert p.publication()["published_at"] == old["published_at"]
    assert p.publication()["gold_version"] == old["gold_version"]
    assert p.publication()["bronze_version"] == 1
    assert not p.execute("bronze", "idle")["changed"]
    p.serving.rows.pop()
    assert p.execute("publish", "repair")["serving_repaired"]
    p.serving.rows[0]["gold_version"] = 999
    assert p.execute("publish", "repair-version")["serving_repaired"]
    assert all(r["published_at"] == old["published_at"] for r in p.serving.rows)


@pytest.mark.parametrize("missing", [False, True])
def test_recreated_and_missing_topic_fail(pipeline, missing):
    run_all(pipeline)
    topic = next(iter(TOPICS))
    if missing:
        del pipeline.kafka.events[topic]
    else:
        pipeline.kafka.events[topic] = []
    with pytest.raises(RuntimeError, match="infra/debezium/README.md"):
        pipeline.execute("bronze", "recreated")


def test_api_auth_shapes_lineage_bounds_and_metrics_restore(pipeline):
    p = pipeline
    headers = {"Authorization": "Bearer secret"}
    with ApiClient(create_app(p, "secret")) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/metrics").status_code == 200
        for path in ("/facts/C-1", "/publication", "/gold/account_facts", "/gold/region_summary", "/tables", "/lineage/events"):
            assert client.get(path).status_code == 401
            if path != "/tables":
                assert client.get(path, headers=headers).status_code == 503
        for step in ("docs_bronze", "unknown"):
            assert client.post("/steps/" + step, json={"airflow_run_id": "run"}, headers=headers).status_code == 404
        run_all(p)
        pub = client.get("/publication", headers=headers).json()
        assert set(pub) == {"gold_version", "region_summary_version", "published_at", "cdc_delay_seconds"}
        fact = client.get("/facts/C-1", headers=headers).json()
        assert fact["gold_version"] == 0
        assert "rows" not in fact
        assert client.get("/gold/account_facts", headers=headers).json() == p.gold_rows("account_facts")
        for limit in (0, 201):
            assert client.get(f"/lineage/events?limit={limit}", headers=headers).status_code == 422
        events = client.get("/lineage/events?limit=200", headers=headers).json()["events"]
        assert len(events) == 10
        assert events == sorted(events, key=lambda e: e["eventTime"], reverse=True)
        gold = [e for e in events if e["job"]["name"] == "silver_to_gold"]
        assert {e["eventType"] for e in gold} == {"START", "COMPLETE"}
        assert gold[0]["run"]["runId"] == gold[1]["run"]["runId"]
        assert gold[0]["outputs"][0]["facets"]["version"]["datasetVersion"] == "0"
        assert gold[0]["outputs"][0]["outputFacets"]["outputStatistics"]["rowCount"] == 2
    restored = restart(p).metrics
    assert restored.gold._value.get() == 0
    assert restored.published._value.get() > 0
    assert restored.delay._value.get() >= 0
    assert restored.cdc._value.get() == 1
    assert restored.contract._value.get() == 1


def test_refuse_start_without_token(pipeline, monkeypatch):
    monkeypatch.delenv("PIPELINE_TOKEN", raising=False)
    with pytest.raises(RuntimeError, match="PIPELINE_TOKEN"):
        with ApiClient(create_app(pipeline)):
            pass


def test_process_wide_lock_409(pipeline):
    LOCK.acquire()
    errors = []
    def second_request():
        try:
            pipeline.execute("bronze", "concurrent")
        except StepError as error:
            errors.append(error)
    thread = threading.Thread(target=second_request)
    try:
        thread.start()
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert errors[0].status == 409
    finally:
        LOCK.release()


def test_lineage_write_failure_does_not_corrupt_data(pipeline, monkeypatch, caplog):
    put = pipeline.lake.put
    def failing_lineage(name, value):
        if name.startswith("lineage/"):
            raise OSError("lineage storage unavailable")
        return put(name, value)
    monkeypatch.setattr(pipeline.lake, "put", failing_lineage)
    run_all(pipeline)
    assert pipeline.publication()["gold_version"] == 0
    assert "Could not write" in caplog.text


def test_envelope_validation_quarantine_and_tombstone(pipeline):
    p = pipeline
    topic = "vin.crm.accounts"
    events = [
        (b'{}', b'{}', "invalid_key"),
        (b'{"id":"C-4"}', b'not-json', "invalid_json"),
        (b'{"id":"C-4"}', b'{"op":"x"}', "invalid_op"),
        (b'{"id":"C-4"}', b'{"op":"u","after":{"id":"C-4"}}', "invalid_after"),
        (b'{"id":"C-4"}', json.dumps({"op":"c","after":account("C-5")}).encode(), "invalid_after"),
        (b'{"id":"C-4"}', json.dumps({"op":"c","after":account("C-4")}).encode(), "invalid_source"),
        (b'{"id":"C-4"}', None, "tombstone"),
    ]
    for key, value, _ in events:
        p.kafka.raw(topic, key, value)
    result = run_all(p)
    assert result["bronze"]["quarantined"] == len(events)
    assert p.lake.read("bronze/cdc").num_rows == 6
    assert [r["reason"] for r in p.lake.read("quarantine/cdc_events").to_pylist()] == [r for _, _, r in events]
    assert not p.execute("bronze", "idle")["changed"]


def test_quarantine_only_poll_does_not_rebuild_gold(pipeline):
    p = pipeline
    run_all(p)
    previous = p.publication()
    before = p.lake.lineage(200)
    p.kafka.raw("vin.crm.accounts", b'{"id":"malformed"}', b'{}')
    result = p.execute("bronze", "invalid-only")
    assert result == {"changed": False, "rows": 0, "quarantined": 1, "bronze_version": 0}
    assert p.lake.lineage(200) == before
    assert p.publication() == previous
    assert p.execute("bronze", "replay")["quarantined"] == 0


def test_contract_report_caps_offending_keys_at_twenty(pipeline):
    p = pipeline
    run_all(p)
    for index in range(25):
        p.kafka.add("accounts", account(f"C-{index + 100}", credit_vnd=401000000))
    p.execute("bronze", "many-bad")
    p.execute("silver", "many-bad")
    with pytest.raises(StepError) as error:
        p.execute("contract", "many-bad")
    failed = error.value.body["failed"]
    assert failed[0]["name"] == "accounts_credit_cap"
    assert failed[0]["count"] == 25
    assert len(failed[0]["keys"]) == 20
    assert any(e["eventType"] == "FAIL" and e["job"]["name"] == "contract_check" for e in p.lake.lineage(10))


def test_delay_uses_newest_bronze_source_time_and_never_goes_negative(pipeline):
    p = pipeline
    run_all(p)
    manifest = p.publication()
    from datetime import datetime
    seconds = datetime.fromisoformat(manifest["published_at"].replace("Z", "+00:00")).timestamp()
    assert manifest["cdc_delay_seconds"] == seconds - 1797292800000 / 1000
    p.kafka.add("accounts", account(), op="u", value={"op":"u", "after":account(), "source":{"ts_ms":9999999999999}})
    run_all(p)
    assert p.publication()["published_at"] == manifest["published_at"]
    assert p.publication()["cdc_delay_seconds"] == manifest["cdc_delay_seconds"]
