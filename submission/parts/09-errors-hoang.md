## 9. Lỗi thật đã gặp và cách sửa (phần agent, phân quyền, an toàn · Hoàng)

| # | Triệu chứng | Nguyên nhân gốc | Cách sửa |
|---|---|---|---|
| 1 | `/chat` trả 500 với mọi vai trò | Hàm bọc công cụ MCP chưa có docstring khi `@tool` chạy; gán `__doc__` sau đó là quá muộn | Dùng `StructuredTool` với mô tả truyền trực tiếp |
| 2 | Công cụ MCP chạy nhưng không nhận tham số | `**kwargs` tạo ra schema chỉ có một trường `kwargs`, nên `account_id` bị bỏ | Viết `args_schema` riêng cho từng công cụ theo API-SPEC |
| 3 | `mcp-actions` không khởi động khi cài mới thư viện | `mcp>=1.6.0` cài bản 2.x, bản này bỏ `mcp.server.fastmcp` | Ghim phiên bản chính xác cho cả 4 service |
| 4 | `mcp-actions` trả 421 khi được gọi bằng tên service, trong khi gọi qua `localhost` vẫn được | FastMCP mặc định chỉ nhận header `Host` là localhost để chống DNS rebinding | Khai báo `mcp-actions:28114` trong `allowed_hosts`, vẫn giữ cơ chế bảo vệ |
| 5 | Gọi MCP qua LiteLLM hỏng ở cả `agent-api` và `research-agent` | Cùng một đoạn mã bị chép ở hai nơi và sai giống nhau: thiếu `Accept`, sai tên header, thiếu tiền tố công cụ, đọc SSE như JSON | Gom vào thư viện `libs/mcpgw`, có unit test |
| 6 | MCP từ chối quyền nhưng backend coi là thành công | MCP trả HTTP 200 kèm `isError: true` khi công cụ lỗi | Kiểm `isError`, đổi thành 403 hoặc 400 |
| 7 | `agent-api` sẽ không tạo được bảng checkpoint (phát hiện khi đọc mã, chưa để xảy ra) | `setup()` dùng `CREATE INDEX CONCURRENTLY`, không chạy được trong transaction | Bật `autocommit` cho connection pool |
| 8 | Trace có thêm các span của FastAPI và `agent-chat` không còn là gốc | Langfuse dùng chung `TracerProvider` toàn cục với FastAPI | Dùng `TracerProvider` riêng cho Langfuse |
| 9 | `make up` trên Windows: Postgres không có bảng nào, log báo `bash\r: No such file or directory`; `minio-init` cũng lỗi | 62 file trong thư mục làm việc còn xuống dòng CRLF, dù `.gitattributes` quy định LF | Chuyển các file về LF, xóa volume Postgres để script init chạy lại |
| 10 | `langfuse-worker` chạy bình thường nhưng luôn `unhealthy`, `make up` hết giờ chờ | Worker chỉ nghe trên IP của container, còn healthcheck gọi `127.0.0.1` | Đặt `HOSTNAME: 0.0.0.0`; hiện mới sửa trong `compose.local.yaml` của máy Hoàng, đã đề nghị đưa vào `compose/obs.yaml` |
| 11 | Script `cp4-mcp-actions` báo rớt dù ERP ghi đúng 1 dòng; đồng thời phép so "cùng mã" đạt giả vì so `null` với `null` | Script đọc `structuredContent`, trong khi công cụ trả kết quả ở `content[0].text` | Đọc đúng trường và bắt buộc mã không rỗng |
