"""LiteLLM MCP client. Cache tool descriptions only, never user sessions."""
import json
import secrets
import time
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from shared.auth import verify_token
from shared.permissions import TOOL_ROLES, require_tool

SERVERS = {
    "mcp_data": ("describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"),
    "mcp_knowledge": ("search_documents", "get_document"),
    "mcp_actions": ("create_credit_request",),
}


def unpack_result(result):
    if result.isError:
        raise ValueError("MCP tool failed")
    if result.structuredContent is not None:
        return result.structuredContent
    # Some gateway versions send only the text representation of structured output.
    return json.loads(result.content[0].text)


class Gateway:
    def __init__(self, url, virtual_key, jwt_secret, *, servers=tuple(SERVERS)):
        self.url = url.rstrip("/") + "/mcp"
        self.virtual_key = virtual_key
        self.jwt_secret = jwt_secret
        self.servers = servers
        self.cache = {}

    @asynccontextmanager
    async def session(self, token, traceparent=None):
        verify_token(token, self.jwt_secret)
        headers = {
            "Authorization": "Bearer " + self.virtual_key,
            "traceparent": traceparent or f"00-{secrets.token_hex(16)}-{secrets.token_hex(8)}-01",
        }
        for server in self.servers:
            headers[f"x-mcp-{server}-authorization"] = "Bearer " + token
        async with httpx.AsyncClient(headers=headers, timeout=90, trust_env=False) as client:
            async with streamable_http_client(self.url, http_client=client) as (rx, tx, _):
                async with ClientSession(rx, tx) as session:
                    await session.initialize()
                    yield session

    async def tools(self, token, traceparent=None):
        role = verify_token(token, self.jwt_secret)["role"]
        expires, tools = self.cache.get(role, (0, {}))
        if expires <= time.monotonic():
            async with self.session(token, traceparent) as session:
                discovered = {t.name: t for t in (await session.list_tools()).tools}
            tools = {}
            for server in self.servers:
                for name in SERVERS[server]:
                    if role in TOOL_ROLES[name]:
                        full = f"{server}-{name}"
                        if full not in discovered:
                            raise RuntimeError(f"Missing MCP tool: {full}")
                        tools[name] = discovered[full]
            self.cache[role] = (time.monotonic() + 300, tools)
        return dict(tools)

    async def call(self, token, name, arguments, traceparent=None):
        role = verify_token(token, self.jwt_secret)["role"]
        require_tool(role, name)
        tool = (await self.tools(token, traceparent)).get(name)
        if tool is None:
            raise ValueError("Not an MCP tool")
        async with self.session(token, traceparent) as session:
            result = await session.call_tool(tool.name, arguments)
        return unpack_result(result)
