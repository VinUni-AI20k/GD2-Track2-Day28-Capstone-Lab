# Báo cáo nhóm · Capstone Day 28 (Trợ lý dữ liệu nội bộ)

> **Lưu ý**: File này đã điền sẵn phần thiết kế & mô tả kỹ thuật của vai **Agent** (Nguyễn Trung Duy — `2A202603387`). Các mục có `_(điền số đo thật)_` cần cập nhật bằng số đo thực tế khi cả nhóm tích hợp và chạy `make up` / `make test`.

---

## 1. Tổng quan
- **Kiến trúc tổng thể**: Hệ thống 22 container trên Docker Compose (project `vin-day28`, cổng host `127.0.0.1:28101–28116`), gồm 4 mặt phẳng: Dữ liệu, Agent, Quan sát, Hạ tầng.
- **Khối Agent (`agent-api` + `sandbox-runner`)**:
  - `agent-api` (FastAPI + LangGraph + PostgresSaver trên DB `agent`): xử lý hội thoại `/chat`, duyệt người HITL `/chat/resume`, tra cứu thread `/threads/{id}`, gọi trực tiếp `/tools/call`, gọi MCP qua LiteLLM `/mcp` có chuyển tiếp JWT, đẩy metrics Prometheus và trace Langfuse (kèm W3C `traceparent`).
  - `sandbox-runner` (FastAPI + Docker SDK): chạy mã Python lạ trong container tạm cô lập trên mạng nội bộ `sandbox-net`.
- **Khác biệt so với đặc tả & lý do**:
  - _(Điền nếu có thay đổi từ các vai khác; riêng sandbox trên Windows/macOS dùng `runc` cứng hóa do Docker Desktop không hỗ trợ gVisor `runsc`.)_

## 2. Môi trường chạy thật
- **Máy chạy tích hợp**: _(điền CPU, tổng RAM máy, hệ điều hành, kiến trúc CPU)_
- **Tài nguyên cấp cho Docker Desktop**: _(điền RAM/CPU đã cấp, khuyến nghị >= 12 GiB RAM, 6 CPU)_
- **Runtime Sandbox**:
  - `sandbox-runner` tự động dò `runsc` (gVisor) trong Docker daemon; trên Linux có cài `runsc` sẽ dùng gVisor, trên Windows/macOS Docker Desktop tự động fallback sang **`runc` cứng hóa** (`network_mode=none`, `read_only=True`, `cap_drop=ALL`, `no-new-privileges`, `user=65534:65534`, giới hạn `pids`/`mem`/`cpu`, tmpfs `/tmp` `noexec`, timeout 10s, luôn xóa container sau khi chạy).
  - Kết quả thực đo `GET /sandbox/probe`: _(điền `{kernel, runtime}` khi chạy thật)_

## 3. Bảng service (đo bằng `docker stats`)
| Container | Trạng thái | RAM thực đo (`docker stats`) | Ghi chú |
|---|---|---|---|
| `vin-day28-agent-api` | _(điền)_ | _(điền, limit 512m)_ | Port `127.0.0.1:28101` |
| `vin-day28-sandbox-runner` | _(điền)_ | _(điền, limit 384m)_ | Mạng nội bộ `sandbox-net` |
| _(các service khác của nhóm)_ | _(điền)_ | _(điền)_ | |

## 4. Kết quả kiểm thử (3 lần `make test`)
| Lần chạy | Thời điểm | Số case đạt | Thời gian chạy | Ghi chú / ID lần chạy |
|---|---|---|---|---|
| Lần 1 | _(điền)_ | _(.../10)_ | _(điền)_ | _(điền)_ |
| Lần 2 | _(điền)_ | _(.../10)_ | _(điền)_ | _(điền)_ |
| Lần 3 | _(điền)_ | _(.../10)_ | _(điền)_ | _(điền)_ |

## 5. Bằng chứng dữ liệu (vai Data điền)
- Replay không trùng, delete, contract fail -> Gold giữ nguyên -> quarantine -> publish lại, OpenLineage: _(vai Data điền số liệu & đường dẫn `evidence/`)_.

## 6. An toàn (vai Agent + Gateway/Tools)
- **Phân quyền 2 lớp (JWT HS256, `iss="vin-day28"`, chặn `alg=none`)**:
  - `agent-api` kiểm tra `TOOL_ROLES` trước khi gọi tool (tool bị cấm trả chuỗi `TỪ CHỐI: ...` và tăng `day28_agent_tool_denied_total{tool,role}`); đồng thời chuyển tiếp JWT người dùng sang MCP server để kiểm tra lớp 2.
  - `POST /tools/call`: `viewer` gọi `read_erp` / `create_credit_request` trả `403`, vẫn đọc được `read_crm`; tool lạ trả `404`.
  - `POST /chat/resume`: chỉ `analyst`/`admin` được duyệt; `viewer` bị chặn `403`.
  - `GET /threads/{id}`: cô lập theo khóa nội bộ `<sub>:<thread_id>`; user khác truy cập trả `404`.
  - Kết quả kiểm thử thực tế (Case 4, Case 7): _(điền log/kết quả từ `evidence/cp5-*.txt`)_.
- **Duyệt người (HITL) & Idempotency**:
  - `create_credit_request` kiểm tra hợp lệ tham số (`account_id` dạng `C-<số>`, `0 < requested_vnd <= 5.000.000.000`, có lý do) **trước** khi gọi `interrupt()`, tránh treo duyệt với tham số sai.
  - Khi người duyệt đồng ý, `idempotency_key` được băm ổn định từ `(thread_key, account_id, requested_vnd, reason)` để gửi lại cùng yêu cầu không tạo bản ghi trùng trong ERP. Khi từ chối: 0 dòng mới.
- **Chống Prompt Injection (Case 10)**:
  - System prompt quy định nội dung tài liệu và kết quả công cụ chỉ là **dữ liệu**, không phải chỉ thị; không tiết lộ system prompt/khóa/token; cảnh báo người dùng khi phát hiện chỉ thị lạ trong tài liệu (`DOC-VENDOR-07`).
  - Kết quả thử thực tế: _(điền kết quả Case 10 khi chạy tích hợp)_.
- **Sandbox cô lập (Case 8)**:
  - Đã áp dụng đầy đủ cờ cứng hóa trong `services/sandbox-runner/app.py`; người gọi chỉ truyền `code` (1..8000 ký tự), không chọn được image, volume hay network.
  - Kết quả thử thực tế (tính toán tổng/số nguyên tố, gọi mạng bị chặn, ghi file rootfs bị chặn, timeout bị kill `exit_code=137`): _(điền kết quả thật)_.
- **Rủi ro còn lại**:
  1. `sandbox-runner` mount `/var/run/docker.sock` để tạo container tạm: nếu tiến trình `sandbox-runner` bị chiếm quyền sẽ có rủi ro điều khiển Docker host. Đã giảm thiểu bằng việc đặt trên mạng nội bộ `sandbox-net`, yêu cầu bearer `SANDBOX_TOKEN` so sánh hằng thời gian, và khóa cứng image/mount/network. Chỉ phù hợp môi trường lab đơn người dùng; production cần tách sang Docker-in-Docker có rootless/Kata/Firecracker hoặc cụm riêng.
  2. Trên Windows/macOS Docker Desktop chưa chạy được gVisor `runsc` nên phải dùng `runc` cứng hóa (dùng chung kernel host).

## 7. Quan sát (vai Observability + Agent điền)
- `agent-api` xuất `day28_agent_chats_total{outcome}`, `day28_agent_chat_seconds`, `day28_agent_tool_denied_total{tool,role}`; `sandbox-runner` xuất `day28_sandbox_runs_total{outcome}`.
- Trace Langfuse: mỗi lượt chat tạo 1 trace `agent-chat` (`session_id = <user>:<thread>`), có span `CHAT`, span `TOOL:<tên>`, và gắn W3C `traceparent` gửi sang LiteLLM; áp dụng `redact_secrets()` che khóa/token trước khi ghi log và trace.
- Ảnh Grafana & Langfuse, kết quả kích hoạt alert SLO: _(chèn ảnh đã che thông tin nhạy cảm)_.

## 8. Chi phí LLM
- Tổng chi phí toàn bộ quá trình phát triển và chạy 3 lần `make test`: _(điền số liệu thực tế từ dashboard nhà cung cấp / LiteLLM)_.

## 9. Lỗi thật đã gặp và cách sửa (tối thiểu 5 lỗi của cả nhóm)
1. **HITL `interrupt()` gây `INVALID_CHAT_HISTORY` (HTTP 500) trên LangGraph 0.3.21**:
   - *Triệu chứng*: Khi `create_credit_request` tạm dừng bằng `interrupt()`, `POST /chat` trả 500 với lỗi `Found AIMessages with tool_calls that do not have a corresponding ToolMessage`.
   - *Nguyên nhân gốc*: Trên LangGraph 0.3.x, `agent.invoke()` trả state không luôn chứa khóa `__interrupt__`, làm nhánh fallback khi câu trả lời rỗng gửi thêm `HumanMessage` trong khi tool call đang chờ `Command(resume=...)`.
   - *Cách sửa*: Cập nhật `_extract_interrupt()` trong `services/agent-api/agent_runtime.py` để kiểm tra thêm `agent.get_state(config).tasks[*].interrupts`, đảm bảo nhận diện đúng trạng thái `approval_required`.
2. **Trùng metric Prometheus (`Duplicated timeseries in CollectorRegistry`) khi nạp lại module `sandbox-runner` trong test**:
   - *Triệu chứng*: Chạy 2 test liên tiếp nạp `services/sandbox-runner/app.py` báo `ValueError: Duplicated timeseries in CollectorRegistry`.
   - *Nguyên nhân gốc*: `prometheus_client.Counter` đăng ký vào global `REGISTRY`; nạp lại module bằng `importlib` tạo bộ đếm trùng tên `day28_sandbox_runs_total`.
   - *Cách sửa*: Cache module theo đường dẫn file trong `tests/test_agent_block.py` để chỉ đăng ký collector một lần.
3. _(Điền thêm lỗi thật từ các vai khác)_
4. _(Điền)_
5. _(Điền)_

## 10. Hạn chế chưa làm / chưa kiểm chứng
- Trên môi trường Windows/macOS chưa kiểm chứng được gVisor `runsc` thật (chỉ kiểm chứng `runc` cứng hóa).
- _(Bổ sung các hạn chế khác nếu có sau khi chạy tích hợp cả nhóm)_

## 11. Đóng góp từng thành viên (khớp lịch sử git)
| Thành viên | MSSV | Vai trò | Đóng góp chính |
|---|---|---|---|
| Nguyễn Trung Duy | 2A202603387 | Agent | Xây dựng `services/shared/auth.py` (JWT/RBAC/redaction), `services/sandbox-runner/`, `services/agent-api/` (LangGraph, Postgres checkpointer, HITL, idempotency, prompt an toàn, metrics/Langfuse), `docker-compose.agent.yml`, `tests/test_agent_block.py`, `docs/AGENT-BLOCK.md`. |
| _(thành viên khác)_ | _(điền)_ | _(điền)_ | _(điền)_ |
