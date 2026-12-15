from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel

from shared.auth import bearer, current_user
from shared.config import Settings, get_settings
from shared.mcp_gateway import Gateway
from shared.permissions import require_tool

router = APIRouter()


class ToolCall(BaseModel):
    tool: str
    args: dict[str, Any]


@router.post("/tools/call")
async def call_tool(body: ToolCall, request: Request,
                    user: dict = Depends(current_user),
                    credentials: HTTPAuthorizationCredentials = Depends(bearer),
                    settings: Settings = Depends(get_settings)):
    require_tool(user["role"], body.tool)
    if body.tool == "create_credit_request":
        raise HTTPException(403, "Credit requests require approval through chat")
    if body.tool in {"run_python", "ask_research_agent"}:
        raise HTTPException(501, "Local agent tool not connected yet")
    if not settings.agent_llm_key:
        raise HTTPException(503, "Agent gateway not configured")
    if not hasattr(request.app.state, "gateway"):
        request.app.state.gateway = Gateway(
            settings.litellm_url, settings.agent_llm_key.get_secret_value(),
            settings.jwt_secret.get_secret_value(),
        )
    gateway = request.app.state.gateway
    try:
        data = await gateway.call(credentials.credentials, body.tool, body.args,
                                  request.headers.get("traceparent"))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, "MCP request failed") from exc
    return {"tool": body.tool, "result": data}
