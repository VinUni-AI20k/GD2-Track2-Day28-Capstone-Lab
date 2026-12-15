## 8. Chi phí LLM

Chi phí do LiteLLM ghi theo từng virtual key (nguồn: `/key/list`, đo 2026-12-15). Mô hình `llm` = `openrouter/anthropic/claude-haiku-4.5`; `embed` chạy cục bộ nên chi phí 0.

| Virtual key | Ngân sách | Đã chi (USD) |
|---|---|---|
| agent-api | 1,0 | 0,001128 |
| research-agent | 0,5 | 0 |
| pipeline | 0,5 | 0 |
| mcp-knowledge | 0,5 | 0 |

- Phần chi tiêu lớn nhất đến từ các lần kiểm `cp1-core` và `cp4-knowledge` (mỗi lần 1 câu chat ngắn, ≈ 0,0004–0,0009 USD).
- **Con số này chưa phải chi phí cả quá trình**: chưa gồm `make test` 3 lần (Hoàng) và các lần chạy `agent-api`/`research-agent` thật. Con số cuối cùng sẽ cập nhật sau CP7 bằng `/key/list` và đối chiếu với trang usage của OpenRouter.
- Ngân sách mỗi key được LiteLLM thực thi (`max_budget`); vượt ngân sách trả lỗi thay vì chi tiếp.
