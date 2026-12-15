# Tích hợp agent-api với Gateway (dành cho người viết agent-api)

Module: [services/gateway_client.py](../services/gateway_client.py). Kiểm thử: `tests/gateway/` (`bash tests/gateway/run.sh`).
Module chạy được ngay trong image `services` (đã có `mcp`, `httpx`, `langchain`); import: `from gateway_client import ...`.

## Luồng trong mỗi request `/chat`
```python
claims = identity(request.headers.get("authorization"))          # services/auth.py: 401/403
session = GatewaySession(user_jwt=token, sub=claims["sub"], role=claims["role"])
tools = await session.langchain_tools(write_handler=hitl_create_credit_request)
tools += [run_python_tool, ask_research_langchain_tool]          # tool phía agent (xem dưới)
# ... agent.invoke(...)
return {"tool_calls": dedupe(session.called), "denied_tools": dedupe(session.denied), ...}
```
- Tool lấy qua LiteLLM `/mcp/` (cache theo vai trò 5 phút), **tên ngắn** (`read_crm`, không phải `data-read_crm`).
- Tool bị cấm theo vai trò **vẫn hiện cho mô hình** nhưng trả `TỪ CHỐI: ...`, ghi vào `session.denied`, tăng metric
  `day28_agent_tool_denied_total{tool,role}` (**đã định nghĩa trong module, đừng khai báo lại** kẻo trùng tên metric).
- Cần biến môi trường: `AGENT_LLM_KEY` (virtual key LiteLLM), `JWT_SECRET`, `APPROVAL_SECRET`, `A2A_TOKEN`; tùy chọn
  `LITELLM_MCP_URL` (mặc định `http://litellm:4000/mcp/`), `RESEARCH_AGENT_URL` (mặc định `http://research-agent:8000`).

## Duyệt người (create_credit_request)
`create_credit_request` của mcp-actions **bắt buộc** có `approval` = HMAC theo `(sub người duyệt, account_id, requested_vnd, reason, idempotency_key)`.
Mô hình không bao giờ thấy tham số này (đã bị gỡ khỏi schema; nếu tự điền cũng bị bỏ).
```python
async def hitl_create_credit_request(args):                       # write_handler
    err = validate_credit_args(args)                              # sai -> trả chuỗi lỗi, KHÔNG interrupt
    if err: return err
    decision = interrupt({"action": "create_credit_request", **args, "message": "..."})   # LangGraph
    if not decision["approved"]: return "Người duyệt đã từ chối"
    key = idempotency_key(thread_key, args["account_id"], args["requested_vnd"], args["reason"])
    return await session.create_credit_request(args["account_id"], args["requested_vnd"], args["reason"], key)
```
- `sub` ký là `sub` của JWT trong session: ở `/chat/resume` hãy dựng session bằng JWT của **người duyệt** (analyst/admin) để chữ ký khớp token MCP.
- `idempotency_key` ổn định theo **ý định** (thread, khách, số tiền, lý do): gửi lại cùng yêu cầu -> cùng khóa -> mcp-actions trả `idempotent_replay`, không tạo dòng mới.
- Viewer không thể ghi: bị chặn ở `/chat/resume` (403, việc của agent-api), ở `session.call` (TỪ CHỐI) và ở mcp-actions.

## research-agent (A2A)
`ask_research_tool(session, question)` kiểm vai trò (analyst/admin), gọi `ask_research_agent` (A2A `message/send`, poll `tasks/get` nếu chưa xong)
và trả JSON `{answer, sources}` hoặc `LỖI research-agent (...)`. Nhớ nêu trong system prompt: câu "nhờ research agent..." **không** được kích hoạt hành động ghi.

## Chưa kiểm chứng
Đường `LiteLLM /mcp` thật chưa chạy với module này (kiểm thử dùng remote giả); header và đường dẫn bắt chước đúng `scripts/check_tools.py`
(đã chạy trên stack thật). Lần đầu ghép, chạy một lượt `/chat` hỏi `read_crm` và đối chiếu `tool_calls`.
