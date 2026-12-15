import json

import httpx
import pytest

from mcpgw import McpGatewayError, McpToolError, _parse_response, _unwrap


def sse(*messages):
    body = "".join(f"event: message\r\ndata: {json.dumps(m)}\r\n\r\n" for m in messages)
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def test_sse_skips_notifications():
    reply = {"jsonrpc": "2.0", "id": 1, "result": {"content": []}}
    assert _parse_response(sse({"method": "notifications/progress"}, reply)) == reply


def test_sse_without_reply_is_an_error():
    with pytest.raises(McpGatewayError):
        _parse_response(sse({"method": "notifications/progress"}))


def test_is_error_raises_and_detects_403():
    with pytest.raises(McpToolError) as denied:
        _unwrap({"isError": True, "content": [{"type": "text", "text": "HTTP 403: no"}]})
    assert denied.value.forbidden
    with pytest.raises(McpToolError) as failed:
        _unwrap({"isError": True, "content": [{"type": "text", "text": "bad amount"}]})
    assert not failed.value.forbidden


def test_unwrap_values():
    assert _unwrap({"structuredContent": {"result": [1, 2]}}) == [1, 2]
    assert _unwrap({"structuredContent": {"id": "R-1"}}) == {"id": "R-1"}
    assert _unwrap({"content": [{"type": "text", "text": '{"id": "R-1"}'}]}) == {"id": "R-1"}
    assert _unwrap({"content": [{"type": "text", "text": "plain"}]}) == "plain"
