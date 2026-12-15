# agent-api

CP5 · Cổng 28101. Xác thực, điều phối công cụ, lưu hội thoại và xử lý phê duyệt. Thư mục `routes/` dành cho các endpoint HTTP.

Xem [đặc tả API](../../docs/API-SPEC.md) và [tiêu chí nghiệm thu](../../guides/PHASES.md).

## Chạy CP5 với nền CP1–CP4 đã sẵn sàng

Trong PowerShell, tại thư mục gốc, chạy các lệnh dưới đây. Nếu cổng 28101
đang có tiến trình sử dụng, đặt `$env:AGENT_API_PORT="28121"` trong cùng
terminal trước khi chạy. Từ máy mới, dùng `make up` của nhóm thay cho
`--no-deps` để dựng cả nền.

```powershell
docker compose --profile '*' up --build -d --wait --no-deps sandbox-runner agent-api
docker compose --profile '*' ps agent-api sandbox-runner
```

Mở `/docs` trên cổng đã chọn. Đăng nhập bằng `POST /auth/login` với
analyst hoặc viewer, nhập access_token vào Authorize. Không đưa token vào Git.

| Đường dẫn | Cách sử dụng |
|---|---|
| POST /chat | Gửi `{"message":"Hạn mức tín dụng của C-1002 là bao nhiêu?"}`, dùng lại thread_id trả về khi hỏi tiếp. |
| GET /threads/{id} | Đọc số tin nhắn, checkpoint và 6 tin gần nhất của tài khoản hiện tại. |
| POST /chat/resume | Gửi `{"thread_id":"...","approve":false}` để từ chối. Chỉ gửi true khi thực sự muốn ghi ERP. |
| POST /tools/call | Đối chiếu dữ liệu, gọi Python hoặc A2A. Từ chối tạo yêu cầu tín dụng trực tiếp. |
| GET /sandbox/probe | Xem kernel và runtime thật của một container thử. |
| GET /metrics | Counter theo kết quả, histogram thời gian chat và số lần từ chối. |

Ví dụ đề xuất có đủ thông tin: “Tạo yêu cầu nâng hạn mức 350 triệu VND cho
C-1002, lý do tăng doanh thu”. Kiểm tra kỹ các trường interrupt trước khi duyệt.
Chỉ người sở hữu thread có quyền analyst/admin mới có thể tiếp tục. Yêu cầu
trùng trong cùng hội thoại sử dụng lại khóa ổn định từ mã khách, số tiền và lý do.
Một thread đang chờ duyệt sẽ trả 409 cho câu hỏi mới.

LangGraph lưu hội thoại trong database agent. Khi chạy riêng trên máy host
mà không cấu hình AGENT_DB_HOST, chỉ phần đăng nhập và công cụ CP4 khả dụng.
PostgreSQL của nhóm không công bố cổng, vì vậy nên chạy Agent API trong Docker.
Triển khai lab dùng một worker để tuần tự hóa các lượt cùng thread.

## Kiểm thử

Máy phát triển dùng Python 3.12. Lệnh local thử sandbox và từ chối đề xuất.
Script verify-hitl tạo project Docker tách biệt, cần các image CP4 đã build.
Các lệnh read, memory, other gọi model thật và có thể phát sinh phí.

```powershell
uv pip install -r requirements-cp45.txt
python -m pytest -q tests/cp4 tests/cp5
python -m tests.cp5.verify_chat local
.\tests\cp5\verify-hitl.ps1
python -m tests.cp5.verify_chat read
docker compose --profile '*' restart agent-api
docker compose --profile '*' up --no-recreate --no-deps --wait -d agent-api
python -m tests.cp5.verify_chat memory --thread <thread_id_tu_buoc_read>
python -m tests.cp5.verify_chat other
```

CP6 có thể bật trace agent-chat và các span CHAT/TOOL bằng LANGFUSE_PUBLIC_KEY,
LANGFUSE_SECRET_KEY và LANGFUSE_BASE_URL. Không có khóa thì bỏ qua trace.
Các bài kiểm tra trên phục vụ CP5. Bộ nghiệm thu CP7 còn phải đối chiếu
Langfuse và chạy nhiều lần theo tests/ACCEPTANCE.md.
