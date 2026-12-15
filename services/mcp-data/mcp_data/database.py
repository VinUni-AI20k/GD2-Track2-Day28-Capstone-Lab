from psycopg import sql
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .config import Settings


def create_pool(settings: Settings):
    return AsyncConnectionPool(
        open=False, min_size=1, max_size=4, timeout=5,
        kwargs=dict(host=settings.pg_host, dbname="capstone", user="agent_app",
                    password=settings.app_db_password.get_secret_value(),
                    row_factory=dict_row, autocommit=True, connect_timeout=5,
                    options="-c default_transaction_read_only=on -c statement_timeout=5000"),
    )


# Only fixed projections are exposed. Never return idempotency keys.
QUERIES = {
    "accounts": "SELECT id, display_name, region, segment, status, credit_vnd, updated_at FROM crm.accounts",
    "orders": "SELECT id, account_id, amount_vnd, status, updated_at FROM erp.orders",
    "credit_requests": "SELECT id, account_id, requested_vnd, reason, status, updated_at FROM erp.credit_requests",
}


async def select_rows(pool, dataset, limit, **filters):
    values = {key: value for key, value in filters.items() if value is not None}
    query = sql.SQL(QUERIES[dataset])
    if values:
        conditions = [sql.SQL("{} = %s").format(sql.Identifier(key)) for key in values]
        query += sql.SQL(" WHERE ") + sql.SQL(" AND ").join(conditions)
    query += sql.SQL(" ORDER BY id LIMIT %s")
    async with pool.connection() as conn:
        cursor = await conn.execute(query, [*values.values(), limit])
        return {"rows": await cursor.fetchall()}
