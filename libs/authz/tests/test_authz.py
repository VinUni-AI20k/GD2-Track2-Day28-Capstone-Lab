import jwt
import pytest

from authz import AuthError, ForbiddenError, is_allowed, issue_token, require, verify_token

TEST_SECRET = "test-secret-key-for-unit-tests-only"


def test_issue_and_verify_roundtrip():
    token = issue_token(sub="alice", role="analyst", ttl=300, secret=TEST_SECRET)
    claims = verify_token(token, secret=TEST_SECRET)
    assert claims["sub"] == "alice"
    assert claims["role"] == "analyst"
    assert claims["iss"] == "vin-day28"


def test_reject_alg_none():
    token = jwt.encode(
        {"iss": "vin-day28", "sub": "alice", "role": "admin", "iat": 1, "exp": 9999999999},
        "",
        algorithm="none",
    )
    with pytest.raises(AuthError):
        verify_token(token, secret=TEST_SECRET)


def test_reject_wrong_secret_and_expired():
    token = issue_token(sub="bob", role="viewer", ttl=300, secret=TEST_SECRET)
    with pytest.raises(AuthError):
        verify_token(token, secret="wrong-secret")

    expired = issue_token(sub="bob", role="viewer", ttl=-10, secret=TEST_SECRET)
    with pytest.raises(AuthError):
        verify_token(expired, secret=TEST_SECRET)


def test_reject_unknown_role():
    token = jwt.encode(
        {"iss": "vin-day28", "sub": "x", "role": "superuser", "iat": 1, "exp": 9999999999},
        TEST_SECRET,
        algorithm="HS256",
    )
    with pytest.raises(ForbiddenError):
        verify_token(token, secret=TEST_SECRET)


def test_rbac_matrix():
    assert is_allowed("viewer", "read_crm") is True
    assert is_allowed("viewer", "read_erp") is False
    assert is_allowed("viewer", "create_credit_request") is False
    assert is_allowed("analyst", "read_erp") is True
    assert is_allowed("analyst", "create_credit_request") is True
    assert is_allowed("research", "search_documents") is True
    assert is_allowed("research", "create_credit_request") is False

    with pytest.raises(ForbiddenError):
        require("viewer", "read_erp")
    require("analyst", "read_erp")
