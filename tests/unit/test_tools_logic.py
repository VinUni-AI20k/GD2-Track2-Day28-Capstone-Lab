import pytest

from conftest import load_service


def test_request_id_deterministic():
    actions = load_service("mcp-actions")
    a = actions.request_id_for("key-abcdef-1")
    assert a == actions.request_id_for("key-abcdef-1")
    assert a != actions.request_id_for("key-abcdef-2")
    assert a.startswith("R-") and a[2:].isdigit()


@pytest.mark.parametrize("args", [
    ("", 1_000_000, "ok", "key-12345678"),
    ("C-1", 0, "ok", "key-12345678"),
    ("C-1", -5, "ok", "key-12345678"),
    ("C-1", 5_000_000_001, "ok", "key-12345678"),
    ("C-1", 1.5, "ok", "key-12345678"),
    ("C-1", True, "ok", "key-12345678"),
    ("C-1", 1_000_000, "  ", "key-12345678"),
    ("C-1", 1_000_000, "x" * 501, "key-12345678"),
    ("C-1", 1_000_000, "ok", "short"),
    ("C-1", 1_000_000, "ok", "k" * 81),
])
def test_validation_rejects(args):
    with pytest.raises(ValueError):
        load_service("mcp-actions").validate(*args)


def test_validation_accepts_boundaries():
    v = load_service("mcp-actions").validate
    v("C-1", 1, "ok", "12345678")
    v("C-1", 5_000_000_000, "x" * 500, "k" * 80)


def test_role_filter_is_in_query():
    k = load_service("mcp-knowledge")
    flt = k.role_filter("viewer", category="credit")
    assert flt.must[0].key == "min_role" and flt.must[0].match.any == ["viewer"]
    assert any(c.key == "category" for c in flt.must)
    assert k.role_filter("admin").must[0].match.any == ["viewer", "analyst", "admin"]


def test_limit_clamped():
    d = load_service("mcp-data")
    assert d._limit(9999) == 50 and d._limit(0) == 20 and d._limit(-3) == 1
    with pytest.raises(ValueError):
        d._limit("abc")
