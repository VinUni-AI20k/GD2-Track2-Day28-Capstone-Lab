import datetime as dt
import decimal
import os

import psycopg
from psycopg.rows import dict_row


def dsn() -> str:
    value = os.environ.get("DATABASE_URL")
    if not value:
        raise RuntimeError("DATABASE_URL chưa được cấu hình")
    return value


def connect():
    """Kết nối bất đồng bộ tới db `capstone` bằng vai trò tối thiểu quyền của service."""
    return psycopg.AsyncConnection.connect(dsn(), row_factory=dict_row, connect_timeout=5)


def jsonable(row: dict) -> dict:
    out = {}
    for key, value in row.items():
        if isinstance(value, (dt.datetime, dt.date)):
            value = value.isoformat()
        elif isinstance(value, decimal.Decimal):
            value = int(value) if value == value.to_integral_value() else float(value)
        out[key] = value
    return out
