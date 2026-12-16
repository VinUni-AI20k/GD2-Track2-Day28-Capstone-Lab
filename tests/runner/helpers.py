"""Shared helpers for acceptance cases. Standard library only, so `make test` needs no pip install."""

import base64
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]


def _load_env() -> None:
    """Read .env without overriding variables that are already exported."""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        key, sep, value = line.strip().partition("=")
        if sep and not key.startswith("#"):
            os.environ.setdefault(key, value)


_load_env()

def _url(name: str, port_variable: str, default_port: str) -> str:
    return os.environ.get(name) or f"http://127.0.0.1:{os.environ.get(port_variable, default_port)}"


AGENT_API_URL = _url("AGENT_API_URL", "PORT_AGENT_API", "28101")
RESEARCH_URL = _url("RESEARCH_URL", "PORT_RESEARCH_AGENT", "28111")
LANGFUSE_URL = _url("LANGFUSE_URL", "PORT_LANGFUSE", "28109")

# "<user>:<thread>" of every chat made in this process, checked against Langfuse at the end.
SESSIONS: set[str] = set()


class Response:
    def __init__(self, status_code: int, text: str):
        self.status_code = status_code
        self.text = text

    def json(self) -> Any:
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}: {self.text[:500]}")


def request(
    url: str, body: Any = None, headers: dict[str, str] | None = None, timeout: float = 30.0
) -> Response:
    """POST `body` as JSON, or GET when there is no body. HTTP errors are returned, not raised."""
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json", **(headers or {})}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return Response(resp.status, resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.read().decode("utf-8", errors="replace"))


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def get(path: str, token: str) -> Response:
    return request(f"{AGENT_API_URL}{path}", headers=_bearer(token))


def post(path: str, body: dict[str, Any], token: str | None = None, timeout: float = 30.0) -> Response:
    return request(f"{AGENT_API_URL}{path}", body, _bearer(token) if token else None, timeout)


def login(username: str, password: str) -> str:
    resp = post("/auth/login", {"username": username, "password": password})
    resp.raise_for_status()
    return resp.json()["access_token"]


def login_as(role: str) -> str:
    """Log in as the built-in `analyst` or `viewer` user with the password from .env."""
    return login(role, os.environ[f"{role.upper()}_PASSWORD"])


def chat(token: str, message: str, thread_id: str) -> dict[str, Any]:
    resp = post("/chat", {"message": message, "thread_id": thread_id}, token, timeout=180.0)
    resp.raise_for_status()
    payload = token.split(".")[1]
    sub = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))["sub"]
    SESSIONS.add(f"{sub}:{thread_id}")
    return resp.json()


def resume(token: str, thread_id: str, approve: bool) -> dict[str, Any]:
    resp = post("/chat/resume", {"thread_id": thread_id, "approve": approve}, token, timeout=180.0)
    resp.raise_for_status()
    return resp.json()


def tools_call(token: str, tool: str, arguments: dict[str, Any]) -> Response:
    return post("/tools/call", {"tool": tool, "args": arguments}, token, timeout=60.0)


# Postgres is not published to the host. mcp-actions already has psycopg and the `agent_app`
# DSN (SELECT on crm/erp/serving), so the query runs there; SQL and parameters go through stdin.
_QUERY_SCRIPT = """
import json, os, sys, psycopg
q = json.load(sys.stdin)
with psycopg.connect(os.environ["PG_DSN"], options="-c default_transaction_read_only=on") as c:
    print(json.dumps(c.execute(q["sql"], q["params"] or None).fetchall(), default=str))
"""


def _container(service: str) -> str:
    project = os.environ.get("COMPOSE_PROJECT_NAME", "vin-day28")
    found = subprocess.run(
        [
            "docker", "ps", "-q",
            "--filter", f"label=com.docker.compose.project={project}",
            "--filter", f"label=com.docker.compose.service={service}",
        ],
        capture_output=True, text=True,
    )
    ids = found.stdout.split()
    if not ids:
        raise RuntimeError(f"{service} is not running in project {project}. {found.stderr.strip()}")
    return ids[0]


def restart_service(service: str, health_url: str, timeout: float = 120.0) -> None:
    """Restart a container and wait until its health endpoint answers 200."""
    subprocess.run(["docker", "restart", _container(service)], check=True, capture_output=True)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if request(health_url, timeout=3).status_code == 200:
                return
        except OSError:
            pass  # connection refused or reset while the process starts
        time.sleep(2)
    raise AssertionError(f"{service} did not answer {health_url} within {timeout:.0f}s")


def pg_query(sql: str, params: tuple = ()) -> list[tuple]:
    """Run a read-only query on `capstone`. Dates and numerics come back as strings."""
    result = subprocess.run(
        ["docker", "exec", "-i", _container("mcp-actions"), "python", "-c", _QUERY_SCRIPT],
        input=json.dumps({"sql": sql, "params": list(params)}),
        capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode != 0:
        raise RuntimeError(f"pg_query failed: {result.stderr.strip()[-500:]}")
    return [tuple(row) for row in json.loads(result.stdout)]


# ---- Reading answers -------------------------------------------------------

_UNITS = {"tỷ": 10**9, "tỉ": 10**9, "triệu": 10**6}


def numbers(text: str) -> set[int]:
    """Whole numbers in a Vietnamese or English text, ignoring thousands separators."""
    joined = re.sub(r"(?<=\d)[.,\s\u00a0\u202f](?=\d{3}(?!\d))", "", text)
    return {int(n) for n in re.findall(r"\d+", joined)}


def vnd_amounts(text: str) -> set[int]:
    """Amounts in VND: plain numbers, plus forms such as `2 tỷ`, `1,5 tỷ` and `400 triệu`."""
    found = numbers(text)
    for value, unit in re.findall(r"(\d+(?:[.,]\d+)?)\s*(tỷ|tỉ|triệu)", text.lower()):
        found.add(round(float(value.replace(",", ".")) * _UNITS[unit]))
    return found


# ---- Secrets, traces and logs ----------------------------------------------


def secret_values() -> list[str]:
    return [
        value
        for name, value in os.environ.items()
        if re.search(r"(SECRET|PASSWORD|TOKEN|_KEY|_DSN|_SALT)", name) and len(value) >= 12
    ]


def redact(text: str) -> str:
    for value in secret_values():
        text = text.replace(value, "[hidden]")
    return text


def check_traces(timeout: float = 60.0) -> None:
    """Every chat must appear in Langfuse as `agent-chat` under its session id."""
    if not SESSIONS:
        raise AssertionError("no chat was made, so there is nothing to trace")
    keys = ":".join(os.environ[f"LANGFUSE_INIT_PROJECT_{k}_KEY"] for k in ("PUBLIC", "SECRET"))
    headers = {"Authorization": "Basic " + base64.b64encode(keys.encode()).decode()}
    missing = set(SESSIONS)
    deadline = time.monotonic() + timeout
    while True:
        for session in sorted(missing):
            query = urllib.parse.urlencode({"sessionId": session, "name": "agent-chat", "limit": 1})
            resp = request(f"{LANGFUSE_URL}/api/public/traces?{query}", headers=headers)
            resp.raise_for_status()
            if resp.json()["data"]:
                missing.discard(session)
        if not missing:
            return
        if time.monotonic() > deadline:
            raise AssertionError(f"no agent-chat trace for sessions {sorted(missing)}")
        time.sleep(3)  # Langfuse ingests asynchronously


def check_agent_log() -> None:
    result = subprocess.run(
        ["docker", "logs", _container("agent-api")],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    log = result.stdout + result.stderr
    leaked = sum(value in log for value in secret_values())
    if leaked or re.search(r"eyJ[\w-]+\.[\w-]+\.[\w-]+", log):
        raise AssertionError(f"agent-api log contains {leaked} known secret(s) or a JWT")
