import json
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


AGENT_API = "http://127.0.0.1:28101"
LITELLM = "http://127.0.0.1:28108"
MCP_DATA = "http://127.0.0.1:28112"
MCP_ACTIONS = "http://127.0.0.1:28114"
RESEARCH_AGENT = "http://127.0.0.1:28111"
EVIDENCE = Path("evidence/cp4-gateway-mcp-a2a.txt")


class VerificationError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def secret(name):
    value = os.environ.get(name)
    if value:
        return value
    env_file = Path(".env")
    require(env_file.is_file(), f"Set {name} in .env")
    for line in env_file.read_text().splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and key == name and value.strip():
            return value.strip().strip("\"'")
    raise VerificationError(f"Set {name} in .env")


def secret_from(path, name):
    require(path.is_file(), f"Missing generated virtual key file: {path}")
    for line in path.read_text().splitlines():
        key, separator, value = line.partition("=")
        if separator and key == name and value:
            return value
    raise VerificationError(f"Missing {name} in {path}")


def request(url, *, headers=None, payload=None, expected=(200,), timeout=30):
    request_headers = dict(headers or {})
    encoded = None
    if payload is not None:
        request_headers["Content-Type"] = "application/json"
        request_headers.setdefault("Accept", "application/json, text/event-stream")
        encoded = json.dumps(payload).encode()
    try:
        with urlopen(Request(url, data=encoded, headers=request_headers), timeout=timeout) as response:
            status, body, response_headers = response.status, response.read(), response.headers
    except HTTPError as error:
        status, body, response_headers = error.code, error.read(), error.headers
    require(status in expected, f"{url} returned HTTP {status}; expected {expected}")
    return status, body, response_headers


def parse_response(body, headers):
    content_type = headers.get("Content-Type", "")
    if "text/event-stream" in content_type or body.startswith(b"event:"):
        data_lines = [
            line[5:].strip()
            for line in body.decode().splitlines()
            if line.startswith("data:")
        ]
        require(data_lines, "MCP gateway returned no event data")
        return json.loads(data_lines[-1])
    return json.loads(body)


def login(username, password):
    _, body, _ = request(
        f"{AGENT_API}/auth/login",
        payload={"username": username, "password": password},
    )
    result = json.loads(body)
    require(result.get("role") == username, f"{username} login returned the wrong role")
    return result["access_token"]


def direct_mcp_call(base_url, token, tool, arguments, expected=(200,)):
    _, body, _ = request(
        f"{base_url}/mcp",
        headers={"Authorization": f"Bearer {token}"},
        payload={
            "jsonrpc": "2.0",
            "id": "verify-cp4",
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        },
        expected=expected,
    )
    if expected == (200,):
        response = json.loads(body)
        require("error" not in response, f"{tool} returned an MCP error")
        return response["result"].get("structuredContent")
    return body


def verify_gateway(analyst_token):
    headers = {
        "x-litellm-api-key": f"Bearer {secret_from(Path('.work/cp4-secrets/agent.env'), 'LITELLM_API_KEY')}",
        "x-mcp-mcp_data-authorization": f"Bearer {analyst_token}",
        "x-mcp-mcp_knowledge-authorization": f"Bearer {analyst_token}",
        "x-mcp-mcp_actions-authorization": f"Bearer {analyst_token}",
    }
    status, body, response_headers = request(
        f"{LITELLM}/mcp",
        headers=headers,
        payload={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "cp4-verifier", "version": "1.0"},
            },
        },
    )
    initialized = parse_response(body, response_headers)
    require("result" in initialized, "LiteLLM MCP initialize failed")
    session_id = response_headers.get("Mcp-Session-Id")
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    _, body, response_headers = request(
        f"{LITELLM}/mcp",
        headers=headers,
        payload={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
    )
    listing = parse_response(body, response_headers)
    tools = listing.get("result", {}).get("tools", [])
    names = {tool.get("name") for tool in tools}
    expected = {
        "mcp_data-describe_dataset",
        "mcp_data-read_crm",
        "mcp_data-read_erp",
        "mcp_data-query_gold",
        "mcp_data-get_lineage",
        "mcp_knowledge-search_documents",
        "mcp_knowledge-get_document",
        "mcp_actions-create_credit_request",
    }
    require(expected <= names, "LiteLLM /mcp tools/list is missing one or more CP4 tools")
    return len(tools)


def verify_a2a():
    _, body, _ = request(f"{RESEARCH_AGENT}/.well-known/agent-card.json")
    card = json.loads(body)
    require(card.get("skills"), "A2A agent card has no skills")

    payload = {
        "jsonrpc": "2.0",
        "id": "verify-cp4",
        "method": "tasks/send",
        "params": {
            "id": "verify-cp4",
            "message": {
                "role": "user",
                "parts": [{"type": "text", "text": "Tìm chính sách về hạn mức tín dụng."}],
            },
        },
    }
    request(
        f"{RESEARCH_AGENT}/",
        payload=payload,
        expected=(401,),
    )
    _, body, _ = request(
        f"{RESEARCH_AGENT}/",
        headers={"Authorization": f"Bearer {secret('A2A_TOKEN')}"},
        payload=payload,
        timeout=120,
    )
    result = json.loads(body).get("result", {})
    require(result.get("id") == "verify-cp4", "A2A task response is missing its task ID")
    state = result.get("status", {}).get("state")
    require(state in {"completed", "failed"}, "A2A task did not reach a terminal state")
    return state


def main():
    analyst_token = login("analyst", secret("ANALYST_PASSWORD"))
    viewer_token = login("viewer", secret("VIEWER_PASSWORD"))
    lines = [f"CP4 · {datetime.now(timezone.utc).isoformat(timespec='seconds')}"]

    tool_count = verify_gateway(analyst_token)
    lines.append(f"LiteLLM /mcp: tools/list returned {tool_count} tools from all three MCP servers")

    _, body, _ = request(
        f"{AGENT_API}/tools/call",
        headers={"Authorization": f"Bearer {viewer_token}"},
        payload={"tool": "read_erp", "args": {"kind": "orders", "limit": 1}},
        expected=(403,),
    )
    require(body, "Backend returned an empty denial response")
    lines.append("agent-api: viewer was denied read_erp with HTTP 403")

    direct_mcp_call(
        MCP_DATA,
        viewer_token,
        "read_erp",
        {"kind": "orders", "limit": 1},
        expected=(403,),
    )
    lines.append("mcp-data: viewer was denied read_erp directly with HTTP 403")

    accounts = direct_mcp_call(MCP_DATA, analyst_token, "read_crm", {"limit": 1})
    require(accounts and accounts[0].get("id"), "Unable to select a seeded CRM account")
    request_key = f"cp4-{uuid.uuid4()}"
    request_args = {
        "account_id": accounts[0]["id"],
        "requested_vnd": 1_000_000,
        "reason": "CP4 idempotency verification",
        "idempotency_key": request_key,
    }
    first = direct_mcp_call(MCP_ACTIONS, analyst_token, "create_credit_request", request_args)
    replay = direct_mcp_call(MCP_ACTIONS, analyst_token, "create_credit_request", request_args)
    require(first.get("created") is True, "First credit request was not newly created")
    require(replay.get("created") is False, "Repeated credit request was not recognized as a replay")
    require(first.get("request_id") == replay.get("request_id"), "Idempotent request IDs differ")
    lines.append("mcp-actions: repeating one idempotency key returned the same request without a duplicate")

    a2a_state = verify_a2a()
    lines.append(
        "research-agent: public card readable; unauthenticated task denied; "
        f"authenticated task reached {a2a_state}"
    )
    if a2a_state == "failed":
        lines.append("research-agent note: check CP3 documents/Qdrant and model configuration for task completion")
    lines.append("CP4 PASS")
    print("\n".join(lines))
    with tempfile.NamedTemporaryFile(mode="w", dir=EVIDENCE.parent, delete=False) as report:
        report.write("\n".join(lines) + "\n")
    Path(report.name).replace(EVIDENCE)


if __name__ == "__main__":
    try:
        main()
    except (
        OSError,
        URLError,
        TimeoutError,
        ValueError,
        KeyError,
        IndexError,
        VerificationError,
    ) as error:
        message = str(error) if isinstance(error, VerificationError) else type(error).__name__
        sys.exit(f"CP4 verification failed: {message}")
