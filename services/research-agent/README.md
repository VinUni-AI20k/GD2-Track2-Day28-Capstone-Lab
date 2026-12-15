# research-agent

CP4 · Cổng 28111. Tiếp nhận tác vụ A2A, tra cứu chính sách và trả lời bằng tiếng Việt kèm nguồn.

Xem [đặc tả API](../../docs/API-SPEC.md) và [tiêu chí nghiệm thu](../../guides/PHASES.md).

## Luồng xử lý

Agent API nhận `ask_research_agent` qua `POST /tools/call` cho analyst và admin.
Tham số là `{"question":"Trần hạn mức tín dụng theo phân khúc là bao nhiêu?"}`.
Khi chạy Agent API trong Docker, đặt `RESEARCH_URL=http://research-agent:8000/`.

Research Agent dùng A2A SDK 0.3.26. Card công khai nằm tại
`http://127.0.0.1:28111/.well-known/agent-card.json`. URL trong card dùng DNS
Docker. Mọi JSON-RPC POST cần Bearer A2A_TOKEN.

1. Khi nhận `message/send`, tác vụ chuyển sang working.
2. JWT research có hạn 120 giây. RESEARCH_LLM_KEY chỉ truy cập MCP Knowledge
   qua LiteLLM. Tìm tối đa 4 tài liệu thuộc phạm vi viewer.
3. Gọi alias llm với nhiệt độ 0. Nếu thiếu trích dẫn hoặc có mã ngoài kết quả
   tìm kiếm, tác vụ chuyển sang failed. Mã trích dẫn hợp lệ chưa bảo đảm nội
   dung trả lời chính xác nên vẫn cần đối chiếu số liệu khi nghiệm thu.
4. Tác vụ completed có hai artifact answer và sources. Dùng `tasks/get` với
   id của tác vụ để tra cứu. Task store trong RAM được xóa khi restart.

## Kiểm tra từ PowerShell

Chạy tại thư mục gốc khi nền CP3 đã nạp tài liệu và CP4.7 đã cấp quyền gateway.
Kiểm tra live dùng một lượt gọi mô hình và có thể phát sinh phí.

```powershell
docker compose --profile '*' up --build -d --wait --no-deps research-agent
python -m tests.cp4.verify_a2a
```

Kiểm tra offline dùng `python -m pytest tests/cp4/test_research.py -q`.
Xem [kết quả live](../../evidence/cp4-a2a.txt).
