## 8. Chi phí LLM

Chi phí do LiteLLM ghi theo từng virtual key (nguồn: `/key/list`, đo 2026-12-15). Mô hình `llm` = `openrouter/anthropic/claude-haiku-4.5`; `embed` chạy cục bộ nên chi phí 0.

| Virtual key | Ngân sách | Đã chi (USD) |
|---|---|---|
| agent-api | 1,0 | 0,045157 |
| research-agent | 0,5 | 0 |
| pipeline | 0,5 | 0 |
| mcp-knowledge | 0,5 | 0 |

- Tổng chi tiêu ghi nhận qua LiteLLM đến thời điểm đo: **0,045 USD** (toàn bộ ở key `agent-api`), gồm các lần kiểm `cp1-core`, `cp4-knowledge` và các lượt test chạy qua `agent-api`.
- **Con số này chưa phải chi phí cả quá trình**: chưa gồm `make test` 3 lần (Hoàng) và các lần chạy `agent-api`/`research-agent` thật. Con số cuối cùng sẽ cập nhật sau CP7 bằng `/key/list` và đối chiếu với trang usage của OpenRouter.
- Ngân sách mỗi key được LiteLLM thực thi (`max_budget`); vượt ngân sách trả lỗi thay vì chi tiếp.
