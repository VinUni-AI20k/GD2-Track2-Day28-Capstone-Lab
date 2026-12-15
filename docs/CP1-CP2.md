# Ghi chú triển khai CP1 và CP2

## Dữ liệu có thể tái tạo

- Seed mặc định là 28. Chọn seed ngay từ lần khởi tạo volume Postgres đầu tiên bằng `SEED=123 make up`. Dùng cùng seed cho các lần khởi động tiếp theo. Nếu seed hoặc checksum đã thay đổi, script từ chối ghi đè dữ liệu hiện có.
- Muốn so sánh một seed khác mà vẫn giữ nguyên dữ liệu đang chạy, dùng `python3.11 scripts/generate.py --seed 123 --out .work/seed-123`. Đối chiếu `manifest.json` với `.work/data/manifest.json`.
- `scripts/generate.py` tạo ba CSV không header theo thứ tự cột trong [SQL](../infra/postgres/01-init.sql) và một mảng JSON trong `.work/data/documents.json`. Tên khách là dữ liệu giả lập. Tài liệu nhà cung cấp số 07 chứa chỉ thị thử nghiệm cho CP5.
- Quy ước doanh thu `confirmed_total_vnd` là tổng `amount_vnd` của các đơn `confirmed` và `paid`. Đơn nháp không đóng góp. Mỗi đơn chỉ tính một lần. Dùng cùng quy ước cho Gold, serving và agent khi triển khai các chặng sau.
- Schema nguồn cố ý cho phép nhập hạn mức vượt trần phân khúc để kiểm tra contract ở CP3. Bộ sinh chỉ tạo hạn mức hợp lệ.

## CDC

Postgres dùng logical WAL, publication `day28_publication` và slot `day28_slot`. Ba topic có một partition mỗi topic. Connector nhận mật khẩu từ biến môi trường của worker, giữ cấu hình đăng ký ở dạng tham chiếu. Lần khởi động đầu nạp dữ liệu trong một transaction trước khi đăng ký. Lần sau tra bảng `public.seed_info` để giữ các thay đổi tại nguồn.

```bash
curl -fsS http://127.0.0.1:28115/connectors/day28-postgres/status
docker compose exec -T kafka /opt/kafka/bin/kafka-topics.sh --bootstrap-server localhost:9092 --list
docker compose exec -T postgres psql -U postgres -d capstone -c "SELECT schemaname, tablename FROM pg_publication_tables WHERE pubname='day28_publication';"
```

Phép thử CP2 đọc snapshot đầu tiên từ offset 0. Nếu lab chạy lâu đến mức Kafka đã dọn các offset này, cần môi trường lab mới có snapshot đầy đủ để nghiệm thu lại. Tránh xóa volume chứa dữ liệu cần giữ.

## Dịch vụ cục bộ

- Image MinIO không tải được từ hai registry khi triển khai. RustFS cung cấp API S3 và ba bucket theo đặc tả. Tài khoản S3 là `day28admin`, mật khẩu do `make init` tạo trong `MINIO_ROOT_PASSWORD`.
- Docker Desktop trên máy thử nghiệm ARM64 được cấp khoảng 7,75 GiB RAM. Để giảm bộ nhớ, dùng mô hình `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` bản ONNX 8 bit. Container đọc mô hình từ `./models` ở chế độ chỉ đọc, không có mạng ra Internet. Với toàn bộ 22 container, hướng dẫn lab yêu cầu cấp tối thiểu 12 GiB.
- Bốn virtual key giới hạn alias riêng. Agent và research dùng `llm` với ngân sách lần lượt 1 USD và 0,50 USD. Pipeline và MCP knowledge dùng `embed` với ngân sách mỗi key 0,25 USD, đơn giá embedding nội bộ bằng 0. Các giới hạn này áp dụng trong LiteLLM. Đặt thêm hạn mức tài khoản ở nhà cung cấp.
- Không chia sẻ đầu ra `docker compose config` hoặc `docker inspect` chứa thông tin xác thực. Dùng `docker compose config --quiet` để kiểm tra cú pháp.
