"""Shared helpers for acceptance cases. Standard library only, so `make test` needs no pip install."""

import json
import os
import subprocess
import urllib.error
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

AGENT_API_URL = os.environ.get(
    "AGENT_API_URL", f"http://127.0.0.1:{os.environ.get('PORT_AGENT_API', '28101')}"
)


class Response:
    def __init__(self, status_code: int, text: str):
        self.status_code = status_code
        self.text = text

    def json(self) -> Any:
        return json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}: {self.text[:500]}")


def post(path: str, body: dict[str, Any], token: str | None = None, timeout: float = 30.0) -> Response:
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        f"{AGENT_API_URL}{path}", data=json.dumps(body).encode("utf-8"), headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            return Response(resp.status, resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.read().decode("utf-8", errors="replace"))


def login(username: str, password: str) -> str:
    resp = post("/auth/login", {"username": username, "password": password})
    resp.raise_for_status()
    return resp.json()["access_token"]


def chat(token: str, message: str, thread_id: str) -> dict[str, Any]:
    resp = post("/chat", {"message": message, "thread_id": thread_id}, token, timeout=180.0)
    resp.raise_for_status()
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


def pg_query(sql: str, params: tuple = ()) -> list[tuple]:
    """Run a read-only query on `capstone`. Dates and numerics come back as strings."""
    project = os.environ.get("COMPOSE_PROJECT_NAME", "vin-day28")
    found = subprocess.run(
        [
            "docker", "ps", "-q",
            "--filter", f"label=com.docker.compose.project={project}",
            "--filter", "label=com.docker.compose.service=mcp-actions",
        ],
        capture_output=True, text=True,
    )
    containers = found.stdout.split()
    if not containers:
        raise RuntimeError(f"mcp-actions is not running in project {project}. {found.stderr.strip()}")
    result = subprocess.run(
        ["docker", "exec", "-i", containers[0], "python", "-c", _QUERY_SCRIPT],
        input=json.dumps({"sql": sql, "params": list(params)}),
        capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode != 0:
        raise RuntimeError(f"pg_query failed: {result.stderr.strip()[-500:]}")
    return [tuple(row) for row in json.loads(result.stdout)]
