from hashlib import sha256

from psycopg import errors
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool


def create_pool(settings):
    return AsyncConnectionPool(
        open=False, min_size=1, max_size=4, timeout=5,
        kwargs=dict(host="postgres", dbname="capstone", user="agent_app",
                    password=settings.app_db_password.get_secret_value(),
                    row_factory=dict_row, connect_timeout=5,
                    options="-c statement_timeout=5000"),
    )


def request_id(key: str) -> str:
    # Stable numeric suffix outside CP2's R-100001..R-100300 seed range.
    number = int.from_bytes(sha256(key.encode()).digest()[:12], "big")
    return f"R-{number + 10_000_000}"


async def submit(pool, account_id, requested_vnd, reason, key):
    async with pool.connection() as conn:
        try:
            cursor = await conn.execute(
                """INSERT INTO erp.credit_requests
                   (id, account_id, requested_vnd, reason, status, idempotency_key)
                   VALUES (%s, %s, %s, %s, 'submitted', %s)
                   ON CONFLICT (idempotency_key) DO NOTHING
                   RETURNING id, status""",
                (request_id(key), account_id, requested_vnd, reason, key),
            )
        except errors.ForeignKeyViolation:
            raise ValueError("Tài khoản không tồn tại") from None
        row = await cursor.fetchone()
        created = row is not None
        if not created:
            # A new statement sees the competing commit under READ COMMITTED.
            # agent_app has SELECT/INSERT only, so a replay never updates ERP.
            cursor = await conn.execute(
                """SELECT id, status, account_id, requested_vnd, reason
                   FROM erp.credit_requests WHERE idempotency_key = %s""", (key,),
            )
            row = await cursor.fetchone()
            if not row:
                raise ValueError("Không còn yêu cầu tương ứng, hãy kiểm tra lại tài khoản")
            if (row["account_id"], row["requested_vnd"], row["reason"]) != (
                account_id, requested_vnd, reason
            ):
                raise ValueError("Khóa đã dùng cho yêu cầu khác")
        return {"request_id": row["id"], "status": row["status"],
                "created": created, "idempotent_replay": not created}
