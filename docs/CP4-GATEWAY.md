# CP4.7 · LiteLLM MCP

LiteLLM chạy trên cổng 28108 của máy và tại `http://litellm:4000` trong Docker.
Agent API chạy trong Docker cần đặt `LITELLM_URL=http://litellm:4000`.
Mỗi phiên gọi `/mcp` dùng virtual key của service trong Authorization,
JWT riêng cho mỗi server trong `x-mcp-<server>-authorization` và traceparent.
Client chỉ lưu mô tả tool theo vai trò trong 300 giây.

| Alias | Server | Agent API | Research Agent |
|---|---|---|---|
| mcp_data | mcp-data:8000 | 5 tool | Không |
| mcp_knowledge | mcp-knowledge:8000 | 2 tool | 2 tool |
| mcp_actions | mcp-actions:8000 | 1 tool | Không |

## Chạy lại từ thư mục gốc

Máy mới chạy `make up` từ WSL. Nếu LiteLLM đã chạy từ trước khi thay đổi
config, cần nạp lại cấu hình và chạy lại job cấp quyền một lần.

```powershell
docker compose --profile '*' restart litellm
docker compose --profile '*' up --wait --no-recreate --no-deps -d litellm
docker compose --profile '*' build litellm-init
docker compose --profile '*' run --rm --no-deps litellm-init
```

Sau khi CP3 đã công bố dữ liệu và nạp tài liệu, kiểm tra từ PowerShell.

```powershell
uv pip install -r requirements-cp45.txt -r services/mcp-data/requirements.txt
python -m tests.cp4.verify_gateway
python -m pytest tests/cp4 -q
```

Test dùng TestClient cho Agent API và LiteLLM cùng các MCP server đang chạy.
Không ghi ERP. Endpoint `POST /tools/call` nhận `{"tool":"read_crm","args":{"limit":1}}`
và JWT đăng nhập. Endpoint này từ chối thao tác ghi trực tiếp. Luồng ghi đã duyệt
sẽ do CP5 gọi riêng. Với Research Agent, khởi tạo Gateway bằng RESEARCH_LLM_KEY
và `servers=("mcp_knowledge",)`.
