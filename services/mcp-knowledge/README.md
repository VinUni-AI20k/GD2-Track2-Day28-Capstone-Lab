# mcp-knowledge

CP4 · Cổng 28113. Tìm tài liệu bằng embedding và lọc quyền ngay trong truy vấn Qdrant.

Xem [đặc tả API](../../docs/API-SPEC.md) và [tiêu chí nghiệm thu](../../guides/PHASES.md).

## Chạy với dữ liệu CP3

Chạy lệnh sau tại thư mục gốc bằng PowerShell khi Qdrant và LiteLLM đã sẵn sàng,
`litellm-init` đã tạo virtual key và DAG tài liệu đã nạp collection `docs`.

```powershell
docker compose --profile '*' up -d --build --no-deps --wait mcp-knowledge
curl.exe -fsS http://127.0.0.1:28113/health
Get-Content -Raw -Encoding UTF8 tests/cp4/verify_knowledge_live.py | docker compose --profile '*' exec -T mcp-knowledge python -
```

## Giao diện

MCP Streamable HTTP dùng `/mcp` trên `http://mcp-knowledge:8000` trong Docker
hoặc `http://127.0.0.1:28113` từ máy cá nhân. Gửi JWT người dùng trong
`Authorization: Bearer <token>`. Chỉ `/health` công khai.

| Công cụ | Tham số | Kết quả |
|---|---|---|
| `search_documents` | `query`, `top_k` từ 1 đến 20 (mặc định 4), `category` tùy chọn | `documents` chứa payload của từng tài liệu và điểm `score` |
| `get_document` | `doc_id` chính xác | Payload gồm mã, tiêu đề, nhóm, nội dung, quyền tối thiểu và phiên bản |

Service dùng `KNOWLEDGE_LLM_KEY` với alias `embed` để lấy vector 384 chiều.
Cả hai công cụ gắn điều kiện `min_role` vào truy vấn Qdrant. Nếu tài liệu
không tồn tại hoặc nằm ngoài phạm vi đọc, công cụ trả cùng một thông báo.
Vai trò research chỉ xem được tài liệu cấp viewer.

Script kiểm thử gọi thẳng MCP bằng JWT ngắn hạn, so sánh với tài liệu mẫu
lấy từ Qdrant cho từng cấp và kiểm tra tìm kiếm chính sách tín dụng.
Kiểm thử qua gateway và Agent API thuộc các bước tích hợp sau.
