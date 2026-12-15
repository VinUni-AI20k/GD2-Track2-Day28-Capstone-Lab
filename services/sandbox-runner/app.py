"""Hardened Python sandbox-runner service (FastAPI + Docker SDK).

Contract (docs/API-SPEC.md, pseudocode/05-sandbox-a2a.md):
- Internal service authenticated via constant-time bearer SANDBOX_TOKEN
- POST /run {code} (1..8000 chars) -> {exit_code, timed_out, stdout, stderr, oom_killed, runtime, seconds}
- GET /probe -> {kernel, runtime}
- GET /health -> {"status": "ok"}
- GET /metrics -> Prometheus metrics (day28_sandbox_runs_total{outcome})
- Ephemeral container per run: fixed image, no network, read-only rootfs, cap_drop=ALL,
  no-new-privileges, user 65534, pids/RAM/CPU limits, noexec /tmp tmpfs, timeout ~10s, always removed.
"""

from __future__ import annotations

import logging
import os
import time
from typing import Any

import docker
from docker.errors import APIError, DockerException
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, Field

from shared.auth import AuthError, redact_secrets, verify_static_bearer

logging.basicConfig(
    level=os.environ.get("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [sandbox-runner] %(message)s",
)
logger = logging.getLogger("sandbox-runner")

SANDBOX_IMAGE = os.environ.get("SANDBOX_IMAGE", "python:3.12-slim")
SANDBOX_TIMEOUT_SECONDS = int(os.environ.get("SANDBOX_TIMEOUT_SECONDS", "10"))
SANDBOX_MEM_LIMIT = os.environ.get("SANDBOX_MEM_LIMIT", "128m")
SANDBOX_PIDS_LIMIT = int(os.environ.get("SANDBOX_PIDS_LIMIT", "64"))
SANDBOX_NANO_CPUS = int(os.environ.get("SANDBOX_NANO_CPUS", "500000000"))
SANDBOX_RUNTIME_PREF = os.environ.get("SANDBOX_RUNTIME", "auto")
STDOUT_MAX_CHARS = 4000
STDERR_MAX_CHARS = 2000

SANDBOX_RUNS_TOTAL = Counter(
    "day28_sandbox_runs_total",
    "Total sandbox Python executions by outcome",
    ["outcome"],
)

app = FastAPI(title="day28-sandbox-runner", version="1.0.0")

_docker_client: Any | None = None
_resolved_runtime: str | None = None


def get_docker_client() -> Any:
    """Lazy-init Docker client (overridable in tests)."""
    global _docker_client
    if _docker_client is None:
        _docker_client = docker.from_env()
    return _docker_client


def detect_runtime(client: Any) -> str:
    """Use gVisor 'runsc' when available on Linux; otherwise fall back to hardened 'runc'."""
    global _resolved_runtime
    if _resolved_runtime is not None:
        return _resolved_runtime

    if SANDBOX_RUNTIME_PREF and SANDBOX_RUNTIME_PREF != "auto":
        _resolved_runtime = SANDBOX_RUNTIME_PREF
        return _resolved_runtime

    try:
        info = client.info()
        runtimes = info.get("Runtimes") or {}
        if "runsc" in runtimes:
            _resolved_runtime = "runsc"
            logger.info("Detected gVisor runtime 'runsc'")
            return _resolved_runtime
        default_rt = info.get("DefaultRuntime") or "runc"
        _resolved_runtime = str(default_rt)
        logger.info("gVisor not available; using hardened runtime '%s'", _resolved_runtime)
        return _resolved_runtime
    except Exception as exc:
        logger.warning("Could not inspect Docker runtimes (%s); defaulting to runc", redact_secrets(str(exc)))
        _resolved_runtime = "runc"
        return _resolved_runtime


def require_sandbox_token(authorization: str | None = Header(default=None)) -> None:
    expected = os.environ.get("SANDBOX_TOKEN", "")
    try:
        verify_static_bearer(authorization, expected)
    except AuthError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


class RunRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=8000, description="Python source code to execute")


class RunResponse(BaseModel):
    exit_code: int
    timed_out: bool
    stdout: str
    stderr: str
    oom_killed: bool
    runtime: str
    seconds: float


class ProbeResponse(BaseModel):
    kernel: str
    runtime: str


def _decode_and_truncate(raw: bytes | str | None, limit: int) -> str:
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="replace")
    else:
        text = str(raw)
    if len(text) > limit:
        return text[:limit] + "\n...[truncated]"
    return text


def execute_python_in_container(
    code: str,
    timeout: int = SANDBOX_TIMEOUT_SECONDS,
    client: Any | None = None,
) -> RunResponse:
    """Create, start, wait, collect logs, and always remove an isolated container."""
    docker_client = client or get_docker_client()
    runtime = detect_runtime(docker_client)
    started = time.monotonic()
    container = None
    timed_out = False
    exit_code = -1
    oom_killed = False
    actual_runtime = runtime
    stdout_text = ""
    stderr_text = ""

    create_kwargs: dict[str, Any] = {
        "image": SANDBOX_IMAGE,
        "command": ["python", "-I", "-c", code],
        "network_mode": "none",
        "read_only": True,
        "cap_drop": ["ALL"],
        "security_opt": ["no-new-privileges:true"],
        "pids_limit": SANDBOX_PIDS_LIMIT,
        "mem_limit": SANDBOX_MEM_LIMIT,
        "memswap_limit": SANDBOX_MEM_LIMIT,
        "nano_cpus": SANDBOX_NANO_CPUS,
        "user": "65534:65534",
        "tmpfs": {"/tmp": "rw,noexec,nosuid,size=32m"},
        "environment": {
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUNBUFFERED": "1",
            "HOME": "/tmp",
        },
        "detach": True,
        "stdin_open": False,
        "tty": False,
        "labels": {"day28.managed": "sandbox-runner"},
    }
    if runtime:
        create_kwargs["runtime"] = runtime

    try:
        container = docker_client.containers.create(**create_kwargs)
        container.start()
        try:
            wait_result = container.wait(timeout=timeout)
            exit_code = int(wait_result.get("StatusCode", -1))
        except Exception as wait_exc:
            # requests.exceptions.ReadTimeout / ConnectionError / TimeoutError on wait timeout
            if "timed out" in str(wait_exc).lower() or isinstance(wait_exc, TimeoutError):
                timed_out = True
                exit_code = 137
                try:
                    container.kill()
                except Exception:
                    pass
            else:
                raise

        try:
            container.reload()
            attrs = container.attrs or {}
            state = attrs.get("State") or {}
            host_cfg = attrs.get("HostConfig") or {}
            oom_killed = bool(state.get("OOMKilled", False))
            actual_runtime = str(host_cfg.get("Runtime") or runtime)
        except Exception:
            pass

        try:
            raw_stdout = container.logs(stdout=True, stderr=False)
            raw_stderr = container.logs(stdout=False, stderr=True)
            stdout_text = _decode_and_truncate(raw_stdout, STDOUT_MAX_CHARS)
            stderr_text = _decode_and_truncate(raw_stderr, STDERR_MAX_CHARS)
        except Exception as log_exc:
            stderr_text = f"Failed to collect sandbox logs: {log_exc}"
    except (APIError, DockerException) as exc:
        logger.error("Docker execution error: %s", redact_secrets(str(exc)))
        SANDBOX_RUNS_TOTAL.labels(outcome="error").inc()
        raise HTTPException(status_code=502, detail=f"Sandbox execution error: {exc}") from exc
    finally:
        if container is not None:
            try:
                container.remove(force=True)
            except Exception as rm_exc:
                logger.warning("Failed to remove sandbox container: %s", rm_exc)

    elapsed = round(time.monotonic() - started, 3)
    if timed_out:
        outcome = "timeout"
    elif exit_code == 0 and not oom_killed:
        outcome = "ok"
    else:
        outcome = "error"
    SANDBOX_RUNS_TOTAL.labels(outcome=outcome).inc()

    return RunResponse(
        exit_code=exit_code,
        timed_out=timed_out,
        stdout=stdout_text,
        stderr=stderr_text,
        oom_killed=oom_killed,
        runtime=actual_runtime,
        seconds=elapsed,
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.post("/run", response_model=RunResponse, dependencies=[Depends(require_sandbox_token)])
def run_code(req: RunRequest) -> RunResponse:
    return execute_python_in_container(req.code)


@app.get("/probe", response_model=ProbeResponse, dependencies=[Depends(require_sandbox_token)])
def probe() -> ProbeResponse:
    result = execute_python_in_container(
        "import platform; print(platform.release())",
        timeout=min(SANDBOX_TIMEOUT_SECONDS, 10),
    )
    kernel = result.stdout.strip().splitlines()[0] if result.stdout.strip() else "unknown"
    return ProbeResponse(kernel=kernel, runtime=result.runtime)
