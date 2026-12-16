# MCP Data (CP4)

Five read-only tools at `/mcp` (stateless Streamable HTTP, JSON responses), plus
`/health` and Prometheus `/metrics`. Container port 8000; host binding
`127.0.0.1:${PORT_MCP_DATA:-28112}`. Start with the `agents` or `all` Compose profile
after Postgres and pipeline are available; there are no cross-profile dependencies.

Environment: `JWT_SECRET`, `PG_DSN` (Compose uses `AGENT_APP_PG_DSN`, role
`agent_app`), `PIPELINE_URL`, `PIPELINE_TOKEN`, and optional `PORT_MCP_DATA`.

`describe_dataset` lists CRM, ERP and Gold definitions, columns, tool permissions,
domains, confirmed+paid revenue and credit caps. Research may only use this tool.
Viewer may also read CRM, Gold and lineage; analyst/admin may use all five tools.
Every MCP tool call verifies the request's Bearer JWT and RBAC before argument
validation. The small FastMCP override is needed because MCP 1.30 otherwise
validates arguments first. Denials are tool errors containing HTTP 401/403.
H6 metrics use bounded roles (`none`/`invalid` for unverified credentials);
denials count as outcome `error`, as required by H6.

CRM/ERP use parameterized queries in one REPEATABLE READ READ ONLY transaction
per call, with 5-second connection/statement timeouts. Totals cover all matches,
even when rows are truncated; ERP includes integer VND totals and omits
idempotency keys. Rows sort by numeric ID then text ID (malformed source IDs
without a numeric suffix sort last). Regions match trimmed NFC/casefold names.
Blocking psycopg calls run in a worker thread; pipeline reads use one lifespan
AsyncClient with short timeouts. Errors/logs omit credentials and upstream bodies.

Filtered Gold reads fetch `/gold/account_facts` once and filter locally. This
intentional H2 option keeps rows, `gold_version` (including 0), and `published_at`
from the same publication, including an absent account. Separate `/facts` and
`/publication` requests could mix versions during publication. Region summaries
reject `account_id`. Lineage passes through unchanged. A 503 reports that no
publication is available; other upstream failures give a generic error.

Run offline tests from the repository root:

```bash
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=libs/authz:services/mcp-data \
  python -m pytest -q -p no:cacheprovider services/mcp-data/tests
```

Tests exercise the real ASGI MCP endpoint and JWTs, faking only PostgreSQL and
pipeline HTTP transport. To check a running stack, use
`bash scripts/verify/cp4-mcp-data.sh` (`COMPOSE` follows the other CP scripts).
Host requirements: Docker and jq. Tokens are minted inside `mcp-data`; only safe
PASS/FAIL labels leave the verifier. SQL comparisons choose accounts dynamically.
The INSERT enforcement probe always rolls back, even if enforcement regresses.
Nothing persists to the databases. The LiteLLM check runs
inside `agent-api` with its own key and the real `libs/mcpgw` client when both
services are running; otherwise an explicit SKIP is printed.
