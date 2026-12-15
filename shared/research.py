"""Blocking A2A 0.3 message/send client for the agent's research tool."""
from uuid import uuid4

import httpx


async def ask_research_agent(question: str, url: str, token: str) -> dict:
    question = question.strip()
    if not 1 <= len(question) <= 2000:
        raise ValueError("Question must contain 1–2000 characters")
    message = {"kind": "message", "messageId": uuid4().hex, "role": "user",
               "parts": [{"kind": "text", "text": question}]}
    payload = {"jsonrpc": "2.0", "id": uuid4().hex, "method": "message/send",
               "params": {"message": message, "configuration": {"blocking": True}}}
    async with httpx.AsyncClient(timeout=115, trust_env=False) as client:
        response = await client.post(url, json=payload, headers={"Authorization": "Bearer " + token})
        response.raise_for_status()
        task = response.json().get("result", {})
    if task.get("status", {}).get("state") != "completed":
        raise RuntimeError("Research task did not complete")
    parts = {artifact["name"]: artifact["parts"][0] for artifact in task["artifacts"]}
    return {"answer": parts["answer"]["text"], "sources": parts["sources"]["data"]["sources"],
            "task_id": task["id"]}
