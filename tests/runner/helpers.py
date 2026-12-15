import os
from typing import Any

import httpx

AGENT_API_URL = os.environ.get("AGENT_API_URL", "http://127.0.0.1:28101")


def login(username: str, password: str) -> str:
    resp = httpx.post(
        f"{AGENT_API_URL}/auth/login",
        json={"username": username, "password": password},
        timeout=15.0,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def chat(token: str, message: str, thread_id: str) -> dict[str, Any]:
    resp = httpx.post(
        f"{AGENT_API_URL}/chat",
        headers={"Authorization": f"Bearer {token}"},
        json={"message": message, "thread_id": thread_id},
        timeout=60.0,
    )
    resp.raise_for_status()
    return resp.json()


def resume(token: str, thread_id: str, approve: bool) -> dict[str, Any]:
    resp = httpx.post(
        f"{AGENT_API_URL}/chat/resume",
        headers={"Authorization": f"Bearer {token}"},
        json={"thread_id": thread_id, "approve": approve},
        timeout=60.0,
    )
    resp.raise_for_status()
    return resp.json()


def tools_call(token: str, tool: str, arguments: dict[str, Any]) -> httpx.Response:
    return httpx.post(
        f"{AGENT_API_URL}/tools/call",
        headers={"Authorization": f"Bearer {token}"},
        json={"tool": tool, "arguments": arguments},
        timeout=30.0,
    )


def pg_query(sql: str, params: tuple = ()) -> list[tuple]:
    import psycopg

    dsn = os.environ["PG_DSN"]
    with psycopg.connect(dsn) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            return cur.fetchall()
