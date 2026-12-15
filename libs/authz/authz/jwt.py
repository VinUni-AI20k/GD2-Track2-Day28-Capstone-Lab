import os
import time
from typing import Any

import jwt

JWT_ISSUER = "vin-day28"
JWT_ALGORITHM = "HS256"
VALID_ROLES = frozenset({"viewer", "analyst", "admin", "research"})


class AuthError(Exception):
    """Raised when a JWT token is missing, malformed, or invalid (HTTP 401)."""

    status_code = 401


class ForbiddenError(Exception):
    """Raised when an authenticated principal lacks permission (HTTP 403)."""

    status_code = 403


def _get_secret(secret: str | None = None) -> str:
    resolved = secret if secret is not None else os.environ.get("JWT_SECRET", "")
    if not resolved:
        raise AuthError("JWT_SECRET is not configured")
    return resolved


def issue_token(
    sub: str,
    role: str,
    ttl: int = 3600,
    secret: str | None = None,
) -> str:
    """Issue an HS256 JWT with iss, sub, role, iat, and exp claims."""
    if role not in VALID_ROLES:
        raise ForbiddenError(f"Invalid role: {role}")
    now = int(time.time())
    payload = {
        "iss": JWT_ISSUER,
        "sub": sub,
        "role": role,
        "iat": now,
        "exp": now + ttl,
    }
    return jwt.encode(payload, _get_secret(secret), algorithm=JWT_ALGORITHM)


def verify_token(token: str, secret: str | None = None) -> dict[str, Any]:
    """Verify an HS256 JWT, enforcing issuer, required claims, and valid role."""
    if not token:
        raise AuthError("Missing token")
    try:
        claims = jwt.decode(
            token,
            _get_secret(secret),
            algorithms=[JWT_ALGORITHM],
            issuer=JWT_ISSUER,
            options={"require": ["exp", "sub", "role", "iat", "iss"]},
        )
    except jwt.PyJWTError as exc:
        raise AuthError(f"Invalid token: {exc}") from exc

    role = claims.get("role")
    if role not in VALID_ROLES:
        raise ForbiddenError(f"Unsupported role: {role}")
    return claims
