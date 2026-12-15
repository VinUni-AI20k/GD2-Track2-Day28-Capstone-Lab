"""JWT HS256 dùng chung + ma trận quyền công cụ (docs/API-SPEC.md).

Mỗi service tự verify token (không tin lẫn nhau). Không bao giờ nhận alg "none".
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass

import jwt

ISSUER = os.environ.get("JWT_ISSUER", "vin-day28")
ALGORITHM = "HS256"
ROLES = frozenset({"viewer", "analyst", "admin", "research"})

# Thứ bậc để lọc tài liệu theo min_role (research chỉ thấy mức viewer: least privilege).
_DOC_LEVELS = {"viewer": ["viewer"], "research": ["viewer"],
               "analyst": ["viewer", "analyst"], "admin": ["viewer", "analyst", "admin"]}

# Ma trận quyền công cụ: tool -> vai trò được phép (khớp bảng trong docs/API-SPEC.md).
TOOL_ROLES: dict[str, frozenset[str]] = {
    "describe_dataset": frozenset({"viewer", "analyst", "admin", "research"}),
    "read_crm": frozenset({"viewer", "analyst", "admin"}),
    "read_erp": frozenset({"analyst", "admin"}),
    "query_gold": frozenset({"viewer", "analyst", "admin"}),
    "get_lineage": frozenset({"viewer", "analyst", "admin"}),
    "search_documents": frozenset({"viewer", "analyst", "admin", "research"}),
    "get_document": frozenset({"viewer", "analyst", "admin", "research"}),
    "create_credit_request": frozenset({"analyst", "admin"}),
    "run_python": frozenset({"viewer", "analyst", "admin"}),
    "ask_research_agent": frozenset({"analyst", "admin"}),
}


class AuthError(Exception):
    """Thiếu/sai token -> HTTP 401."""


class Forbidden(Exception):
    """Token hợp lệ nhưng không đủ quyền -> HTTP 403."""


@dataclass(frozen=True)
class Claims:
    sub: str
    role: str
    exp: int


def _secret() -> str:
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 16:
        raise RuntimeError("JWT_SECRET chưa được cấu hình (>= 16 ký tự)")
    return secret


def issue(sub: str, role: str, ttl: int = 900, secret: str | None = None) -> str:
    if role not in ROLES:
        raise ValueError(f"vai trò không hợp lệ: {role}")
    iat = int(time.time())
    payload = {"iss": ISSUER, "sub": sub, "role": role, "iat": iat, "exp": iat + ttl}
    return jwt.encode(payload, secret or _secret(), algorithm=ALGORITHM)


def verify(token: str | None, secret: str | None = None) -> Claims:
    if not token:
        raise AuthError("thiếu token")
    try:
        data = jwt.decode(
            token, secret or _secret(), algorithms=[ALGORITHM], issuer=ISSUER,
            options={"require": ["exp", "sub", "role", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(f"token không hợp lệ: {type(exc).__name__}") from exc
    sub, role = data.get("sub"), data.get("role")
    if not isinstance(sub, str) or not sub:
        raise AuthError("token thiếu sub")
    if role not in ROLES:
        raise Forbidden(f"vai trò không hợp lệ: {role!r}")
    return Claims(sub=sub, role=role, exp=int(data["exp"]))


def bearer_from_header(value: str | None) -> str | None:
    if not value:
        return None
    parts = value.split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def require_tool(claims: Claims, tool: str) -> None:
    allowed = TOOL_ROLES.get(tool)
    if allowed is None:
        raise Forbidden(f"công cụ không tồn tại: {tool}")
    if claims.role not in allowed:
        raise Forbidden(f"vai trò '{claims.role}' không được dùng công cụ '{tool}'")


def allowed_doc_roles(role: str) -> list[str]:
    """Các giá trị min_role của tài liệu mà vai trò này được phép thấy."""
    try:
        return list(_DOC_LEVELS[role])
    except KeyError:
        raise Forbidden(f"vai trò không hợp lệ: {role!r}") from None
