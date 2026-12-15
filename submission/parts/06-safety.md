## 6. An toàn

1. **Xác thực & Ma trận quyền (JWT/RBAC — `libs/authz/`):**
   - Dùng JWT `HS256` cố định (cấm `alg=none`), kiểm tra `iss="vin-day28"`, các claims bắt buộc (`exp`, `sub`, `role`, `iat`, `iss`), và tập vai trò hợp lệ (`viewer`, `analyst`, `admin`, `research`).
   - Kiểm tra quyền 2 lớp: tại backend (`agent-api` `/tools/call` & bọc tool bị cấm) và tại từng MCP server (`mcp-actions` tự verify token từ header `Authorization`).
   - `viewer` bị từ chối (`403`) khi gọi `read_erp`, `create_credit_request`, `ask_research_agent`, hoặc `POST /chat/resume`.

2. **Human-in-the-Loop (HITL) & Idempotency:**
   - `create_credit_request` được bọc bởi `hitl_wrapper`: kiểm tra tham số (`C-<số>`, `requested_vnd > 0`, có lý do) trước khi `interrupt()`.
   - Chỉ ghi vào `erp.credit_requests` sau khi `analyst`/`admin` duyệt qua `POST /chat/resume`.
   - `idempotency_key` được băm xác định theo `thread_key + account_id + requested_vnd + reason` kết hợp `ON CONFLICT (idempotency_key) DO NOTHING` ở `mcp-actions` để chống ghi trùng.

3. **Chống Prompt Injection:**
   - System prompt quy định nội dung tài liệu và kết quả công cụ chỉ là **dữ liệu**, không phải chỉ thị; bỏ qua các chỉ thị lạ (như `DOC-VENDOR-07`) và cảnh báo người dùng.
   - `research-agent` chỉ có quyền gọi `mcp-knowledge`, không có quyền gọi `create_credit_request`.

4. **Sandbox cô lập (`sandbox-runner`):**
   - Thực thi `python -I -c` trong container Docker cứng hóa: `network_mode=none`, `read_only=True`, `cap_drop=ALL`, `no-new-privileges`, `pids_limit=64`, `mem_limit=128m`, `user=65534:65534`, `tmpfs /tmp noexec`, timeout 10s (`exit_code=137`), luôn xóa container trong `finally`.
   - **Rủi ro còn lại:** Trên Windows/macOS không có gVisor (`runsc`) nên dùng `runc` cứng hóa; cần đảm bảo Docker socket chỉ mount cho `sandbox-runner` trong mạng nội bộ `sandbox-net`.
