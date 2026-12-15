"""Streamable HTTP MCP client via LiteLLM /mcp with JWT forwarding and role-scoped tool cache."""

from __future__ import annotations

import json
import logging
import os
import time
import uuid
from typing import Any

import httpx

from shared.auth import normalize_tool_name, redact_secrets

logger = logging.getLogger("agent-api.mcp")

LITELLM_MCP_URL = os.environ.get("LITELLM_MCP_URL", "http://litellm:4000/mcp")
MCP_TIMEOUT = float(os.environ.get("MCP_TIMEOUT_SECONDS", "30"))
MCP_CACHE_TTL = int(os.environ.get("MCP_TOOL_CACHE_TTL", "300"))

# Optional direct MCP server URLs if LiteLLM /mcp is bypassed in local dev/testing
DIRECT_MCP_URLS: dict[str, str] = {
    "describe_dataset": os.environ.get("MCP_DATA_URL", ""),
    "read_crm": os.environ.get("MCP_DATA_URL", ""),
    "read_erp": os.environ.get("MCP_DATA_URL", ""),
    "query_gold": os.environ.get("MCP_DATA_URL", ""),
    "get_lineage": os.environ.get("MCP_DATA_URL", ""),
    "search_documents": os.environ.get("MCP_KNOWLEDGE_URL", ""),
    "get_document": os.environ.get("MCP_KNOWLEDGE_URL", ""),
    "create_credit_request": os.environ.get("MCP_ACTIONS_URL", ""),
}


def _build_mcp_headers(user_jwt: str, traceparent: str | None = None) -> dict[str, str]:
    bearer = f"Bearer {user_jwt}"
    headers: dict[str, str] = {
        "Authorization": bearer,
        "x-mcp-data-authorization": bearer,
        "x-mcp-knowledge-authorization": bearer,
        "x-mcp-actions-authorization": bearer,
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    litellm_key = os.environ.get("AGENT_LITELLM_API_KEY") or os.environ.get("LITELLM_API_KEY", "")
    if litellm_key:
        headers["x-litellm-api-key"] = litellm_key
    if traceparent:
        headers["traceparent"] = traceparent
    return headers


def _parse_mcp_response(resp: httpx.Response) -> Any:
    content_type = resp.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        data_lines: list[str] = []
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload and payload != "[DONE]":
                    data_lines.append(payload)
        if not data_lines:
            raise RuntimeError("Empty SSE response from MCP endpoint")
        body = json.loads(data_lines[-1])
    else:
        body = resp.json()

    if "error" in body and body["error"]:
        err = body["error"]
        msg = err.get("message", str(err)) if isinstance(err, dict) else str(err)
        raise RuntimeError(f"MCP error: {msg}")

    result = body.get("result", body)
    if isinstance(result, dict) and result.get("isError"):
        content = result.get("content") or []
        msg = "\n".join(
            item.get("text", "") for item in content if isinstance(item, dict)
        ).strip() or "MCP tool returned error"
        raise RuntimeError(msg)

    if isinstance(result, dict) and "content" in result and isinstance(result["content"], list):
        texts = [
            item.get("text", "")
            for item in result["content"]
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        joined = "\n".join(t for t in texts if t).strip()
        if joined:
            try:
                return json.loads(joined)
            except json.JSONDecodeError:
                return joined
    return result


class MCPGatewayClient:
    """Manages Streamable HTTP MCP calls and per-role tool metadata caching."""

    def __init__(self, mcp_url: str | None = None, cache_ttl: int = MCP_CACHE_TTL) -> None:
        self.mcp_url = mcp_url or LITELLM_MCP_URL
        self.cache_ttl = cache_ttl
        # role -> (expires_at, {short_name: full_mcp_name})
        self._name_cache: dict[str, tuple[float, dict[str, str]]] = {}

    def _resolve_endpoint(self, short_name: str) -> str:
        direct = DIRECT_MCP_URLS.get(short_name)
        if direct and os.environ.get("USE_DIRECT_MCP", "").lower() == "true":
            return direct
        return self.mcp_url

    def _init_session_sync(self, client: httpx.Client, url: str, headers: dict[str, str]) -> dict[str, str]:
        req_headers = dict(headers)
        try:
            resp = client.post(
                url,
                headers=req_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": f"init-{uuid.uuid4().hex[:8]}",
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {"name": "agent-api", "version": "1.0.0"},
                    },
                },
            )
            session_id = resp.headers.get("mcp-session-id")
            if session_id:
                req_headers["mcp-session-id"] = session_id
        except Exception:
            pass
        return req_headers

    def get_tool_name_map(self, role: str, user_jwt: str, traceparent: str | None = None) -> dict[str, str]:
        """Cache MCP tools/list per role (TTL ~5 minutes) to map short names to LiteLLM prefixed names."""
        now = time.monotonic()
        cached = self._name_cache.get(role)
        if cached and cached[0] > now:
            return cached[1]

        mapping: dict[str, str] = {}
        try:
            headers = _build_mcp_headers(user_jwt, traceparent=traceparent)
            with httpx.Client(timeout=MCP_TIMEOUT) as client:
                req_headers = self._init_session_sync(client, self.mcp_url, headers)
                resp = client.post(
                    self.mcp_url,
                    headers=req_headers,
                    json={
                        "jsonrpc": "2.0",
                        "id": f"list-{uuid.uuid4().hex[:8]}",
                        "method": "tools/list",
                        "params": {},
                    },
                )
                resp.raise_for_status()
                parsed = _parse_mcp_response(resp)
                tools = parsed.get("tools", []) if isinstance(parsed, dict) else []
                for item in tools:
                    raw_name = item.get("name")
                    if isinstance(raw_name, str):
                        short = normalize_tool_name(raw_name)
                        mapping[short] = raw_name
        except Exception as exc:
            logger.warning("Could not refresh MCP tools/list (%s); using short names", redact_secrets(str(exc)))

        self._name_cache[role] = (now + self.cache_ttl, mapping)
        return mapping

    def call_tool(
        self,
        short_name: str,
        arguments: dict[str, Any],
        role: str,
        user_jwt: str,
        traceparent: str | None = None,
    ) -> Any:
        """Invoke an MCP tool synchronously (compatible with LangGraph tool execution)."""
        url = self._resolve_endpoint(short_name)
        wire_name = short_name
        if url == self.mcp_url:
            name_map = self.get_tool_name_map(role, user_jwt, traceparent=traceparent)
            wire_name = name_map.get(short_name, short_name)

        headers = _build_mcp_headers(user_jwt, traceparent=traceparent)
        clean_args = {k: v for k, v in arguments.items() if v is not None}

        with httpx.Client(timeout=MCP_TIMEOUT) as client:
            req_headers = self._init_session_sync(client, url, headers)
            resp = client.post(
                url,
                headers=req_headers,
                json={
                    "jsonrpc": "2.0",
                    "id": f"call-{uuid.uuid4().hex[:8]}",
                    "method": "tools/call",
                    "params": {"name": wire_name, "arguments": clean_args},
                },
            )
            if resp.status_code in (401, 403):
                raise PermissionError(f"MCP server denied access ({resp.status_code}) for tool '{short_name}'")
            resp.raise_for_status()
            return _parse_mcp_response(resp)
