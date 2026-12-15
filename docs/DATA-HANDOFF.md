# Bàn giao Data/Lakehouse — Trần Đình Nhật Minh

Nhánh: `data/handoff`, phát triển trên bản tích hợp `7e9ed1a` của nhóm.
Giữ kiến trúc, DNS, virtual key, định nghĩa chỉ số và point ID của bản tích hợp.
Mã nháp trước tích hợp được giữ trong Git stash `Preserve initial data prototype before integrating origin/main`;
không áp dụng lại nguyên bộ mã đó lên bản hiện tại.

## Thay đổi trong lượt bàn giao

- Đọc/ghi dữ liệu tiếng Việt và bằng chứng bằng UTF-8, JSON dùng LF; chạy được trên Windows.
- 27 kiểm tra CDC và 7 kiểm tra tài liệu. NULL ở cột bắt buộc, ID sai, key idempotency sai độ dài bị chặn.
- Kết quả contract gắn cả version Bronze và version từng bảng Silver. Không dùng lại chứng nhận trước khi Silver thay đổi.
- Không loại trùng ID tài liệu trước contract. Snapshot rỗng giữ schema và bị contract từ chối bằng 422.
- Revision tài liệu đã có trong Bronze không bị append lần nữa khi khôi phục bản cũ.
- Embedding được ghép theo index, kiểm đủ 384 giá trị hữu hạn và đủ số kết quả.
- Lineage ghi tên dataset đầu vào/đầu ra, version Delta, rowCount mỗi bảng và metadata facet.
- Có test dữ liệu trong image của nhóm, kiểm Gold độc lập, kiểm semantic và sửa/xóa tài liệu qua MCP/Qdrant.

## Cách chạy và kiểm tra

Sau khi checkout nhánh/merge, từ gốc repo:

```bash
make up
docker compose up -d pipeline airflow scheduler mcp-data mcp-knowledge mcp-actions
make test-data
make verify-cp2
make verify-cp3
```

`make up` hiện vẫn khởi động CP1–CP2 theo script của Đức Minh; lệnh thứ hai bật phần CP3/MCP.
Sau khi thay Python trong `services/`, dùng `docker compose restart pipeline mcp-data mcp-knowledge mcp-actions`
để nạp mã mới vì các service không bật autoreload. Chỉ cần build lại khi đổi image/dependency.

Trên PowerShell không có Make, dùng `python scripts/lab.py up`, `python scripts/check_data_units.py`,
`python scripts/lab.py verify-cp2`, `python scripts/check_data.py --run`, `python scripts/check_data_handoff.py`.
Các lệnh kiểm data không gọi chat LLM trả phí; embedding nội bộ vẫn đi qua virtual key `embed`.

Wrappers cho Makefile tổng: `scripts/verify/cp2.sh`, `scripts/verify/cp3.sh`.
Chạy kiểm dữ liệu khi nhóm không cùng chỉnh nguồn/tài liệu: test CP3 sửa hạn mức rồi trả lại,
test tài liệu tạo fixture tạm rồi khôi phục chính xác bytes nguồn và trạng thái pause của DAG tài liệu.

## Hợp đồng cho Vinh và Cao Minh

| Hạng mục | Quy ước của bản tích hợp |
|---|---|
| Pipeline | `http://pipeline:8000`, bearer `PIPELINE_TOKEN`; host `127.0.0.1:28116` |
| Facts | `GET /facts/{account_id}` → object; 404 nếu không có trong Gold đã công bố |
| Chỉ số | `confirmed_orders`, `confirmed_total_vnd`, `open_requests`; tiền integer VND |
| Doanh thu | Chỉ đơn `confirmed` và `paid`, mỗi đơn một lần; yêu cầu mở chỉ `submitted` |
| Phiên bản | `gold_version` trong facts là version `gold/account_facts` trong manifest đã công bố |
| Vùng | `GET /gold/region_summary` → `{gold_version, rows}`; mỗi dòng có `region`, `accounts`, `confirmed_orders`, `confirmed_total_vnd` |
| Lineage | `GET /lineage/events?limit=20` → mảng event, mới nhất trước; giới hạn 100 |
| Qdrant | Collection `docs`, Cosine/384; payload có `doc_id/title/category/min_role/content` |
| Point ID | Integer từ 14 ký tự hex đầu SHA-256 của doc ID; giữ nguyên quy ước của nhóm |
| Docs source | `.work/data/documents.json`, UTF-8; seed tạo 43 tài liệu |
| PostgreSQL | MCP dùng `agent_app`; SELECT nguồn/serving, chỉ INSERT `erp.credit_requests` trong nhóm quyền ghi |

SQL đối chiếu cho test case 2 (chạy trên DuckDB views Silver):

```sql
SELECT a.id AS account_id,
       (SELECT count(*) FROM orders o
        WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) AS confirmed_orders,
       (SELECT coalesce(sum(o.amount_vnd),0) FROM orders o
        WHERE o.account_id=a.id AND o.status IN ('confirmed','paid')) AS confirmed_total_vnd,
       (SELECT count(*) FROM credit_requests r
        WHERE r.account_id=a.id AND r.status='submitted') AS open_requests
FROM accounts a;
```

`check_data_handoff.py` đối chiếu **toàn bộ** facts với SQL này, tổng vùng bằng cộng độc lập
trong Python và snapshot serving trong Postgres. Không lấy số tiền trả lời agent làm expected.

## Review MCP của Nhật Minh

Phạm vi: `services/mcp_server.py`, `services/auth.py`, SQL grant và endpoint Gold.

- `read_crm`, `read_erp` gọi `allow()` trước query. Điều kiện/limit dùng tham số SQL.
- Tên bảng ERP được giới hạn bởi `Literal['orders','credit_requests']` qua schema MCP.
- MCP data không đăng ký hành động ghi. Role DB không có UPDATE/DELETE nguồn.
- `query_gold` và `get_lineage` dùng service token đến pipeline; số liệu pin version theo manifest.
- `search_documents` và `get_document` đều gắn filter Qdrant theo vai trò trước khi lấy payload.
- Research chỉ thấy tài liệu viewer trong bản hiện tại, không đọc CRM/ERP.
- JWT kiểm HS256 cố định, issuer, thời hạn và các claim bắt buộc; role lạ bị từ chối.

Giới hạn review: chưa có agent-api nên chưa chứng minh kiểm quyền ở backend, bảo vệ thread/HITL
hay prompt injection end-to-end. Khi không truyền account ID, `query_gold(account_facts)` hiện trả
manifest; nếu agent cần bảng xếp hạng nhiều khách thì Vinh/Cao Minh cần chốt thêm hành vi tool.
Không coi bằng chứng MCP là hoàn tất toàn bộ CP4/CP5.

## Demo và việc ghép vào báo cáo nhóm

1. Chọn khách từ CRM đang có; ghi hạn mức và `gold_version` ban đầu.
2. Đổi hạn mức trong trần, chờ DAG mỗi phút; facts và serving phải đổi, version tăng.
3. Trình diễn câu hỏi chính sách với nguồn tài liệu, hoặc phép thử contract nếu cần.
4. Cao Minh/Vinh tiếp tục phần hỏi agent, đề xuất, duyệt và trace theo cùng khách.

`submission/DATA_REPORT.md` là phần Nhật Minh gửi Đức Minh ghép vào mục 5, 9, 10 và 11.
Đức Minh review các thay đổi Makefile; Vinh review hợp đồng API/contract và phần common embedding.
PR dự thảo nằm ở `submission/DATA_PR.md`. Chưa push hoặc tạo PR trên GitHub trong lượt này.
