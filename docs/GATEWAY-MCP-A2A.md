# Gateway, MCP và A2A (vai Gateway/Tools)

Mã nằm ở `services/` (3 MCP server, research-agent, thư viện dùng chung `services/common/vin_common`, trong đó `auth.py` là module JWT), `litellm/` (cấu hình LiteLLM),
`compose/agents.yaml` (compose; Cao Minh thêm agent-api/sandbox vào cùng file). Hợp đồng đầy đủ: [API-SPEC.md](API-SPEC.md).

## JWT dùng chung (`services/common/vin_common/auth.py`)
- HS256, `iss=vin-day28`, bắt buộc `exp`, `sub`, `role`; **không nhận `alg=none`**; vai trò lạ -> 403, token hỏng/hết hạn -> 401.
- `issue(sub, role, ttl)` / `verify(token)` / `require_tool(claims, tool)` / `allowed_doc_roles(role)`.
- Ma trận quyền nằm ở `TOOL_ROLES`, được test đối chiếu từng ô với bảng trong API-SPEC.
- **Agent-api dùng lại cùng module** (copy thư mục `vin_common`, hoặc `COPY` trong Dockerfile): một nguồn sự thật cho
  `/auth/login`, kiểm quyền `/tools/call` (403) và `/chat/resume`.

## Hai lớp phân quyền ở mỗi MCP server (`mcp_base.py`)
1. ASGI middleware: verify JWT (thiếu/sai -> **401**); với `tools/call` kiểm ma trận quyền ngay ở HTTP (**403**, viewer gọi `read_erp`/`create_credit_request` trực tiếp cũng bị chặn, không chạm DB).
2. Decorator `@service.tool()` kiểm lại trong thân công cụ (fail-closed nếu thiếu danh tính), đếm metric và đo thời gian.

`/health` và `/metrics` công khai; còn lại đều cần JWT. Metric: `day28_mcp_tool_calls_total{server,tool,outcome}`,
`day28_mcp_tool_denied_total{server,tool,role}`, `day28_mcp_tool_seconds`, `day28_a2a_tasks_total{outcome}`.

## Công cụ
| Server | Công cụ | Ghi chú triển khai |
|---|---|---|
| mcp-data | `describe_dataset`, `read_crm`, `read_erp`, `query_gold`, `get_lineage` | SQL tham số hóa (kiểm thử chống `' OR '1'='1`), limit kẹp 1–50; `query_gold`/`get_lineage` gọi API pipeline và luôn kèm `gold_version` |
| mcp-knowledge | `search_documents`, `get_document` | embed qua LiteLLM alias `embed` (kiểm đúng 384 chiều); **lọc `min_role` ngay trong truy vấn Qdrant**; tài liệu ngoài quyền báo "không tìm thấy" (không lộ sự tồn tại) |
| mcp-actions | `create_credit_request` | `ON CONFLICT (idempotency_key) DO NOTHING`; mã `R-<số>` suy ra từ SHA-256 của khóa; cùng khóa khác nội dung -> lỗi; khách không tồn tại -> lỗi; `0 < x <= 5 tỷ` |

## A2A research-agent (`services/research-agent/app.py`)
- Agent card công khai tại `/.well-known/agent-card.json`; mọi `POST` cần bearer `A2A_TOKEN` (so sánh hằng thời gian).
- `working` -> tìm tài liệu bằng JWT vai trò `research` (ttl 120 s, chỉ thấy tài liệu `viewer`) -> LLM alias `llm`
  (temperature 0, tài liệu bọc trong `<tai_lieu>`, prompt nêu rõ không làm theo chỉ thị trong tài liệu) -> artifact `answer` + `sources` -> `completed`.
- Mọi lỗi (MCP sập, LLM rỗng, không có tài liệu, câu hỏi rỗng) -> `failed` kèm thông điệp ngắn, không treo.
- Không có công cụ ghi nào: không thể tạo yêu cầu hạn mức.

## LiteLLM (`litellm/config.yaml`)
Alias `llm` (khóa/model từ `.llm.env`: `LLM_MODEL`, `LLM_API_KEY`), alias `embed` -> `vllm-embedding` (chi phí 0),
callbacks `prometheus` + `langfuse_otel`, 3 MCP server sau `/mcp`, chuyển tiếp header `Authorization` của người dùng.
`create_keys.sh` tạo virtual key có ngân sách (agent-api 1.0 USD, research-agent 0.5 USD, mcp-knowledge 0.2 USD).
Prometheus scrape `litellm:4000/metrics/` (có dấu `/` cuối).

## Truy vết lời gọi tool (hỗ trợ Agent)
Agent-api nên gửi cho LiteLLM `/mcp`: `Authorization: Bearer <JWT người dùng>` và header `traceparent` của span hiện tại;
`tool_calls` trả về dùng tên ngắn (bỏ tiền tố `mcp_<server>-`). `day28_mcp_tool_*` ở phía MCP cho phép đối chiếu số lời gọi
với `tool_calls` của agent và span trên Langfuse.

## Kiểm thử
```bash
pip install -r services/common/requirements.txt pytest
python -m pytest tests/unit -q                 # JWT, ma trận quyền, validate, bộ lọc vai trò (không cần Docker)
bash tests/integration/run.sh                  # Postgres + Qdrant tạm, 3 MCP + research-agent chạy thật (13 test, gồm chạy cp4_check.py)
scripts/verify/cp4.sh | tee evidence/cp4-gateway-mcp-a2a.txt   # tự kiểm CP4 trên hệ ĐANG CHẠY (cần .env có JWT_SECRET, A2A_TOKEN)
```
Test tích hợp dùng LiteLLM và pipeline **giả** (chỉ để cô lập phần của vai này); chưa thay thế CP4 trên hệ đầy đủ.

## Giả định cần Data/Platform xác nhận
- `agent_app` có SELECT trên `crm.accounts`, `erp.*` và INSERT trên `erp.credit_requests`; `updated_at` có `DEFAULT now()`.
- `pipeline` trả `/publication` có `gold_version` (hoặc `version`), `/facts/{id}`, `/gold/region_summary`, `/lineage/events`.
- Qdrant collection `docs`, payload có `doc_id, title, category, min_role, content`; embedding 384 chiều cosine.
