from secrets import compare_digest

from fastapi import APIRouter, Depends, HTTPException

from shared.auth import issue_token
from shared.config import Settings, get_settings
from shared.schemas import LoginRequest, TokenResponse

router = APIRouter()


@router.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, settings: Settings = Depends(get_settings)):
    accounts = {"viewer": settings.viewer_password, "analyst": settings.analyst_password}
    password = accounts.get(body.username)
    if password is None or not compare_digest(
        password.get_secret_value().encode(), body.password.get_secret_value().encode()
    ):
        raise HTTPException(401, "Invalid username or password")
    token = issue_token(body.username, body.username, settings.jwt_secret.get_secret_value())
    return TokenResponse(access_token=token, role=body.username)
