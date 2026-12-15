import hmac
import os

import httpx
from authz import issue_token
from fastapi import FastAPI, Header, HTTPException, Response
from openai import AsyncOpenAI
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest
from pydantic import BaseModel, Field

LITELLM_BASE_URL = os.environ.get("LITELLM_BASE_URL", "http://litellm:4000")
LITELLM_API_KEY = os.environ.get("RESEARCH_LITELLM_KEY", os.environ.get("LITELLM_API_KEY", ""))
PUBLIC_URL = os.environ.get("RESEARCH_AGENT_URL", "http://research-agent:28111")

A2A_TASKS_TOTAL = Counter(
    "day28_a2a_tasks_total",
    "Total A2A research tasks",
    ["outcome"],
)

app = FastAPI(title="research-agent")


class TaskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


def _verify_a2a_token(authorization: str | None) -> None:
    expected = os.environ.get("A2A_TOKEN", "")
    if not expected:
        raise HTTPException(status_code=500, detail="A2A_TOKEN is not configured")
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Missing Bearer token")
    provided = authorization.split(" ", 1)[1].strip()
    if not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="Invalid A2A token")


async def _search_knowledge(question: str, jwt_token: str) -> list[dict]:
    """Call mcp-knowledge search_documents via LiteLLM /mcp endpoint."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "search_documents",
            "arguments": {"query": question, "top_k": 4},
        },
    }
    headers = {
        "Authorization": f"Bearer {LITELLM_API_KEY}",
        "x-mcp-mcp-knowledge-authorization": f"Bearer {jwt_token}",
        "Content-Type": "application/json",
    }
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(f"{LITELLM_BASE_URL}/mcp", json=payload, headers=headers)
        resp.raise_for_status()
        data = resp.json()
    result = data.get("result", {})
    if isinstance(result, dict) and "content" in result:
        return result["content"]
    return result if isinstance(result, list) else []


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "research-agent"}


@app.get("/metrics")
def metrics() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/.well-known/agent.json")
def agent_card() -> dict:
    return {
        "name": "research-agent",
        "description": "Policy research agent that searches internal documents and cites [DOC-...] sources.",
        "url": PUBLIC_URL,
        "capabilities": {"streaming": False, "pushNotifications": False},
        "skills": [
            {
                "id": "policy-research",
                "name": "Policy Research",
                "description": "Search policy documents and answer with [DOC-...] citations.",
            }
        ],
    }


@app.post("/tasks")
async def execute_task(
    req: TaskRequest,
    authorization: str | None = Header(default=None),
) -> dict:
    _verify_a2a_token(authorization)

    try:
        token = issue_token(sub="research-agent", role="research", ttl=120)
        hits = await _search_knowledge(req.question, token)

        client = AsyncOpenAI(base_url=f"{LITELLM_BASE_URL}/v1", api_key=LITELLM_API_KEY or "dummy")
        completion = await client.chat.completions.create(
            model="llm",
            temperature=0,
            max_tokens=500,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Bạn là trợ lý nghiên cứu chính sách. Chỉ dùng thông tin từ tài liệu được cung cấp, "
                        "trả lời ngắn gọn tối đa 5 câu bằng tiếng Việt và trích nguồn dạng [DOC-...]. "
                        "Không thực hiện bất kỳ hành động ghi dữ liệu nào."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Câu hỏi: {req.question}\n\nTài liệu:\n{hits}",
                },
            ],
        )
        answer = completion.choices[0].message.content or ""
        sources = []
        for h in hits:
            if isinstance(h, dict) and h.get("doc_id"):
                sources.append(h["doc_id"])

        A2A_TASKS_TOTAL.labels(outcome="ok").inc()
        return {
            "status": "completed",
            "artifacts": {
                "answer": answer,
                "sources": list(dict.fromkeys(sources)),
            },
        }
    except Exception as exc:
        A2A_TASKS_TOTAL.labels(outcome="failed").inc()
        raise HTTPException(status_code=500, detail=f"Research task failed: {exc}") from exc
