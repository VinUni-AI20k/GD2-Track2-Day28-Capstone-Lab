## 6. An toàn

Cột "Đã kiểm" ghi rõ mức độ:
- **Docker thật**: chạy trên toàn hệ, có file trong `evidence/`.
- **Mô hình thật**: ca chấp nhận chạy trên toàn hệ với Claude Haiku 4.5, đạt cả 3 lượt `make test` (xem mục 4).
- **Cục bộ**: service, Postgres và LiteLLM thật, nhưng mô hình ngôn ngữ là bản giả.

### Ma trận quyền và ghi ERP

| Cơ chế | Đã kiểm |
|---|---|
| **JWT**: HS256 cố định, bắt buộc `iss`, `sub`, `role`, `iat`, `exp`; từ chối `alg=none`, sai chữ ký, hết hạn, vai trò lạ | Unit test; token sai và hết hạn bị 401 trên Docker thật (`cp4-mcp-actions`) |
| **Lớp 1, `agent-api`**: viewer gọi `read_erp`, `create_credit_request`, `ask_research_agent` và duyệt yêu cầu đều bị 403 | Docker thật (`cp5-sandbox`) |
| **Lớp 2, `mcp-actions`** tự kiểm lại JWT: viewer và research bị 403, không ghi dòng nào | Docker thật (`cp4-mcp-actions`) |
| **Chống ghi trùng**: gửi hai lần cùng khóa cho cùng mã `R-342016132916`, ERP có 1 dòng. Cùng khóa nhưng khác số tiền bị từ chối | Docker thật (`cp4-mcp-actions`) |
| **Duyệt trước khi ghi**: `create_credit_request` dừng ở `interrupt()`; mỗi lần duyệt chỉ áp dụng cho một yêu cầu; từ chối thì không ghi | Mô hình thật (ca #4); phần mỗi lần duyệt một yêu cầu: cục bộ |

### Prompt injection và bí mật

| Cơ chế | Đã kiểm |
|---|---|
| Ngoài system prompt, mã chặn tạo yêu cầu cho khách mà người dùng chưa nhắc trong hội thoại. Một mô hình giả cố tình nghe theo DOC-VENDOR-07 vẫn không tạo được yêu cầu | Cục bộ; mô hình thật không làm theo DOC-VENDOR-07 và có cảnh báo người dùng (ca #10) |
| Khóa, token và nguyên văn system prompt bị che trong câu trả lời; khóa và token bị che trong trace và log lỗi của agent | Cục bộ; log `agent-api` sạch trên Docker thật (`cp5-sandbox`) |
| `research-agent` dùng token vai trò `research` sống 120 giây, không có quyền ghi; tác vụ không có `A2A_TOKEN` bị 401 | 401 trên Docker thật; phần còn lại cục bộ |

### Sandbox: đã thử gì, kết quả ra sao

Runtime `runc`, kernel `6.6.87.2-microsoft-standard-WSL2`. Nguồn: `evidence/cp5-sandbox.txt`.

| Thử | Kết quả |
|---|---|
| Xem người dùng đang chạy | UID 65534 |
| Kết nối tới `1.1.1.1:443` | `Network is unreachable` |
| Ghi vào `/etc` | `Read-only file system` |
| Chép một chương trình vào `/tmp` rồi chạy | `Permission denied` |
| Cấp phát 400 MB RAM (giới hạn 128 MB) | Bị dừng, `oom_killed=true` |
| Tạo tiến trình liên tục (giới hạn 64) | Dừng ở 63 tiến trình con |
| `sleep(60)` (giới hạn khoảng 10 giây) | Bị dừng, `exit_code=137` |

Ngoài ra container chạy với `cap_drop=ALL`, `no-new-privileges`, 0,5 CPU, log tối đa 1 MB và luôn bị xóa sau khi chạy.

### Rủi ro còn lại

- **`sandbox-runner` mount `docker.sock`.** Ai chiếm được service này thì điều khiển được Docker của máy chủ. Người gọi không chọn được image, mount hay mạng, và service không mở cổng ra host, nhưng vẫn nằm trong `agents-net` cùng các service khác. Chỉ chấp nhận được cho lab một người dùng.
- **Không có gVisor** trên Windows/macOS: sandbox dùng `runc` cứng hóa, vẫn chung kernel với máy ảo Docker.
- **`POST /tools/call` cho analyst gọi thẳng `create_credit_request`** mà không qua bước duyệt. Endpoint này phục vụ bộ kiểm thử; hội thoại với agent không đi đường này.
- **Người yêu cầu và người duyệt có thể là cùng một tài khoản** analyst. Bước duyệt chống ghi ngoài ý muốn, chưa phải tách nhiệm vụ giữa hai người.
- **Che system prompt chỉ bắt được nguyên văn từng dòng.** Mô hình diễn đạt lại nội dung thì bộ lọc không phát hiện.
- **Chặn theo mã khách không đủ** nếu người dùng đã nhắc đúng mã đó trong cùng hội thoại. Khi ấy còn bước duyệt của người.
