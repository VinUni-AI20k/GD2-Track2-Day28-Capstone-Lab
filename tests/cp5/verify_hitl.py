"""Executed only inside a temporary Compose project."""
import os
import re
import sys

import httpx

project = os.environ["CP5_TEST_PROJECT"]
assert re.fullmatch(r"cp5-check-[0-9a-f]{32}", project)
phase = sys.argv[1]
client = httpx.Client(base_url="http://127.0.0.1:8000", timeout=90)


def login(role):
    result = client.post("/auth/login", json={"username": role,
                         "password": os.environ[role.upper()+"_PASSWORD"]}).raise_for_status()
    return {"Authorization": "Bearer " + result.json()["access_token"]}


auth = login("analyst")
message = "Tạo yêu cầu nâng hạn mức 250 triệu VND cho C-42, lý do tăng doanh thu"
if phase != "approve":
    body = {"thread_id": project, "message": message if phase != "reject" else message + " quý tới"}
    result = client.post("/chat", headers=auth, json=body).raise_for_status().json()
    assert result["status"] == "approval_required" and result["interrupt"]["requested_vnd"] == 250000000
if phase == "propose":
    r = client.post("/chat/resume", headers=login("viewer"), json={"thread_id": project, "approve": True})
    assert r.status_code == 403
    print("PASS viewer cannot approve")
else:
    result = client.post("/chat/resume", headers=auth, json={
        "thread_id": project, "approve": phase != "reject"}).raise_for_status().json()
    assert result["status"] == "done"
    if phase == "reject":
        assert not result["tool_calls"]
    else:
        assert result["tool_calls"] == ["create_credit_request"]
        assert "submitted" in result["answer"]
        code = re.search(r"R-\d+", result["answer"])[0]
        if phase == "replay":
            history = client.get("/threads/" + project, headers=auth).raise_for_status().json()
            assert code in history["last"][1]["content"]
        print("PASS", phase, code)
