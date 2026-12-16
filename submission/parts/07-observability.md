## 7. Quan sát

### SLO (`infra/prometheus/slo.yaml`)
| Luật | Điều kiện | `for` | Chống báo sai khi nhàn rỗi |
|---|---|---|---|
| `ChatAvailabilityLow` | tỷ lệ chat thành công 1h < 99% | 2 phút | chỉ khi có ≥ 10 lượt chat trong 1h |
| `ChatLatencyP95High` | p95 độ trễ `/chat` > 20 s (5 phút) | 2 phút | chỉ khi có ≥ 5 lượt chat trong 5 phút |
| `PipelineStalled` | bước `bronze` không có lần `ok` nào trong 15 phút | 1 phút | `or vector(0)` để vẫn báo khi chưa có số liệu |
| `PipelineErrors` | có bước pipeline `failed` hoặc `error` trong 10 phút (gồm contract 422) | 0 | — |
| `ScrapeDown` | `up == 0` | 1 phút | — |

Có 4 recording rule (`day28:chats:total_1h`, `day28:chat_availability:ratio_1h`, `day28:chats:total_5m`, `day28:chat_latency_p95:5m`); tất cả 9 luật `health=ok` (`promtool` hợp lệ).

### Cảnh báo đã thử kích hoạt (2026-12-15)
- **Tắt `sandbox-runner`** (`docker stop`): sau ~100 giây `ScrapeDown{job="sandbox-runner"}` chuyển `firing`; bật lại thì scrape hồi phục. Cùng lúc `ScrapeDown` đang `firing` đúng cho các target chưa chạy (`agent-api`, `mcp-actions`, `mcp-data`, `pipeline`), và `PipelineStalled` firing vì chưa có `pipeline`.
- Lúc nhàn rỗi `ChatAvailabilityLow` và `ChatLatencyP95High` **không** báo (kiểm bởi `scripts/verify/cp6-observability.sh`).
- **Tắt/bật `pipeline`** (kịch bản chuẩn của TEAM.md, 2026-12-16): tắt lúc 23:58:40, `ScrapeDown{job="pipeline"}` chuyển `firing` sau ~78 giây; bật lại lúc 00:00:02, cảnh báo tự tắt sau ~22 giây. Hai cảnh báo còn lại trong lúc thử là đúng thực tế: `ScrapeDown{job="mcp-data"}` (chưa có `mcp-data`) và `PipelineStalled` (không có lần chạy `bronze` CRM nào trong 15 phút vì chưa có Airflow chạy luồng CRM).

- **`ChatAvailabilityLow` đã kích hoạt thật (2026-12-16)**: nhiều lượt chat lỗi lúc 14:55 vì hết ngân sách LiteLLM, tỷ lệ thành công trong 1 giờ còn 82%. Cảnh báo bật đúng.

### Prometheus
**10/10 target `up`** trên máy tích hợp ngày 16/12/2026 (`evidence/cp6-observability.txt`): `agent-api`, `litellm`, `mcp-data`, `mcp-knowledge`, `mcp-actions`, `pipeline`, `research-agent`, `sandbox-runner`, `qdrant`, `prometheus`. `litellm` scrape ở `/metrics/`, `qdrant` scrape bằng bearer file.

### Grafana
Datasource và dashboard `day28` được nạp tự động, dashboard sinh từ `infra/grafana/build_dashboard.py`. **13/13 panel có dữ liệu thật**, mục tiêu là 12.

![Dashboard Grafana, 16/12/2026](../images/grafana-dashboard.png)

### Trace (Langfuse 3.226.0)
- `agent-api` gửi **một trace `agent-chat` cho mỗi lượt chat**, có `sessionId = <user>:<thread>`, span `chat` và một span `tool:<tên>` cho mỗi lần gọi công cụ. Cả 3 lượt `make test` đều kiểm rằng mọi hội thoại có trace.
- LiteLLM gửi trace riêng cho từng lời gọi mô hình, có độ trễ, token và chi phí. Hai loại trace chưa được nối với nhau bằng `traceparent`.
- Khóa và token bị che trước khi gửi trace.

![Trace agent-chat của ca #5 trong Langfuse](../images/langfuse-trace.png)
