import hmac
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .pipeline import Pipeline, StepError


class Run(BaseModel):
    airflow_run_id: str = Field(min_length=1, max_length=512)


def create_app(pipeline=None, token=None):
    secret = token if token is not None else os.getenv("PIPELINE_TOKEN", "")

    @asynccontextmanager
    async def lifespan(app):
        if not secret:
            raise RuntimeError("PIPELINE_TOKEN must be set and non-empty")
        app.state.pipeline = pipeline or Pipeline()
        yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def authenticate(request: Request, call_next):
        if request.url.path not in ("/health", "/metrics"):
            provided = request.headers.get("authorization", "")
            expected = "Bearer " + secret
            if not secret or not hmac.compare_digest(provided.encode(), expected.encode()):
                return JSONResponse({"message": "Unauthorized"}, status_code=401,
                                    headers={"WWW-Authenticate": "Bearer"})
        return await call_next(request)

    @app.exception_handler(StepError)
    async def step_error(request, error):
        return JSONResponse(error.body, status_code=error.status)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(app.state.pipeline.metrics.registry), media_type=CONTENT_TYPE_LATEST)

    @app.post("/steps/{name}")
    def step(name: str, body: Run):
        try:
            return app.state.pipeline.execute(name, body.airflow_run_id)
        except StepError:
            raise
        except Exception:
            logging.getLogger(__name__).exception("Pipeline step %s failed", name)
            return JSONResponse({"message": "Internal pipeline error; inspect pipeline logs"}, status_code=500)

    @app.get("/publication")
    def publication():
        manifest = app.state.pipeline.publication()
        return {key: manifest[key] for key in ("gold_version", "region_summary_version", "published_at", "cdc_delay_seconds")}

    @app.get("/gold/account_facts")
    def facts():
        return app.state.pipeline.gold_rows("account_facts")

    @app.get("/gold/region_summary")
    def regions():
        return app.state.pipeline.gold_rows("region_summary")

    @app.get("/facts/{account_id}")
    def fact(account_id: str):
        result = facts()
        row = next((row for row in result.pop("rows") if row["account_id"] == account_id), None)
        if row is None:
            raise StepError(404, "Account not in published Gold")
        return {**row, **result}

    @app.get("/lineage/events")
    def events(limit: int = Query(default=20, ge=1, le=200)):
        manifest = app.state.pipeline.publication()
        return {"gold_version": manifest["gold_version"], "events": app.state.pipeline.lake.lineage(limit)}

    @app.get("/tables")
    def tables():
        return app.state.pipeline.tables()

    return app


app = create_app()
