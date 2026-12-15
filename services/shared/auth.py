"""Shared JWT HS256 authentication, RBAC matrix, and secret redaction helpers.

Contract (docs/API-SPEC.md):
- Algorithm: HS256 ONLY (explicitly rejects "none" and other algorithms)
- Issuer: "vin-day28"
- Required claims: sub, role, iat, exp
- Valid roles: viewer, analyst, admin, research
"""

from __future__ import annotations

import hmac
import os
import re
import time
from dataclasses import dataclass
from typing import Any

import jwt
from jwt import InvalidTokenError

JWT_ISSUER = "vin-day28"
JWT_ALGORITHM = "HS256"

VALID_ROLES: frozenset[str] = frozenset({"viewer", "analyst", "admin", "research"})
APPROVER_ROLES: frozenset[str] = frozenset({"analyst", "admin"})

ROLE_LEVEL: dict[str, int] = {
    "viewer": 1,
    "research": 1,
    "analyst": 2,
    "admin": 3,
}

# Tool permission matrix from docs/API-SPEC.md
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

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE),
    re.compile(r"(sk-[A-Za-z0-9\-_]{10,})"),
    re.compile(r"(sk-or-v1-[A-Za-z0-9]{10,})"),
    re.compile(r"(eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+)"),
    re.compile(r"((?:password|api_key|secret|token)\s*[=:]\s*['\"]?)([^'\"\s,;]+)", re.IGNORECASE),
)


class AuthError(Exception):
    """Authentication or authorization error with HTTP status code."""

    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class UserClaims:
    """Verified JWT claims."""

    sub: str
    role: str
    iat: int
    exp: int
    raw_token: str


def _get_jwt_secret(secret: str | None = None) -> str:
    resolved = secret if secret is not None else os.environ.get("JWT_SECRET", "")
    if not resolved or len(resolved) < 16:
        raise AuthError("JWT_SECRET is not configured properly", status_code=500)
    return resolved


def issue_token(
    sub: str,
    role: str,
    ttl: int = 3600,
    secret: str | None = None,
) -> str:
    """Sign a HS256 JWT with issuer 'vin-day28' and required claims."""
    if not sub or not isinstance(sub, str):
        raise ValueError("sub must be a non-empty string")
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role: {role}")
    if ttl <= 0:
        raise ValueError("ttl must be positive")

    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": JWT_ISSUER,
        "sub": sub,
        "role": role,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, _get_jwt_secret(secret), algorithm=JWT_ALGORITHM)


def extract_bearer_token(authorization_header: str | None) -> str:
    """Extract raw bearer token from an Authorization header."""
    if not authorization_header:
        raise AuthError("Missing Authorization header", status_code=401)
    parts = authorization_header.strip().split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthError("Invalid Authorization header format", status_code=401)
    return parts[1].strip()


def verify_token(token: str, secret: str | None = None) -> UserClaims:
    """Verify HS256 JWT strictly: fixed algorithm, issuer, required claims, valid role."""
    if not token:
        raise AuthError("Missing token", status_code=401)
    try:
        header = jwt.get_unverified_header(token)
        if header.get("alg") != JWT_ALGORITHM:
            raise AuthError("Disallowed JWT algorithm", status_code=401)
        payload = jwt.decode(
            token,
            _get_jwt_secret(secret),
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["iss", "sub", "role", "iat", "exp"]},
        )
    except AuthError:
        raise
    except InvalidTokenError as exc:
        raise AuthError(f"Invalid or expired token: {exc}", status_code=401) from exc

    sub = payload.get("sub")
    role = payload.get("role")
    if not isinstance(sub, str) or not sub.strip():
        raise AuthError("Invalid sub claim", status_code=401)
    if role not in VALID_ROLES:
        raise AuthError(f"Forbidden role: {role}", status_code=403)

    return UserClaims(
        sub=sub,
        role=role,
        iat=int(payload["iat"]),
        exp=int(payload["exp"]),
        raw_token=token,
    )


def verify_authorization_header(
    authorization_header: str | None,
    secret: str | None = None,
) -> UserClaims:
    """Extract and verify a Bearer JWT from an Authorization header."""
    token = extract_bearer_token(authorization_header)
    return verify_token(token, secret=secret)


def verify_static_bearer(
    authorization_header: str | None,
    expected_token: str | None,
) -> None:
    """Constant-time verification for service-to-service bearer tokens (SANDBOX_TOKEN, A2A_TOKEN)."""
    if not expected_token:
        raise AuthError("Service bearer token is not configured", status_code=500)
    token = extract_bearer_token(authorization_header)
    if not hmac.compare_digest(token.encode("utf-8"), expected_token.encode("utf-8")):
        raise AuthError("Invalid bearer token", status_code=401)


def is_tool_allowed(tool_name: str, role: str) -> bool:
    """Check whether a role is allowed to call a given tool."""
    allowed = TOOL_ROLES.get(tool_name)
    if allowed is None:
        return False
    return role in allowed


def can_approve(role: str) -> bool:
    """Only analyst and admin may approve or reject HITL credit requests."""
    return role in APPROVER_ROLES


def normalize_tool_name(raw_name: str) -> str:
    """Strip LiteLLM/MCP server prefix (e.g. 'mcp_data-read_crm' -> 'read_crm')."""
    if not raw_name:
        return raw_name
    for sep in ("-", "/", ":", "__"):
        if sep in raw_name:
            candidate = raw_name.rsplit(sep, 1)[-1]
            if candidate in TOOL_ROLES:
                return candidate
    return raw_name


def redact_secrets(text: str) -> str:
    """Redact tokens, API keys, and passwords from log or trace strings."""
    if not text:
        return text
    masked = text
    masked = _SECRET_PATTERNS[0].sub(r"\1[REDACTED]", masked)
    masked = _SECRET_PATTERNS[1].sub("[REDACTED_KEY]", masked)
    masked = _SECRET_PATTERNS[2].sub("[REDACTED_KEY]", masked)
    masked = _SECRET_PATTERNS[3].sub("[REDACTED_JWT]", masked)
    masked = _SECRET_PATTERNS[4].sub(r"\1[REDACTED]", masked)
    return masked
