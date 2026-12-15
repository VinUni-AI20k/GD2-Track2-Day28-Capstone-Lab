import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from shared.auth import issue_token, verify_token
from shared.config import Settings, get_settings

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services/agent-api"))
from main import app

SECRET = "test-only-" * 4


@pytest.fixture
def client():
    settings = Settings(_env_file=None, jwt_secret=SECRET,
                        viewer_password="demo-viewer", analyst_password="demo-analyst")
    app.dependency_overrides[get_settings] = lambda: settings
    try:
        with TestClient(app) as api:
            yield api
    finally:
        app.dependency_overrides.pop(get_settings)


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


@pytest.mark.parametrize("role", ["viewer", "analyst"])
def test_login(client, role):
    response = client.post("/auth/login", json={"username": role, "password": "demo-" + role})
    assert response.status_code == 200
    data = response.json()
    assert data["role"] == role and data["token_type"] == "bearer"
    claims = verify_token(data["access_token"], SECRET)
    assert claims["sub"] == claims["role"] == role
    assert claims["iss"] == "vin-day28"
    assert claims["exp"] - claims["iat"] == 3600


def test_login_failure(client):
    response = client.post("/auth/login", json={"username": "viewer", "password": "wrong"})
    assert response.status_code == 401


def test_expired():
    token = issue_token("viewer", "viewer", SECRET, ttl=-1)
    with pytest.raises(HTTPException) as exc:
        verify_token(token, SECRET)
    assert exc.value.status_code == 401
