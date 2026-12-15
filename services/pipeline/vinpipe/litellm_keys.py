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


MCP_GRANTS = {
    "agent-api": ("mcp_data", "mcp_knowledge", "mcp_actions"),
    "research-agent": ("mcp_knowledge",),
}


def mcp_permissions(client):
    response = client.get("/v1/mcp/server")
    response.raise_for_status()
    servers = {s["server_name"]: s["server_id"] for s in response.json()}
    return {
        alias: {"mcp_servers": [servers[name] for name in names]}
        for alias, names in MCP_GRANTS.items()
    }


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
        permissions = mcp_permissions(client)
        for alias, env_name, budget, models in KEYS:
            key = os.environ[env_name]
            info = client.get("/key/info", params={"key": key})
            permission = permissions.get(alias)
            if info.status_code == 200:
                current = info.json()["info"].get("object_permission") or {}
                if permission and set(current.get("mcp_servers") or []) != set(permission["mcp_servers"]):
                    update = client.post("/key/update", json={"key": key, "object_permission": permission})
                    update.raise_for_status()
                    print(f"key {alias}: updated MCP grants")
                print(f"key {alias}: đã có")
                continue
            resp = client.post("/key/generate", json={
                "key": key, "key_alias": alias, "max_budget": budget, "models": models,
                **({"object_permission": permission} if permission else {}),
                "metadata": {"service": alias}})
            if resp.status_code != 200:
                print(f"key {alias}: lỗi HTTP {resp.status_code}", file=sys.stderr)
                return 1
            print(f"key {alias}: tạo mới, ngân sách {budget} USD, models {models}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
