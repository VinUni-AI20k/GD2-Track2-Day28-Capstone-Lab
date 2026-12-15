"""mcp-actions: hành động ghi duy nhất của hệ thống (tạo yêu cầu nâng hạn mức), idempotent."""
from __future__ import annotations

from typing import Any

import hashlib

import psycopg

from vin_common.db import connect, jsonable
from vin_common.mcp_base import McpService

service = McpService("mcp-actions", "Hành động ghi có kiểm soát vào ERP. Chỉ gọi sau khi người có quyền đã duyệt.")

MAX_REQUEST_VND = 5_000_000_000


def request_id_for(idempotency_key: str) -> str:
    """Mã yêu cầu xác định theo khóa: cùng khóa -> cùng mã `R-<số>`."""
    digest = hashlib.sha256(idempotency_key.encode()).hexdigest()
    return f"R-{int(digest[:12], 16) % 10**10}"


def validate(account_id: str, requested_vnd: int, reason: str, idempotency_key: str) -> None:
    if not account_id or not account_id.strip():
        raise ValueError("account_id không được rỗng")
    if isinstance(requested_vnd, bool) or not isinstance(requested_vnd, int):
        raise ValueError("requested_vnd phải là số nguyên (VND)")
    if not 0 < requested_vnd <= MAX_REQUEST_VND:
        raise ValueError(f"requested_vnd phải trong khoảng (0, {MAX_REQUEST_VND:,}]")
    if not 1 <= len(reason.strip()) <= 500:
        raise ValueError("reason phải dài 1-500 ký tự")
    if not 8 <= len(idempotency_key) <= 80:
        raise ValueError("idempotency_key phải dài 8-80 ký tự")


@service.tool("Tạo yêu cầu nâng hạn mức tín dụng (trạng thái 'submitted', chờ duyệt) trong ERP. CHỈ gọi sau khi "
              "người dùng có quyền đã xác nhận. Tham số: account_id (khách phải tồn tại), requested_vnd (số nguyên "
              "VND, 0 < x <= 5.000.000.000), reason (1-500 ký tự), idempotency_key (8-80 ký tự; gọi lại cùng khóa "
              "trả lại đúng yêu cầu cũ, không tạo thêm). Trả về {request_id, status, created, idempotent_replay}. "
              "Vai trò: analyst, admin; viewer bị từ chối.")
async def create_credit_request(account_id: str, requested_vnd: int, reason: str, idempotency_key: str) -> dict[str, Any]:
    validate(account_id, requested_vnd, reason, idempotency_key)
    reason = reason.strip()
    request_id = request_id_for(idempotency_key)
    async with await connect() as conn:
        cur = await conn.execute("SELECT 1 FROM crm.accounts WHERE id = %s", [account_id])
        if await cur.fetchone() is None:
            raise ValueError(f"tài khoản '{account_id}' không tồn tại")
        try:
            cur = await conn.execute(
                "INSERT INTO erp.credit_requests (id, account_id, requested_vnd, reason, status, idempotency_key) "
                "VALUES (%s, %s, %s, %s, 'submitted', %s) "
                "ON CONFLICT (idempotency_key) DO NOTHING RETURNING id, status",
                [request_id, account_id, requested_vnd, reason, idempotency_key],
            )
            row = await cur.fetchone()
        except psycopg.errors.UniqueViolation as exc:  # trùng id nhưng khác khóa: gần như không xảy ra
            raise ValueError("xung đột mã yêu cầu, hãy dùng idempotency_key khác") from exc
        if row is not None:
            await conn.commit()
            return {"request_id": row["id"], "status": row["status"], "created": True, "idempotent_replay": False}
        cur = await conn.execute(
            "SELECT id, account_id, requested_vnd, status FROM erp.credit_requests WHERE idempotency_key = %s",
            [idempotency_key],
        )
        old = jsonable(await cur.fetchone())
    if (old["account_id"], old["requested_vnd"]) != (account_id, requested_vnd):
        raise ValueError("idempotency_key đã được dùng cho một yêu cầu khác (khác tài khoản hoặc số tiền)")
    return {"request_id": old["id"], "status": old["status"], "created": False, "idempotent_replay": True}


app = service.build_app()
