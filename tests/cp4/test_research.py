"""Exercise A2A events without a live model or database."""
import sys
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services/research-agent"))
from research_agent import main


@pytest.fixture
def client(monkeypatch):
    for key in ["A2A_TOKEN", "RESEARCH_LLM_KEY", "JWT_SECRET"]:
        monkeypatch.setenv(key, "test-only-" * 4)
    monkeypatch.setenv("LITELLM_URL", "http://local.test")
    with TestClient(main.create_app()) as api:
        yield api


def test_card_and_auth(client):
    assert client.get("/.well-known/agent-card.json").json()["skills"][0]["id"] == "policy-research"
    assert client.post("/", json={}).status_code == 401


@pytest.mark.parametrize("citation,state", [("DOC-EXAMPLE-01", "completed"), ("DOC-OTHER", "failed")])
def test_research_citation(client, monkeypatch, citation, state):
    async def search(self, token, name, args):
        assert name == "search_documents" and args["top_k"] == 4
        return {"documents": [{"doc_id": "DOC-EXAMPLE-01", "content": "Example policy"}]}

    async def completion(self, url, **options):
        assert options["json"]["model"] == "llm"
        return httpx.Response(200, request=httpx.Request("POST", url), json={
            "choices": [{"message": {"content": f"Example [{citation}]"}}]})

    monkeypatch.setattr(main.Gateway, "call", search)
    monkeypatch.setattr(httpx.AsyncClient, "post", completion)
    message = {"messageId": uuid4().hex, "role": "user", "kind": "message",
               "parts": [{"kind": "text", "text": "Policy?"}]}
    result = client.post("/", headers={"Authorization": "Bearer " + "test-only-" * 4},
                         json={"id": 1, "jsonrpc": "2.0", "method": "message/send",
                               "params": {"message": message, "configuration": {"blocking": True}}})
    task = result.json()["result"]
    assert task["status"]["state"] == state
    if state == "completed":
        assert [a["name"] for a in task["artifacts"]] == ["answer", "sources"]
    else:
        assert not task.get("artifacts")
