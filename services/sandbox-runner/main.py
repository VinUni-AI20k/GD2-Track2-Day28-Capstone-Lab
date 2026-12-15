import os
import threading
import time
from contextlib import closing
from secrets import compare_digest

import docker
import requests
from docker.types import LogConfig
from fastapi import FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, ConfigDict, Field

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
TOKEN = os.environ["SANDBOX_TOKEN"].encode()
if not TOKEN:
    raise ValueError("Missing SANDBOX_TOKEN")
RUNS = Counter("day28_sandbox_runs", "Ephemeral Python executions", ["outcome"])
SLOTS = threading.BoundedSemaphore(2)
IMAGE = "python:3.12-slim"


class Run(BaseModel):
    model_config = ConfigDict(extra="forbid")
    code: str = Field(min_length=1, max_length=8000)


def authorize(header):
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not compare_digest(value.encode(), TOKEN):
        raise HTTPException(401, "Unauthorized")


def execute(code):
    if not SLOTS.acquire(blocking=False):
        raise HTTPException(429, "Sandbox busy")
    outcome = "error"
    client = container = None
    try:
        client = docker.from_env(timeout=15)
        runtime = "runsc" if "runsc" in client.info()["Runtimes"] else "runc"
        container = client.containers.create(
            IMAGE, ["python", "-I", "-B", "-u", "-c", code],
            network_mode="none", read_only=True, user="65534:65534",
            cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
            tmpfs={"/tmp": "rw,noexec,nosuid,nodev,size=16m,mode=1777"},
            pids_limit=48, mem_limit="128m", memswap_limit="128m",
            nano_cpus=500_000_000, runtime=runtime, working_dir="/tmp",
            log_config=LogConfig(type="json-file", config={"max-size": "128k", "max-file": "1"}),
            labels={"vin-day28": "sandbox-job"},
        )
        start = time.monotonic()
        container.start()
        timed_out = False
        try:
            container.wait(timeout=10)
        except requests.exceptions.RequestException:
            container.reload()
            if container.status == "running":
                timed_out = True
                container.kill()
                container.wait(timeout=5)
            else:
                raise
        container.reload()
        state = container.attrs["State"]
        outcome = "timeout" if timed_out else ("ok" if state["ExitCode"] == 0 else "error")
        return {
            "exit_code": state["ExitCode"], "timed_out": timed_out,
            "stdout": container.logs(stderr=False).decode(errors="replace")[:4000],
            "stderr": container.logs(stdout=False).decode(errors="replace")[:2000],
            "oom_killed": state["OOMKilled"], "runtime": container.attrs["HostConfig"]["Runtime"],
            "seconds": round(time.monotonic() - start, 3),
        }
    except (docker.errors.DockerException, requests.exceptions.RequestException):
        raise HTTPException(503, "Sandbox runtime unavailable") from None
    finally:
        try:
            if container is not None:
                container.remove(force=True, v=True)
        finally:
            if client is not None:
                client.close()
            SLOTS.release()
            RUNS.labels(outcome).inc()


@app.get("/health")
def health():
    with closing(docker.from_env()) as client:
        client.images.get(IMAGE)
    return {"status": "ok"}


@app.post("/run")
def run(body: Run, authorization: str = Header("")):
    authorize(authorization)
    return execute(body.code)


@app.get("/probe")
def probe(authorization: str = Header("")):
    authorize(authorization)
    result = execute("import platform; print(platform.release())")
    if result["exit_code"]:
        raise HTTPException(503, "Probe failed")
    return {"kernel": result["stdout"].strip(), "runtime": result["runtime"]}


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)
