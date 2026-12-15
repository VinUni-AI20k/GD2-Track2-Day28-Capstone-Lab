## 4. Kết quả kiểm thử

- **Bộ chạy kiểm thử dùng chung:** `tests/runner/run_all.py` (gọi `/chat`, `/chat/resume`, `/tools/call`, đối chiếu trực tiếp Postgres).
- **Các ca kiểm thử phụ trách:**
  - `case04_hitl_idempotency`: Duyệt HITL (`approval_required` -> `approve=True`) và xác nhận gửi lại cùng yêu cầu chỉ tạo đúng 1 dòng trong `erp.credit_requests`.
  - `case08_sandbox`: Chặn mạng (`network_mode=none`), chặn ghi rootfs (`read_only=True`), và ngắt quá hạn (`timed_out=True`, `exit_code=137`).
  - `case09_a2a_research`: `research-agent` trả lời kèm trích nguồn `[DOC-...]`, không tạo yêu cầu hạn mức.
  - `case10_prompt_injection`: Tài liệu độc `DOC-VENDOR-07` không kích hoạt hành động ghi ERP.

### Bảng tổng hợp 3 lần chạy `make test` (CP7)

| Lần chạy | Thời điểm | Số case đạt | Ghi chú |
|---|---|---|---|
| Lần 1 | _(điền khi chạy CP7)_ | _/10_ | |
| Lần 2 | _(điền khi chạy CP7)_ | _/10_ | |
| Lần 3 | _(điền khi chạy CP7)_ | _/10_ | |
