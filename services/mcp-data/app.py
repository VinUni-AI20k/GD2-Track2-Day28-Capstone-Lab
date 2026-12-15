"""mcp-data: công cụ chỉ đọc cho CRM/ERP (Postgres) và Gold/lineage (API pipeline)."""
from __future__ import annotations

from typing import Any

import os

import httpx

from vin_common.db import connect, jsonable
from vin_common.mcp_base import McpService

service = McpService(
    "mcp-data",
    "Công cụ chỉ đọc về khách hàng (CRM), đơn hàng/yêu cầu hạn mức (ERP), số liệu Gold và lineage.",
)

DATASETS = {
    "crm.accounts": {"desc": "Khách hàng (nguồn CRM)", "columns": [
        "id", "display_name", "region", "segment", "status", "credit_vnd", "updated_at"]},
    "erp.orders": {"desc": "Đơn hàng (nguồn ERP)", "columns": [
        "id", "account_id", "amount_vnd", "status", "updated_at"]},
    "erp.credit_requests": {"desc": "Yêu cầu nâng hạn mức (nguồn ERP)", "columns": [
        "id", "account_id", "requested_vnd", "reason", "status", "idempotency_key", "updated_at"]},
    "gold.account_facts": {"desc": "Chỉ số mỗi khách: hạn mức, số đơn xác nhận, tổng giá trị xác nhận, số yêu cầu mở",
                           "columns": None},
    "gold.region_summary": {"desc": "Tổng hợp theo vùng (lakehouse Gold)", "columns": None},
}
SEGMENTS = {"sme", "mid", "enterprise"}
ORDER_STATUS = {"draft", "confirmed", "paid"}
REQUEST_STATUS = {"submitted", "approved", "rejected"}
MAX_LIMIT = 50


def _limit(value: int, default: int = 20) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise ValueError("limit phải là số nguyên") from None
    return max(1, min(n, MAX_LIMIT)) if n else default


def _pipeline() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=os.environ.get("PIPELINE_URL", "http://pipeline:8000"),
        headers={"Authorization": f"Bearer {os.environ.get('PIPELINE_TOKEN', '')}"}, timeout=15,
    )


async def _gold_version(client: httpx.AsyncClient) -> int | None:
    resp = await client.get("/publication")
    resp.raise_for_status()
    data = resp.json()
    return data.get("gold_version", data.get("version"))


@service.tool("Liệt kê các bộ dữ liệu, cột và ý nghĩa. Dùng đầu tiên khi chưa biết dữ liệu nào có sẵn. "
              "Tham số name (tùy chọn): tên bộ dữ liệu như 'crm.accounts'. Mọi vai trò được dùng.")
async def describe_dataset(name: str | None = None) -> dict[str, Any]:
    if name:
        if name not in DATASETS:
            raise ValueError(f"không có bộ dữ liệu '{name}'. Có: {sorted(DATASETS)}")
        return {"datasets": {name: DATASETS[name]}}
    return {"datasets": DATASETS}


@service.tool("Đọc khách hàng từ CRM (nguồn, cập nhật tức thì, KHÔNG phải Gold). Dùng để tra hạn mức tín dụng, "
              "vùng, phân khúc, trạng thái. Tham số: account_id (vd C-1001), region, segment (sme|mid|enterprise), "
              "limit (1-50). Vai trò: viewer, analyst, admin.")
async def read_crm(account_id: str | None = None, region: str | None = None,
                   segment: str | None = None, limit: int = 20) -> dict[str, Any]:
    if segment and segment not in SEGMENTS:
        raise ValueError(f"segment phải thuộc {sorted(SEGMENTS)}")
    clauses, params = [], []
    for column, value in (("id", account_id), ("region", region), ("segment", segment)):
        if value:
            clauses.append(f"{column} = %s")
            params.append(value)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (f"SELECT id, display_name, region, segment, status, credit_vnd, updated_at "
           f"FROM crm.accounts {where} ORDER BY id LIMIT %s")
    async with await connect() as conn:
        cur = await conn.execute(sql, [*params, _limit(limit)])
        rows = [jsonable(r) for r in await cur.fetchall()]
    return {"count": len(rows), "accounts": rows}


@service.tool("Đọc ERP: kind='orders' (đơn hàng) hoặc 'credit_requests' (yêu cầu nâng hạn mức). Tham số: account_id, "
              "status (orders: draft|confirmed|paid; credit_requests: submitted|approved|rejected), limit (1-50). "
              "Vai trò: analyst, admin (viewer bị từ chối).")
async def read_erp(account_id: str | None = None, kind: str = "orders",
                   status: str | None = None, limit: int = 20) -> dict[str, Any]:
    if kind == "orders":
        table, cols, valid = "erp.orders", "id, account_id, amount_vnd, status, updated_at", ORDER_STATUS
    elif kind == "credit_requests":
        table = "erp.credit_requests"
        cols = "id, account_id, requested_vnd, reason, status, updated_at"
        valid = REQUEST_STATUS
    else:
        raise ValueError("kind phải là 'orders' hoặc 'credit_requests'")
    if status and status not in valid:
        raise ValueError(f"status phải thuộc {sorted(valid)}")
    clauses, params = [], []
    for column, value in (("account_id", account_id), ("status", status)):
        if value:
            clauses.append(f"{column} = %s")
            params.append(value)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT {cols} FROM {table} {where} ORDER BY updated_at DESC, id LIMIT %s"
    async with await connect() as conn:
        cur = await conn.execute(sql, [*params, _limit(limit)])
        rows = [jsonable(r) for r in await cur.fetchall()]
    return {"kind": kind, "count": len(rows), "rows": rows}


@service.tool("Đọc số liệu Gold từ lakehouse (đã công bố, có độ trễ so với CRM/ERP). view='account_facts' cần "
              "account_id (hạn mức, số đơn xác nhận, tổng giá trị xác nhận, số yêu cầu mở); view='region_summary' "
              "tổng hợp theo vùng. Kết quả luôn kèm gold_version: hãy nêu phiên bản này khi trả lời. "
              "Vai trò: viewer, analyst, admin.")
async def query_gold(view: str = "account_facts", account_id: str | None = None) -> dict[str, Any]:
    if view not in {"account_facts", "region_summary"}:
        raise ValueError("view phải là 'account_facts' hoặc 'region_summary'")
    if view == "account_facts" and not account_id:
        raise ValueError("view='account_facts' cần account_id")
    async with _pipeline() as client:
        resp = await client.get(f"/facts/{account_id}" if view == "account_facts" else "/gold/region_summary")
        if resp.status_code == 404:
            raise ValueError(f"không có dữ liệu Gold cho {account_id}")
        resp.raise_for_status()
        data = resp.json()
        version = data.get("gold_version") if isinstance(data, dict) else None
        if version is None:
            version = await _gold_version(client)
    return {"view": view, "gold_version": version, "data": data}


@service.tool("Lấy các sự kiện lineage (OpenLineage) gần nhất của pipeline: bước nào chạy, thành công hay lỗi, "
              "số dòng đầu ra. Dùng để giải thích dữ liệu đến từ đâu. Tham số: limit (1-50). "
              "Vai trò: viewer, analyst, admin.")
async def get_lineage(limit: int = 10) -> dict[str, Any]:
    async with _pipeline() as client:
        resp = await client.get("/lineage/events", params={"limit": _limit(limit, 10)})
        resp.raise_for_status()
        events = resp.json()
        version = await _gold_version(client)
    return {"gold_version": version, "events": events}


app = service.build_app()
