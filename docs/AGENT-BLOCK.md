# Khối Agent (theo vai Agent trong `TEAM.md`)

Tài liệu mô tả các thành phần thuộc vai **Agent** (`TEAM.md`: *Agent API, bộ nhớ, duyệt người, idempotency, prompt, sandbox-runner*) và cách tích hợp vào hệ thống chung của nhóm.

## Cấu trúc mã nguồn

- `services/shared/auth.py`: JWT HS256 (`iss="vin-day28"`, chặn `alg=none`), ma trận phân quyền `TOOL_ROLES`, so sánh hằng thời gian cho bearer token nội bộ, và `redact_secrets()` che khóa/token trong log & trace.
- `services/sandbox-runner/`:
  - `app.py`: FastAPI + Docker SDK (`POST /run`, `GET /probe`, `GET /health`, `GET /metrics`).
  - Container tạm mỗi lần chạy: image cố định `python:3.12-slim`, `network_mode=none`, `read_only=True`, `cap_drop=["ALL"]`, `no-new-privileges:true`, `user=65534:65534`, giới hạn `pids`/`mem`/`cpu`, tmpfs `/tmp` `noexec`, timeout 10s, luôn xóa container trong `finally`.
  - Tự nhận diện gVisor `runsc` trên Linux; tự fallback sang `runc` cứng hóa trên Windows/macOS.
- `services/agent-api/`:
  - `app.py`: FastAPI (`GET /health`, `GET /metrics`, `POST /auth/login`, `POST /chat`, `POST /chat/resume`, `GET /threads/{id}`, `POST /tools/call`, `GET /sandbox/probe`).
  - `agent_runtime.py`: LangGraph agent (`create_agent` / `create_react_agent`), Postgres checkpointer (`PostgresSaver` trên DB `agent` — restart vẫn nhớ hội thoại), W3C `traceparent` + Langfuse trace (`agent-chat`, `session_id=<user>:<thread>`), cơ chế nhắc tổng hợp 1 lần nếu mô hình trả nội dung rỗng.
  - `tools.py`: 10 công cụ chuẩn theo `docs/API-SPEC.md`:
    - Công cụ vượt quyền vai trò được thay bằng wrapper từ chối an toàn (`TỪ CHỐI: ...`) và tăng `day28_agent_tool_denied_total{tool,role}`.
    - `create_credit_request` kiểm tra tham số trước khi `interrupt()`, sau khi duyệt mới tính `idempotency_key` ổn định theo `(thread_key, account_id, requested_vnd, reason)` rồi gọi `mcp-actions`.
  - `mcp_client.py`: Gọi Streamable HTTP MCP qua LiteLLM `/mcp`, chuyển tiếp JWT người dùng (`Authorization`, `x-mcp-*-authorization`) và cache `tools/list` theo vai trò (TTL 5 phút).
  - `prompts.py`: System prompt tiếng Việt chuẩn hóa (bắt buộc nêu `gold_version`, trích `[DOC-...]`, chống prompt injection, không lộ bí mật, buộc gọi lại `create_credit_request` khi gửi trùng để đảm bảo idempotency).
- `docker-compose.agent.yml`: Định nghĩa 2 service `agent-api` (port `127.0.0.1:28101`, RAM 512 MiB) và `sandbox-runner` (nội bộ `sandbox-net`, RAM 384 MiB).

## Tích hợp với các vai khác

1. **Với Platform**: Gộp `docker-compose.agent.yml` bằng `docker compose -f docker-compose.yml -f docker-compose.agent.yml up -d` (hoặc copy 2 service vào `docker-compose.yml` chính).
2. **Với Data**: Đảm bảo Postgres có DB `agent` và role `agent_state` với mật khẩu `AGENT_DB_PASSWORD`.
3. **Với Gateway/Tools**:
   - LiteLLM mở `/mcp` và alias `llm`, cấp virtual key đặt vào `AGENT_LITELLM_API_KEY`.
   - `research-agent` dùng chung `A2A_TOKEN`.
   - 3 MCP server có thể tái sử dụng trực tiếp `services/shared/auth.py` để verify JWT lớp 2.
4. **Với Observability**:
   - Prometheus scrape `agent-api:8000/metrics` và `sandbox-runner:8000/metrics`.
   - Truyền `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST` vào `agent-api`.
