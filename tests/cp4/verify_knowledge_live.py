"""Read-only MCP Knowledge checks. Pipe to python inside mcp-knowledge."""
import os
from datetime import datetime, timezone

import httpx

from shared.auth import issue_token

env = os.environ
url = "http://127.0.0.1:8000/mcp"
access = {
    "viewer": {"viewer"},
    "research": {"viewer"},
    "analyst": {"viewer", "analyst"},
    "admin": {"viewer", "analyst", "admin"},
}


def rpc(role, method, **params):
    token = issue_token(role, role, env["JWT_SECRET"], ttl=120)
    response = httpx.post(url, timeout=80, headers={
        "Authorization": "Bearer " + token,
        "Accept": "application/json, text/event-stream",
    }, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
    response.raise_for_status()
    return response.json()["result"]


def call(role, name, **args):
    return rpc(role, "tools/call", name=name, arguments=args)


def data(result):
    assert not result["isError"], result["content"][0]["text"][:150]
    return result["structuredContent"]


def sample(level):
    response = httpx.post(env["QDRANT_URL"] + "/collections/docs/points/scroll",
                          headers={"api-key": env["QDRANT_API_KEY"]}, json={
        "filter": {"must": [{"key": "min_role", "match": {"value": level}}]},
        "limit": 1, "with_payload": True, "with_vector": False,
    })
    response.raise_for_status()
    points = response.json()["result"]["points"]
    assert points, f"Missing {level} document in live collection"
    return points[0]["payload"]


print(datetime.now(timezone.utc).isoformat(), "CP4 MCP Knowledge / live")
assert httpx.post(url).status_code == 401
tools = rpc("viewer", "tools/list")["tools"]
assert {tool["name"] for tool in tools} == {"search_documents", "get_document"}
print("PASS tools/list, missing JWT rejected")
samples = {level: sample(level) for level in ("viewer", "analyst", "admin")}
for role, allowed in access.items():
    for level, doc in samples.items():
        result = call(role, "get_document", doc_id=doc["doc_id"])
        if level in allowed:
            assert data(result) == doc
        else:
            assert result["isError"] and "structuredContent" not in result
            assert doc["content"] not in result["content"][0]["text"]
    target = samples["admin" if role == "admin" else "analyst"]
    hits = data(call(role, "search_documents", query=target["title"], top_k=20,
                     category=target["category"]))["documents"]
    assert len(hits) <= 20
    assert all(d["min_role"] in allowed and d["category"] == target["category"] for d in hits)
    assert any(d["doc_id"] == target["doc_id"] for d in hits) == (target["min_role"] in allowed)
    print("PASS", role, "get_document x3, search category", target["category"], "hits", len(hits))

question = "Ai \u0111\u01b0\u1ee3c ph\u00ea duy\u1ec7t h\u1ea1n m\u1ee9c t\u00edn d\u1ee5ng?"
hits = data(call("viewer", "search_documents", query=question, top_k=3))["documents"]
assert 0 < len(hits) <= 3 and hits[0]["category"] == "credit"
assert hits[0]["content"] == data(call("viewer", "get_document", doc_id=hits[0]["doc_id"]))["content"]
print("PASS credit policy top-1", hits[0]["doc_id"], "score", round(hits[0]["score"], 4))
assert call("viewer", "search_documents", query=question, top_k=0)["isError"]
print("PASS invalid top_k rejected")
