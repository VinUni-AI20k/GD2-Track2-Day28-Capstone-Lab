from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials
from pydantic import BaseModel

from shared.auth import bearer, current_user
from shared.config import Settings, get_settings
from operations import invoke

router = APIRouter()


class ToolCall(BaseModel):
    tool: str
    args: dict[str, Any]


@router.post("/tools/call")
async def call_tool(body: ToolCall, request: Request,
                    user: dict = Depends(current_user),
                    credentials: HTTPAuthorizationCredentials = Depends(bearer),
                    settings: Settings = Depends(get_settings)):
    try:
        data = await invoke(request.app, settings, credentials.credentials, user["role"],
                            body.tool, body.args, request.headers.get("traceparent"))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, "MCP request failed") from exc
    return {"tool": body.tool, "result": data}
