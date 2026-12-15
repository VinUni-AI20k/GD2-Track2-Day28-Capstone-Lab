import pytest
from fastapi import HTTPException

from shared.permissions import TOOL_ROLES, require_tool

ALL = {"describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage",
       "search_documents", "get_document", "create_credit_request",
       "run_python", "ask_research_agent"}
ALLOWED = {
    "viewer": ALL - {"read_erp", "create_credit_request", "ask_research_agent"},
    "analyst": ALL,
    "admin": ALL,
    "research": {"describe_dataset", "search_documents", "get_document"},
}


@pytest.mark.parametrize("role", ALLOWED)
@pytest.mark.parametrize("tool", sorted(ALL))
def test_permissions(role, tool):
    assert set(TOOL_ROLES) == ALL
    if tool in ALLOWED[role]:
        require_tool(role, tool)
    else:
        with pytest.raises(HTTPException) as exc:
            require_tool(role, tool)
        assert exc.value.status_code == 403


def test_unknown_tool():
    with pytest.raises(HTTPException) as exc:
        require_tool("admin", "unknown")
    assert exc.value.status_code == 404
