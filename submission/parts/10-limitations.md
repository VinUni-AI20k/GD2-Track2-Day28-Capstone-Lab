## 10. Hạn chế chưa làm / chưa kiểm chứng

Trạng thái ngày 16/12/2026.

### Chưa có kết quả

- **Chưa có lượt `make test` đầy đủ nào**, nên cũng chưa có 3 lượt liên tiếp như yêu cầu. Ca #1, #2, #5 mới được tự kiểm bằng mô hình giả lập (`evidence/cp7-cases-selftest.txt`), chưa chạy với mô hình chat thật.
- **Chưa dựng đủ 22 container cùng lúc trên một máy.** Bảng ở mục 3 đo 17 container, khi chưa có `mcp-data`, pipeline, Airflow và Debezium Connect.
- **Prometheus chưa đạt 10/10 target.** Lần đo gần nhất là 9/10, thiếu `mcp-data`. Dashboard mới có dữ liệu ở 5/13 panel, mục tiêu là 12.
- **Chưa có trong repo:** bằng chứng CP6, ảnh Grafana và ảnh trace Langfuse.
- Mục 3, 7 và 8 được đo trước khi ghép đủ hệ, cần đo lại. Riêng trace theo `sessionId`, mục 7 ghi chưa đạt là số đo cũ: sau đó `agent-api` đã được sửa và mục 4 ghi nhận trace đúng.

### Dữ liệu và lakehouse

- **Chưa chạy Airflow cùng lúc với embedding thật.** Hai phần đã đạt riêng lẻ; máy kiểm thử chỉ cấp được 3,8 GiB RAM cho Docker.
- **Chưa chạy với giới hạn RAM mặc định** của vùng dữ liệu. Mọi lượt kiểm đều dùng mức thấp hơn.
- **Chưa thử trường hợp slot CDC mất hẳn** (`wal_status=lost`). Quy trình dựng lại connector đã thử và đạt, nhưng với slot còn nguyên.
- **`pipeline` chỉ chạy được một bản sao**, vì khóa giữa các bước nằm trong tiến trình.
- **Lineage chưa ghi phiên bản Silver ở đầu vào của bước Gold.** Phiên bản này có trong kết quả bước công bố, nhưng không có trong sự kiện lineage.
- **Tìm kiếm tài liệu chưa hoàn hảo:** với câu "Ai được phê duyệt hạn mức tín dụng?", quy trình duyệt `DOC-CREDIT-04` không nằm trong 3 đoạn đầu.

### Hạ tầng và bảo mật

- **Dùng bản MinIO do cộng đồng duy trì** (`pgsty/minio`), vì không kéo được image chính thức khi chưa đăng nhập.
- **Cổng Kafka Connect không có xác thực.** Cổng chỉ mở ở `127.0.0.1`, nhưng ai vào được máy có thể lấy mật khẩu vai trò `cdc` (chỉ đọc).
- **`scripts/init-env` lỗi trên macOS**, vì `sed -i` của BSD cần tham số hậu tố. Trên Linux và WSL2 vẫn chạy.
- Rủi ro của sandbox và bước duyệt yêu cầu nằm ở mục 6.
