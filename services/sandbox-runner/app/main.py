import hmac
import logging
import os
import time
from contextlib import asynccontextmanager

import docker
from docker.errors import APIError, DockerException, ImageNotFound
from docker.types import LogConfig
from fastapi import FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, Field

SANDBOX_IMAGE = os.environ.get("SANDBOX_IMAGE", "python:3.12-slim")
SANDBOX_TIMEOUT = int(os.environ.get("SANDBOX_TIMEOUT", "10"))
SANDBOX_RUNTIME = os.environ.get("SANDBOX_RUNTIME", "").strip() or None

SANDBOX_RUNS_TOTAL = Counter(
    "day28_sandbox_runs_total",
    "Total sandbox execution runs",
    ["outcome"],
)

LOG = logging.getLogger("uvicorn.error")


def _ensure_image(client: docker.DockerClient) -> None:
    """containers.create() does not pull, so a clean host would have no sandbox image."""
    try:
        client.images.get(SANDBOX_IMAGE)
    except ImageNotFound:
        LOG.info("Pulling sandbox image %s", SANDBOX_IMAGE)
        client.images.pull(SANDBOX_IMAGE)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        _ensure_image(docker.from_env())
    except DockerException as exc:
        # /run tries again, so a temporary registry failure does not stop the service.
        LOG.warning("Sandbox image is not ready: %s", exc)
    yield


app = FastAPI(title="sandbox-runner", lifespan=lifespan)


class RunRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=8000)


def _verify_sandbox_token(authorization: str | None) -> None:
    expected = os.environ.get("SANDBOX_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=500, detail="SANDBOX_TOKEN is not configured")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    provided = authorization.split(" ", 1)[1].strip()
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid sandbox token")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "sandbox-runner"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


def _execute(code: str) -> dict:
    """Run code in a throwaway container. Callers cannot choose image, mounts or network."""
    try:
        client = docker.from_env()
        _ensure_image(client)
    except DockerException as exc:
        raise HTTPException(status_code=503, detail=f"Sandbox image unavailable: {exc}") from exc
    container = None
    timed_out = False
    exit_code = -1
    oom_killed = False
    stdout = ""
    stderr = ""

    create_kwargs: dict = {
        "image": SANDBOX_IMAGE,
        "command": ["python", "-I", "-c", code],
        "network_mode": "none",
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "pids_limit": 64,
        "mem_limit": "128m",
        "memswap_limit": "128m",
        "nano_cpus": 500_000_000,
        "user": "65534:65534",
        "tmpfs": {"/tmp": "rw,noexec,nosuid,size=16m"},
        "detach": True,
        # Endless output must not fill the disk or this service's memory.
        "log_config": LogConfig(type="json-file", config={"max-size": "1m", "max-file": "1"}),
    }
    if SANDBOX_RUNTIME:
        create_kwargs["runtime"] = SANDBOX_RUNTIME

    runtime = ""
    started = time.perf_counter()
    try:
        container = client.containers.create(**create_kwargs)
        container.start()
        try:
            result = container.wait(timeout=SANDBOX_TIMEOUT)
            exit_code = int(result.get("StatusCode", -1))
        except Exception:
            timed_out = True
            exit_code = 137
            try:
                container.kill()
            except APIError:
                pass

        stdout = container.logs(stdout=True, stderr=False).decode("utf-8", errors="replace")[:4000]
        stderr = container.logs(stdout=False, stderr=True).decode("utf-8", errors="replace")[:2000]
        container.reload()
        runtime = container.attrs.get("HostConfig", {}).get("Runtime", "")
        oom_killed = bool(container.attrs.get("State", {}).get("OOMKilled", False))
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except APIError:
                pass

    seconds = round(time.perf_counter() - started, 3)
    outcome = "timeout" if timed_out else ("ok" if exit_code == 0 else "error")
    SANDBOX_RUNS_TOTAL.labels(outcome=outcome).inc()

    return {
        "exit_code": exit_code,
        "timed_out": timed_out,
        "oom_killed": oom_killed,
        "stdout": stdout,
        "stderr": stderr,
        "runtime": runtime,
        "seconds": seconds,
    }


@app.post("/run")
def run_code(
    req: RunRequest,
    authorization: str | None = Header(default=None),
) -> dict:
    _verify_sandbox_token(authorization)
    return _execute(req.code)


@app.get("/probe")
def probe(authorization: str | None = Header(default=None)) -> dict[str, str]:
    """Report the kernel and runtime that sandboxed code really sees."""
    _verify_sandbox_token(authorization)
    result = _execute("import platform; print(platform.release())")
    if result["exit_code"] != 0:
        raise HTTPException(status_code=503, detail=f"Probe failed: {result['stderr'][:300]}")
    return {"kernel": result["stdout"].strip(), "runtime": result["runtime"]}
