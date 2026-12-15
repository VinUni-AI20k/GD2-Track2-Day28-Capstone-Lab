import os
import sys
import time

import httpx

KEYS = [
    ("pipeline", "PIPELINE_LLM_KEY", 0.1, ["embed"]),
    ("mcp-knowledge", "KNOWLEDGE_LLM_KEY", 0.1, ["embed"]),
    ("agent-api", "AGENT_LLM_KEY", 1.0, ["llm", "embed"]),
    ("research-agent", "RESEARCH_LLM_KEY", 0.5, ["llm", "embed"]),
]


def main():
    base = os.environ.get("LITELLM_URL", "http://litellm:4000")
    headers = {"Authorization": f"Bearer {os.environ['LITELLM_MASTER_KEY']}"}
    with httpx.Client(base_url=base, headers=headers, timeout=30) as client:
        for attempt in range(60):
            try:
                if client.get("/health/readiness").status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(3)
        else:
            print("LiteLLM chưa sẵn sàng", file=sys.stderr)
            return 1
        for alias, env_name, budget, models in KEYS:
            key = os.environ[env_name]
            if client.get("/key/info", params={"key": key}).status_code == 200:
                print(f"key {alias}: đã có")
                continue
            resp = client.post("/key/generate", json={
                "key": key, "key_alias": alias, "max_budget": budget, "models": models,
                "metadata": {"service": alias}})
            if resp.status_code != 200:
                print(f"key {alias}: lỗi HTTP {resp.status_code}", file=sys.stderr)
                return 1
            print(f"key {alias}: tạo mới, ngân sách {budget} USD, models {models}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
