## 7. Quan sát

### SLO (`infra/prometheus/slo.yaml`)
| Luật | Điều kiện | `for` | Chống báo sai khi nhàn rỗi |
|---|---|---|---|
| `ChatAvailabilityLow` | tỷ lệ chat thành công 1h < 99% | 2 phút | chỉ khi có ≥ 10 lượt chat trong 1h |
| `ChatLatencyP95High` | p95 độ trễ `/chat` > 20 s (5 phút) | 2 phút | chỉ khi có ≥ 5 lượt chat trong 5 phút |
| `PipelineStalled` | bước `bronze` không có lần `ok` nào trong 15 phút | 1 phút | `or vector(0)` để vẫn báo khi chưa có số liệu |
| `PipelineErrors` | có bước pipeline `failed` trong 10 phút (gồm contract 422) | 0 | — |
| `ScrapeDown` | `up == 0` | 1 phút | — |

Có 4 recording rule (`day28:chats:total_1h`, `day28:chat_availability:ratio_1h`, `day28:chats:total_5m`, `day28:chat_latency_p95:5m`); tất cả 9 luật `health=ok` (`promtool` hợp lệ).

### Cảnh báo đã thử kích hoạt (2026-12-15)
- **Tắt `sandbox-runner`** (`docker stop`): sau ~100 giây `ScrapeDown{job="sandbox-runner"}` chuyển `firing`; bật lại thì scrape hồi phục. Cùng lúc `ScrapeDown` đang `firing` đúng cho các target chưa chạy (`agent-api`, `mcp-actions`, `mcp-data`, `pipeline`), và `PipelineStalled` firing vì chưa có `pipeline`.
- Lúc nhàn rỗi `ChatAvailabilityLow` và `ChatLatencyP95High` **không** báo (kiểm bởi `scripts/verify/cp6-observability.sh`).
- **Tắt/bật `pipeline`** (kịch bản chuẩn của TEAM.md, 2026-12-16): tắt lúc 23:58:40, `ScrapeDown{job="pipeline"}` chuyển `firing` sau ~78 giây; bật lại lúc 00:00:02, cảnh báo tự tắt sau ~22 giây. Hai cảnh báo còn lại trong lúc thử là đúng thực tế: `ScrapeDown{job="mcp-data"}` (chưa có `mcp-data`) và `PipelineStalled` (không có lần chạy `bronze` CRM nào trong 15 phút vì chưa có Airflow chạy luồng CRM).

### Prometheus
10 target đã cấu hình. Tại thời điểm đo **8/10 `up`**; 2 target còn lại là `mcp-data` và `pipeline` (Trung Anh, chưa có trên `main`). `litellm` scrape `/metrics/` (299 dòng `litellm_*`), `qdrant` scrape bằng bearer file.

### Grafana
- Datasource Prometheus và dashboard `day28` nạp tự động (provisioning, không thao tác tay). Dashboard **13 panel**, sinh từ `infra/grafana/build_dashboard.py`.
- Có dữ liệu thật ở 5/13 panel (target up, trạng thái target, gọi tool theo tên, chi phí LLM, token vào/ra). 8 panel còn lại (Gold, chat theo kết quả, p95, tool bị từ chối, CDC, bước pipeline, sandbox/A2A) cần metrics của `agent-api` và pipeline; sẽ có dữ liệu khi stack đủ. Mục tiêu "≥ 12 panel có dữ liệu" **chưa đạt** ở thời điểm này.

### Trace (Langfuse 3.226.0)
- LiteLLM gửi trace `litellm-acompletion` mỗi lần gọi `llm` (có độ trễ, chi phí, token): kiểm chứng tăng từ 17 → 21 → 24 → 28 trace trong các lần chạy `cp4-knowledge`.
- - **Chưa đạt:** trace theo `sessionId = <user>:<thread>`. `agent-api` hiện không truyền `session_id` sang LiteLLM (thư viện `langfuse` được khai báo trong `pyproject.toml` nhưng không dùng), nên 52 trace hiện có đều không có `sessionId`. Đã thử từ phía hạ tầng: gửi `metadata: {session_id, trace_user_id, trace_name}` trong yêu cầu chat tới LiteLLM thì Langfuse ghi đúng `sessionId`, `userId`, tên trace. Cần `agent-api` truyền metadata này (đề xuất cho Hoàng).
- Span công cụ: LiteLLM đã tạo trace riêng cho `call_mcp_tool` và `list_mcp_tools`; gộp chúng vào cùng trace với lượt chat cần `agent-api` truyền thêm mã trace.
