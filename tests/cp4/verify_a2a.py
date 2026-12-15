"""Live CP4 A2A test. Uses one model completion via the research virtual key."""
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import httpx
from dotenv import dotenv_values
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services/agent-api"))
from main import app


def verify():
    env = dotenv_values(".env")
    headers = {"Authorization": "Bearer " + env["A2A_TOKEN"]}
    question = "Trần hạn mức tín dụng tối đa cho từng phân khúc SME, mid, enterprise là bao nhiêu?"
    print(datetime.now(timezone.utc).isoformat(), "CP4 A2A")
    with httpx.Client(base_url="http://127.0.0.1:28111", timeout=120) as client:
        card = client.get("/.well-known/agent-card.json").raise_for_status().json()
        assert card["url"] and card["skills"][0]["id"] == "policy-research"
        assert client.post("/", json={}).status_code == 401
        print("PASS public agent card and mandatory bearer for POST")
        invalid = {"jsonrpc": "2.0", "id": "empty", "method": "message/send",
                   "params": {"configuration": {"blocking": True}, "message": {
                       "role": "user", "messageId": uuid4().hex, "kind": "message",
                       "parts": [{"kind": "text", "text": " "}]}}}
        task = client.post("/", headers=headers, json=invalid).raise_for_status().json()["result"]
        assert task["status"]["state"] == "failed" and task["status"]["message"]
        print("PASS empty question ends in failed with message")
        with TestClient(app) as api:
            for role in ("viewer", "analyst"):
                login = api.post("/auth/login", json={"username": role, "password": env[role.upper()+"_PASSWORD"]})
                auth = {"Authorization": "Bearer " + login.json()["access_token"]}
                response = api.post("/tools/call", headers=auth, json={
                    "tool": "ask_research_agent", "args": {"question": question}})
                if role == "viewer":
                    assert response.status_code == 403
                    print("PASS viewer denied A2A")
            assert response.status_code == 200, response.status_code
            result = response.json()["result"]
        detail = client.post("/", headers=headers, json={
            "jsonrpc": "2.0", "id": "status", "method": "tasks/get",
            "params": {"id": result["task_id"]}}).raise_for_status().json()["result"]
        assert detail["status"]["state"] == "completed"
        assert {item["name"] for item in detail["artifacts"]} == {"answer", "sources"}
        assert result["sources"] and all(f"[{doc}]" in result["answer"] for doc in result["sources"])
        print("PASS analyst -> A2A completed, artifacts answer/sources", result["sources"])
        answer = result["answer"].lower()
        for value in ("400", "2", "10"):
            unit = "triệu" if value == "400" else "t[ỷỉ]"
            zeros = 2 if value == "400" else 3
            assert re.search(rf"(?<!\d){value}(?:\s*{unit}|(?:[., ]?000){{{zeros}}})", answer), value
        print("PASS segment caps: 400 million / 2 billion / 10 billion VND")
        metrics = client.get("/metrics").raise_for_status().text
        for state in ("failed", "completed"):
            assert 'day28_a2a_tasks_total{outcome="' + state + '"}' in metrics
        print("PASS A2A completed and failed metrics")


if __name__ == "__main__":
    verify()
