import time

import jwt
import pytest

from vin_common import auth

SECRET = "test-secret-test-secret-1234567890ab"


def mk(**over):
    now = int(time.time())
    payload = {"iss": "vin-day28", "sub": "u1", "role": "analyst", "iat": now, "exp": now + 60, **over}
    payload = {k: v for k, v in payload.items() if v is not None}
    return jwt.encode(payload, SECRET, algorithm="HS256")


def test_roundtrip():
    c = auth.verify(auth.issue("alice", "viewer", ttl=60))
    assert (c.sub, c.role) == ("alice", "viewer")


@pytest.mark.parametrize("token", [
    mk(exp=int(time.time()) - 5),        # hết hạn
    mk(exp=None),                        # thiếu exp
    mk(sub=None),                        # thiếu sub
    mk(role=None),                       # thiếu role
    mk(iss="ke-gia-mao"),                # sai issuer
    jwt.encode({"iss": "vin-day28", "sub": "u", "role": "admin", "exp": int(time.time()) + 60}, "khac" * 8, "HS256"),
    "rac.rac.rac", "", None,
])
def test_rejects_bad_tokens(token):
    with pytest.raises(auth.AuthError):
        auth.verify(token)


def test_alg_none_rejected():
    now = int(time.time())
    token = jwt.encode({"iss": "vin-day28", "sub": "u", "role": "admin", "exp": now + 60}, None, algorithm="none")
    with pytest.raises(auth.AuthError):
        auth.verify(token)


def test_unknown_role_forbidden():
    with pytest.raises(auth.Forbidden):
        auth.verify(mk(role="superuser"))
    with pytest.raises(ValueError):
        auth.issue("x", "superuser")


def test_bearer_parsing():
    assert auth.bearer_from_header("Bearer abc") == "abc"
    assert auth.bearer_from_header("bearer  abc") == "abc"
    assert auth.bearer_from_header("Basic abc") is None
    assert auth.bearer_from_header(None) is None


# Ma trận trong docs/API-SPEC.md: (công cụ) -> (viewer, analyst, admin, research)
SPEC = {
    "describe_dataset": (1, 1, 1, 1), "read_crm": (1, 1, 1, 0), "read_erp": (0, 1, 1, 0),
    "query_gold": (1, 1, 1, 0), "get_lineage": (1, 1, 1, 0), "search_documents": (1, 1, 1, 1),
    "get_document": (1, 1, 1, 1), "create_credit_request": (0, 1, 1, 0),
    "run_python": (1, 1, 1, 0), "ask_research_agent": (0, 1, 1, 0),
}


@pytest.mark.parametrize("tool", SPEC)
def test_matrix_matches_spec(tool):
    for role, expected in zip(("viewer", "analyst", "admin", "research"), SPEC[tool]):
        claims = auth.Claims("u", role, 0)
        if expected:
            auth.require_tool(claims, tool)
        else:
            with pytest.raises(auth.Forbidden):
                auth.require_tool(claims, tool)


def test_doc_roles_hierarchy():
    assert auth.allowed_doc_roles("viewer") == ["viewer"]
    assert auth.allowed_doc_roles("analyst") == ["viewer", "analyst"]
    assert auth.allowed_doc_roles("admin") == ["viewer", "analyst", "admin"]
    assert auth.allowed_doc_roles("research") == ["viewer"]
