"""Idempotent virtual-key provisioning for LiteLLM (agent-api & research-agent)."""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE_URL = os.environ.get("LITELLM_URL", "http://127.0.0.1:28108").rstrip("/")
MASTER_KEY = os.environ.get("LITELLM_MASTER_KEY", "")

BUDGETS = [
    {"key_alias": "agent-api", "max_budget": 1.0, "models": ["llm", "embed"]},
    {"key_alias": "research-agent", "max_budget": 0.5, "models": ["llm", "embed"]},
]


def _req(method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(
        f"{BASE_URL}{path}",
        data=data,
        method=method,
        headers={
            "Authorization": f"Bearer {MASTER_KEY}",
            "Content-Type": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw else {})
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"detail": raw}


def wait_ready(timeout_s: int = 90) -> None:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        code, _ = _req("GET", "/health/liveliness")
        if code == 200:
            return
        time.sleep(2)
    raise RuntimeError(f"LiteLLM not ready at {BASE_URL} after {timeout_s}s")


def ensure_virtual_keys() -> dict[str, str]:
    if not MASTER_KEY:
        raise ValueError("LITELLM_MASTER_KEY is required")
    wait_ready()

    code, existing = _req("GET", "/key/list?return_full_object=true")
    by_alias: dict[str, dict] = {}
    if code == 200:
        for item in existing.get("keys", []):
            if isinstance(item, dict) and item.get("key_alias"):
                by_alias[item["key_alias"]] = item

    issued: dict[str, str] = {}
    for spec in BUDGETS:
        alias = spec["key_alias"]
        if alias in by_alias:
            info = by_alias[alias]
            token = info.get("token") or info.get("key") or ""
            _req(
                "POST",
                "/key/update",
                {"key": token, "max_budget": spec["max_budget"], "models": spec["models"]},
            )
            issued[alias] = token
        else:
            st, res = _req(
                "POST",
                "/key/generate",
                {
                    "key_alias": alias,
                    "max_budget": spec["max_budget"],
                    "models": spec["models"],
                    "metadata": {"service": alias, "project": "vin-day28"},
                },
            )
            if st not in (200, 201) or "key" not in res:
                raise RuntimeError(f"Failed to generate key for {alias}: HTTP {st} {res}")
            issued[alias] = res["key"]
    return issued


if __name__ == "__main__":
    keys = ensure_virtual_keys()
    for alias, val in keys.items():
        masked = f"{val[:6]}...{val[-4:]}" if len(val) > 10 else "***"
        print(f"[OK] virtual key '{alias}': {masked}")
    sys.exit(0)
