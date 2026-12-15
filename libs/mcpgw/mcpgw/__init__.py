"""Call MCP tools through LiteLLM's single /mcp endpoint, forwarding the user's JWT."""

import json
from typing import Any

import httpx

# Names registered under `mcp_servers` in infra/litellm/config.yaml.
MCP_SERVER_BY_TOOL = {
    "describe_dataset": "mcp_data",
    "read_crm": "mcp_data",
    "read_erp": "mcp_data",
    "query_gold": "mcp_data",
    "get_lineage": "mcp_data",
    "search_documents": "mcp_knowledge",
    "get_document": "mcp_knowledge",
    "create_credit_request": "mcp_actions",
}


class McpToolError(RuntimeError):
    """The MCP server ran the call and reported a failure (isError)."""

    @property
    def forbidden(self) -> bool:
        # MCP has no status code for tool errors; our servers put "HTTP 403" in the text.
        return "HTTP 403" in str(self)


class McpGatewayError(RuntimeError):
    """The gateway or the MCP protocol failed before the tool produced a result."""


def _parse_response(resp: httpx.Response) -> dict[str, Any]:
    """Return the JSON-RPC response from a plain JSON or an SSE body."""
    if not resp.headers.get("content-type", "").startswith("text/event-stream"):
        return resp.json()
    for event in resp.text.replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(
            line[5:].removeprefix(" ") for line in event.split("\n") if line.startswith("data:")
        )
        if not data:
            continue
        message = json.loads(data)
        # Skip notifications (progress, logging) that may precede the response.
        if "result" in message or "error" in message:
            return message
    raise McpGatewayError("MCP stream ended without a response")


def _unwrap(result: dict[str, Any]) -> Any:
    """Turn a CallToolResult envelope into the value the tool returned."""
    texts = [c.get("text", "") for c in result.get("content") or [] if c.get("type") == "text"]
    if result.get("isError"):
        raise McpToolError("\n".join(texts) or "MCP tool failed")

    structured = result.get("structuredContent")
    if structured is not None:
        # FastMCP wraps non-object return values as {"result": ...}.
        return structured["result"] if set(structured) == {"result"} else structured

    values = []
    for text in texts:
        try:
            values.append(json.loads(text))
        except ValueError:
            values.append(text)
    return values[0] if len(values) == 1 else values


async def call_tool(
    base_url: str,
    api_key: str,
    user_jwt: str,
    tool: str,
    arguments: dict[str, Any],
    timeout: float = 30.0,
) -> Any:
    """Call `tool` (short name) and return its value; raise McpToolError or McpGatewayError."""
    server = MCP_SERVER_BY_TOOL[tool]
    headers = {
        "Authorization": f"Bearer {api_key}",
        f"x-mcp-{server}-authorization": f"Bearer {user_jwt}",
        "Accept": "application/json, text/event-stream",
    }
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": f"{server}-{tool}", "arguments": arguments},
    }
    try:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            resp = await client.post(f"{base_url}/mcp", json=payload, headers=headers)
            resp.raise_for_status()
        message = _parse_response(resp)
    except (httpx.HTTPError, ValueError) as exc:
        raise McpGatewayError(f"MCP gateway call failed: {exc}") from exc
    if "error" in message:
        raise McpGatewayError(str(message["error"].get("message", message["error"])))
    return _unwrap(message["result"])
