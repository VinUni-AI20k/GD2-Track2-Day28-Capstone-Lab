## 7. Quan sát

### SLO (`infra/prometheus/slo.yaml`)
| Luật | Điều kiện | `for` | Chống báo sai khi nhàn rỗi |
|---|---|---|---|
| `ChatAvailabilityLow` | tỷ lệ chat thành công 1h < 99% | 2 phút | chỉ khi có ≥ 10 lượt chat trong 1h |
| `ChatLatencyP95High` | p95 độ trễ `/chat` > 20 s (5 phút) | 2 phút | chỉ khi có ≥ 5 lượt chat trong 5 phút |
| `PipelineStalled` | bước `bronze` không có lần `ok` nào trong 15 phút | 1 phút | `or vector(0)` để vẫn báo khi chưa có số liệu |
| `PipelineErrors` | có bước pipeline `failed` (contract 422) hoặc `error` (lỗi khác) trong 10 phút | 0 | — |
| `ScrapeDown` | `up == 0` | 1 phút | — |

Có 4 recording rule (`day28:chats:total_1h`, `day28:chat_availability:ratio_1h`, `day28:chats:total_5m`, `day28:chat_latency_p95:5m`); tất cả 9 luật `health=ok` (`promtool` hợp lệ).

### Cảnh báo đã thử kích hoạt (2026-12-15)
- **Tắt `sandbox-runner`** (`docker stop`): sau ~100 giây `ScrapeDown{job="sandbox-runner"}` chuyển `firing`; bật lại thì scrape hồi phục. Cùng lúc `ScrapeDown` đang `firing` đúng cho các target chưa chạy (`agent-api`, `mcp-actions`, `mcp-data`, `pipeline`), và `PipelineStalled` firing vì chưa có `pipeline`.
- Lúc nhàn rỗi `ChatAvailabilityLow` và `ChatLatencyP95High` **không** báo (kiểm bởi `scripts/verify/cp6-observability.sh`).
- **Tắt/bật `pipeline`** (kịch bản chuẩn của TEAM.md, 2026-12-16): tắt lúc 23:58:40, `ScrapeDown{job="pipeline"}` chuyển `firing` sau ~78 giây; bật lại lúc 00:00:02, cảnh báo tự tắt sau ~22 giây. Hai cảnh báo còn lại trong lúc thử là đúng thực tế: `ScrapeDown{job="mcp-data"}` (chưa có `mcp-data`) và `PipelineStalled` (không có lần chạy `bronze` CRM nào trong 15 phút vì chưa có Airflow chạy luồng CRM).
- **Quan sát thật (2026-12-16):** ngay sau các lượt chạy lỗi (credit LLM hết, bước `bronze` lỗi khi chưa có CDC), `PipelineErrors` và `ChatAvailabilityLow` chuyển `firing` **đúng**: tỷ lệ chat thành công 1 giờ đo được 93,2% (< 99%) và có 5 lỗi pipeline trong 10 phút. Hai cảnh báo này chỉ tắt khi lỗi trôi ra khỏi cửa sổ, nên tiêu chí "không báo sai khi nhàn rỗi" chỉ kiểm sau khi hệ thống yên ổn đủ lâu.
- **Trên máy tích hợp (2026-12-16):** `ChatAvailabilityLow` cũng bật đúng sau khi `agent-api` hết ngân sách LiteLLM lúc 14:55 (tỷ lệ thành công trong 1 giờ còn 82%), rồi tự tắt lúc 15:46 khi các lỗi đã qua mốc 1 giờ.

### Prometheus
10 target đã cấu hình. Đo 2026-12-16: **10/10 `up`**. `mcp-data` là bản của Trung Anh trên `main`, cổng trong container 8000; `pipeline` scrape ở cổng 28116. `litellm` scrape `/metrics/` (299 dòng `litellm_*`), `qdrant` scrape bằng bearer file.

### Grafana
- Datasource Prometheus và dashboard `day28` nạp tự động (provisioning, không thao tác tay). Dashboard **13 panel**, sinh từ `infra/grafana/build_dashboard.py`.
- Đo 2026-12-16 sau khi pipeline chạy đủ luồng CRM (2507 sự kiện CDC, Gold version 0) và có lưu lượng chat: **13/13 panel có dữ liệu** (yêu cầu ≥ 12). Nhiều panel tính theo 5 phút gần nhất, nên cần có lượt chat ngay trước khi đo: một lần đo trên máy tích hợp sau nửa giờ không có chat chỉ được 9/13.

![Dashboard Grafana trên máy tích hợp, 16/12/2026](../images/grafana-dashboard.png)

### Trace (Langfuse 3.226.0)
- `agent-api` (Hoàng, module `tracing.py`) tạo một trace `agent-chat` mỗi lượt chat, có `user_id` và `session_id = <user>:<thread>`, kèm span `chat` và `tool:<tên công cụ>`. Kiểm chứng: lượt chat thử có `sessionId = viewer:trace-check-...`; `cp6-observability` đếm **10 trace** có `sessionId` đúng dạng và **9 tên span khác nhau** theo công cụ.
- LiteLLM vẫn gửi trace `litellm-acompletion` riêng cho từng lần gọi `llm` (độ trễ, chi phí, token). Hai loại trace chưa được nối với nhau bằng `traceparent`.
- Bộ test chung (`tests/runner`) có thêm hai kiểm tra: mỗi lượt chat đều có trace `agent-chat`, và log `agent-api` không lộ bí mật; cả hai đạt.

![Trace agent-chat của ca #5 trong Langfuse](../images/langfuse-trace.png)

### Kết quả `cp6-observability`

Đạt **0 lỗi trên cả hai máy**, gồm 10/10 target, không báo sai khi nhàn rỗi, `ScrapeDown` của `pipeline` bật rồi tắt đúng, 13/13 panel có dữ liệu, trace có `sessionId` và span công cụ.

| Máy | Thời điểm | Trace có `sessionId` | Tên span khác nhau | Bằng chứng |
|---|---|---|---|---|
| Anh Tú | 16/12/2026 15:13 | 11 | 11 | `evidence/cp6-observability-anh-tu.txt` |
| Tích hợp (Hoàng) | 16/12/2026 15:49 | 9 | 11 | `evidence/cp6-observability.txt` |
