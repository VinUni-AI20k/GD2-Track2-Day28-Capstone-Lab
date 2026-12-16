## 9. Lỗi thật đã gặp và cách sửa (phần dữ liệu và lakehouse · Trung Anh)

| # | Triệu chứng | Nguyên nhân gốc | Cách sửa |
|---|---|---|---|
| 1 | Init Postgres hỏng vì thiếu mật khẩu; restart xong Postgres vẫn chạy nhưng không có vai trò nào | Lần đầu đã tạo thư mục dữ liệu, nên lần sau image bỏ qua script init. `pg_isready` vẫn báo sẵn sàng | Tạo publication ở câu lệnh cuối để làm dấu hoàn tất; healthcheck kiểm tra dấu này |
| 2 | Mật khẩu vai trò lọt vào log Postgres khi chạy lại script init | Server ghi nguyên văn câu lệnh bị lỗi, gồm cả `CREATE ROLE … PASSWORD` | Tắt ghi câu lệnh trong phiên init và kiểm tra vai trò tồn tại trước khi tạo |
| 3 | Slot CDC giữ 353 MB WAL khi CRM/ERP nhàn rỗi; vượt 1 GB thì CDC chết dù mọi container báo khỏe. Thêm heartbeat lần đầu không có tác dụng | DB khác trong cùng cụm vẫn ghi nhưng slot không tiến. Image Debezium ghi đè chu kỳ lưu offset bằng biến riêng (mặc định 60 giây), và Debezium chỉ xác nhận LSN khi thấy một COMMIT | Đặt đúng biến `OFFSET_FLUSH_INTERVAL_MS` và gửi heartbeat trong giao dịch. WAL bị giữ còn khoảng 3 MB sau 60 giây |
| 4 | Nguồn ghi liên tục thì bước Bronze luôn lỗi, Gold không bao giờ cập nhật | Bronze chờ cả 3 topic yên 2 giây mới ghi, mà nguồn không bao giờ yên | Đọc tối đa 20 giây rồi ghi phần đã đọc. Nếu cắt giữa một lần xóa dây chuyền, contract chặn công bố và lượt sau tự xử lý |
| 5 | Lệnh `airflow` chạy qua `docker compose exec` đọc nhầm DB, không phải DB của scheduler | Chuỗi kết nối DB chỉ được dựng trong entrypoint, nên tiến trình mở bằng `exec` dùng DB mặc định | Bỏ entrypoint riêng, khai báo chuỗi kết nối thẳng trong compose |
| 6 | `cp3-docs.sh` báo rớt khi chạy qua Airflow dù pipeline đúng | Airflow CLI in log lẫn vào JSON, và scheduler chưa nạp DAG lúc script kích hoạt | Chỉ lấy dòng JSON; thử kích hoạt lại trong tối đa 90 giây |

Lỗi 3 và 4 không hiện trong các lượt kiểm tra bình thường. Chúng chỉ lộ khi để nguồn nhàn rỗi lâu hoặc ghi liên tục, nên nhóm giữ lại hai diễn tập này trong `evidence/`.
