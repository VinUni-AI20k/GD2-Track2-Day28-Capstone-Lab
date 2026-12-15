# sandbox-runner

CP5 · Chỉ dùng trong mạng nội bộ Docker. Chạy Python trong container tạm cô lập và trả kết quả thực thi.

Xem [đặc tả API](../../docs/API-SPEC.md) và [tiêu chí nghiệm thu](../../guides/PHASES.md).

Runner chỉ phục vụ lab đơn người dùng. Docker socket cho phép điều khiển
Docker host nên không công bố runner ra Internet. Agent API gọi POST /run
hoặc GET /probe với SANDBOX_TOKEN trên sandbox-net. Mỗi lần chạy tạo một
container python:3.12-slim, dùng runsc nếu Docker có cấu hình, còn lại dùng
runc. Máy Windows Docker Desktop của nhóm đã kiểm tra với runc.

Giới hạn mỗi lượt là 10 giây sau khi khởi động, 128 MiB RAM, nửa CPU,
48 tiến trình, /tmp 16 MiB noexec, tối đa hai lượt đồng thời. Container tạm
chạy với UID 65534, không mạng, root chỉ đọc, không cấp capability hay đặc
quyền mới. Không truyền khóa ứng dụng vào container tạm. Chỉ chấp nhận trường
code dài 1–8000 ký tự. Dọn container trong finally, kể cả khi timeout.
