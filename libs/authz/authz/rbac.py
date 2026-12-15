from authz.jwt import ForbiddenError

ROLE_ORDER: dict[str, int] = {
    "viewer": 1,
    "analyst": 2,
    "admin": 3,
}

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


def is_allowed(role: str, tool: str) -> bool:
    """Return True if the given role is permitted to invoke the tool."""
    allowed_roles = TOOL_ROLES.get(tool)
    if allowed_roles is None:
        return False
    return role in allowed_roles


def require(role: str, tool: str) -> None:
    """Raise ForbiddenError if role is not permitted to invoke tool."""
    if not is_allowed(role, tool):
        raise ForbiddenError(f"Role '{role}' is not allowed to call '{tool}'")
