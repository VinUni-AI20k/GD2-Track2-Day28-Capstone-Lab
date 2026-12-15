import logging
import os
import secrets
import threading
import time

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Gauge, generate_latest
from pydantic import BaseModel

from vinpipe import docs, lake, lineage, steps

log = logging.getLogger("pipeline")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

STEPS = {
    "bronze": steps.step_bronze,
    "silver": steps.step_silver,
    "contract": steps.step_contract,
    "gold": steps.step_gold,
    "publish": steps.step_publish,
    "docs_bronze": docs.step_docs_bronze,
    "docs_silver": docs.step_docs_silver,
    "docs_contract": docs.step_docs_contract,
    "docs_embed": docs.step_docs_embed,
}

STEP_TOTAL = Counter("day28_pipeline_steps_total", "Số lần chạy bước pipeline", ["step", "outcome"])
STEP_SECONDS = Gauge("day28_pipeline_step_duration_seconds", "Thời gian chạy lần gần nhất", ["step"])
STEP_LAST = Gauge("day28_pipeline_step_last_run_seconds", "Unix time lần chạy gần nhất (nhịp tim)", ["step"])
GOLD_VERSION = Gauge("day28_pipeline_gold_version", "Phiên bản Gold đã công bố")
PUBLISHED = Gauge("day28_pipeline_published_seconds", "Unix time lần công bố Gold gần nhất")
CDC_DELAY = Gauge("day28_pipeline_cdc_delay_seconds", "Độ trễ từ sự kiện nguồn tới lúc công bố")
CONTRACT_FAIL = Counter("day28_pipeline_contract_failures_total", "Số lần contract vi phạm", ["scope"])
QUARANTINED = Counter("day28_pipeline_quarantined_total", "Số bản ghi/kiểm tra bị quarantine", ["kind"])

app = FastAPI(title="vin-day28 pipeline")
lock = threading.Lock()


class StepBody(BaseModel):
    airflow_run_id: str = "manual"


def require_token(authorization: str = Header(default="")):
    expected = os.environ["PIPELINE_TOKEN"]
    token = authorization.removeprefix("Bearer ").strip()
    if not token or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=401, detail="unauthorized")


def refresh_gauges():
    manifest = lake.get_json(steps.MANIFEST)
    if manifest:
        GOLD_VERSION.set(manifest["gold_version"])
        PUBLISHED.set(manifest["published_ms"] / 1000)
        if manifest.get("cdc_delay_seconds") is not None:
            CDC_DELAY.set(manifest["cdc_delay_seconds"])
    return manifest


@app.on_event("startup")
def startup():
    try:
        refresh_gauges()
    except Exception as exc:
        log.warning("chưa đọc được manifest: %s", exc)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/steps/{step}", dependencies=[Depends(require_token)])
def run_step(step: str, body: StepBody):
    fn = STEPS.get(step)
    if fn is None:
        raise HTTPException(status_code=404, detail=f"không có bước {step}")
    with lock:
        started = time.time()
        STEP_LAST.labels(step).set(started)
        lineage.emit(step, "START", body.airflow_run_id)
        try:
            result = fn(body.airflow_run_id)
        except steps.ContractViolation as exc:
            STEP_TOTAL.labels(step, "contract_failed").inc()
            CONTRACT_FAIL.labels(exc.report["scope"]).inc()
            QUARANTINED.labels("contract").inc(len(exc.report["failed"]))
            lineage.emit(step, "FAIL", body.airflow_run_id, error=str(exc))
            log.warning("%s: %s", step, exc)
            return JSONResponse(status_code=422, content={
                "changed": False, "message": str(exc), "scope": exc.report["scope"],
                "failed": [{k: f[k] for k in ("dataset", "check", "violations")} for f in exc.report["failed"]]})
        except steps.GuardError as exc:
            STEP_TOTAL.labels(step, "guard").inc()
            lineage.emit(step, "FAIL", body.airflow_run_id, error=str(exc))
            return JSONResponse(status_code=409, content={"changed": False, "message": str(exc)})
        except Exception as exc:
            STEP_TOTAL.labels(step, "error").inc()
            lineage.emit(step, "FAIL", body.airflow_run_id, error=f"{type(exc).__name__}: {exc}")
            log.exception("bước %s lỗi", step)
            raise HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}")
        finally:
            STEP_SECONDS.labels(step).set(time.time() - started)
        lineage.emit(step, "COMPLETE", body.airflow_run_id, inputs=result.inputs, outputs=result.outputs)
        STEP_TOTAL.labels(step, "changed" if result["changed"] else "unchanged").inc()
        if result.get("quarantined"):
            QUARANTINED.labels("cdc").inc(result["quarantined"])
        if step == "publish":
            refresh_gauges()
        return {"step": step, **result}


@app.get("/publication", dependencies=[Depends(require_token)])
def publication():
    manifest = lake.get_json(steps.MANIFEST)
    if not manifest:
        raise HTTPException(status_code=404, detail="chưa công bố Gold")
    return manifest


_cache = {}


def published_table(path, version_key):
    manifest = publication()
    version = manifest[version_key]
    key = (path, version)
    if key not in _cache:
        _cache.clear()
        _cache[key] = lake.read(path, version=version).to_pylist()
    return manifest, _cache[key]


@app.get("/facts/{account_id}", dependencies=[Depends(require_token)])
def facts(account_id: str):
    manifest, rows = published_table(steps.GOLD_FACTS, "gold_version")
    for row in rows:
        if row["account_id"] == account_id:
            return {"gold_version": manifest["gold_version"], "published_at": manifest["published_at"], **row}
    raise HTTPException(status_code=404, detail=f"không có {account_id} trong Gold v{manifest['gold_version']}")


@app.get("/gold/region_summary", dependencies=[Depends(require_token)])
def region_summary():
    manifest = lake.get_json(steps.MANIFEST)
    if not manifest:
        raise HTTPException(status_code=404, detail="chưa công bố Gold")
    rows = lake.read(steps.GOLD_REGION, version=manifest["region_summary_version"]).to_pylist()
    return {"gold_version": manifest["gold_version"], "published_at": manifest["published_at"], "rows": rows}


@app.get("/tables", dependencies=[Depends(require_token)])
def tables():
    out = {}
    for path in ["bronze/cdc", "bronze/documents", "silver/accounts", "silver/orders", "silver/credit_requests",
                 "silver/documents", steps.GOLD_FACTS, steps.GOLD_REGION, steps.CDC_QUARANTINE,
                 steps.CONTRACT_QUARANTINE]:
        if lake.exists(path):
            dt = lake.table(path)
            out[path] = {"version": dt.version(), "rows": dt.to_pyarrow_dataset().count_rows()}
        else:
            out[path] = None
    return out


@app.get("/lineage/events", dependencies=[Depends(require_token)])
def lineage_events(limit: int = 20):
    return {"events": lineage.recent(max(1, min(limit, 200)))}


@app.get("/contracts/latest", dependencies=[Depends(require_token)])
def contract_latest(scope: str = "core"):
    report = lake.get_json(f"contracts/latest_{scope}.json")
    if not report:
        raise HTTPException(status_code=404, detail="chưa có báo cáo contract")
    return report


@app.get("/metrics")
def metrics():
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)
