from fastapi import HTTPException

ROLES = frozenset({"viewer", "analyst", "admin", "research"})
STAFF = frozenset({"analyst", "admin"})
USERS = STAFF | {"viewer"}

TOOL_ROLES = {
    "describe_dataset": ROLES,
    "read_crm": USERS,
    "read_erp": STAFF,
    "query_gold": USERS,
    "get_lineage": USERS,
    "search_documents": ROLES,
    "get_document": ROLES,
    "create_credit_request": STAFF,
    "run_python": USERS,
    "ask_research_agent": STAFF,
}


def require_tool(role: str, tool: str) -> None:
    if tool not in TOOL_ROLES:
        raise HTTPException(404, "Unknown tool")
    if role not in TOOL_ROLES[tool]:
        raise HTTPException(403, "Forbidden")
