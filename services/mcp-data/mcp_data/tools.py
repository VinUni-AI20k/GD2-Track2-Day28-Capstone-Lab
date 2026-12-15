from typing import Annotated, Any, Literal

from pydantic import Field

from .database import select_rows

Account = Annotated[str, Field(pattern=r"^C-[0-9]+$", max_length=64)]
Limit = Annotated[int, Field(ge=1, le=200)]


def register_tools(server, pool, pipeline):
    @server.tool()
    async def describe_dataset(name: str | None = None) -> dict[str, Any]:
        """Mọi vai trò. Xem số dòng và phiên bản Delta, name là đường dẫn như gold/account_facts."""
        tables = await pipeline.get("/tables")
        if name is not None:
            if name not in tables:
                raise ValueError("Không tìm thấy bảng trong /tables")
            tables = {name: tables[name]}
        return {"tables": tables}

    @server.tool()
    async def read_crm(account_id: Account | None = None,
                       region: Annotated[str, Field(min_length=1, max_length=100)] | None = None,
                       segment: Literal["sme", "mid", "enterprise"] | None = None,
                       limit: Limit = 20) -> dict[str, Any]:
        """Viewer, analyst, admin. Tra khách hàng và hạn mức theo mã C-..., vùng hoặc phân khúc."""
        return await select_rows(pool, "accounts", limit, id=account_id, region=region, segment=segment)

    @server.tool()
    async def read_erp(account_id: Account | None = None,
                       kind: Literal["orders", "credit_requests"] = "orders",
                       status: str | None = None, limit: Limit = 20) -> dict[str, Any]:
        """Analyst, admin. Đọc đơn hàng hoặc yêu cầu tín dụng theo mã khách và trạng thái."""
        statuses = {"orders": {"draft", "confirmed", "paid"},
                    "credit_requests": {"submitted", "approved", "rejected"}}
        if status is not None and status not in statuses[kind]:
            raise ValueError("Trạng thái không hợp lệ cho loại dữ liệu ERP")
        return await select_rows(pool, kind, limit, account_id=account_id, status=status)

    @server.tool()
    async def query_gold(view: Literal["account_facts", "region_summary"],
                         account_id: Account | None = None) -> dict[str, Any]:
        """Viewer, analyst, admin. Doanh thu Gold đã công bố. account_facts cần mã khách, region_summary không nhận mã."""
        if view == "account_facts":
            if not account_id:
                raise ValueError("account_facts cần account_id")
            return await pipeline.get("/facts/" + account_id)
        if account_id:
            raise ValueError("region_summary không nhận account_id")
        return await pipeline.get("/gold/region_summary")

    @server.tool()
    async def get_lineage(limit: Limit = 20) -> dict[str, Any]:
        """Viewer, analyst, admin. Xem 1–200 sự kiện nguồn gốc dữ liệu gần nhất và phiên bản công bố."""
        events = await pipeline.get("/lineage/events", limit=limit)
        publication = await pipeline.get("/publication")
        return {"events": events["events"], "gold_version": publication["gold_version"]}
