import time

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from shared.config import Settings, get_settings
from shared.permissions import ROLES

ISSUER = "vin-day28"
bearer = HTTPBearer(auto_error=False)


def issue_token(subject: str, role: str, secret: str, ttl: int = 3600) -> str:
    if role not in ROLES or not subject:
        raise ValueError("Invalid identity")
    now = int(time.time())
    claims = {"iss": ISSUER, "sub": subject, "role": role,
              "iat": now, "exp": now + ttl}
    return jwt.encode(claims, secret, algorithm="HS256")


def verify_token(token: str, secret: str) -> dict:
    try:
        claims = jwt.decode(token, secret, algorithms=["HS256"], issuer=ISSUER,
                            options={"require": ["sub", "role", "exp", "iat"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid or expired token",
                            headers={"WWW-Authenticate": "Bearer"}) from None
    if not isinstance(claims["role"], str) or claims["role"] not in ROLES:
        raise HTTPException(403, "Unknown role")
    return claims


def current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    settings: Settings = Depends(get_settings),
) -> dict:
    if not credentials:
        raise HTTPException(401, "Missing token", headers={"WWW-Authenticate": "Bearer"})
    return verify_token(credentials.credentials, settings.jwt_secret.get_secret_value())
