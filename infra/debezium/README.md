# Khôi phục CDC trong lab

Slot `day28_cdc` có thể mất WAL khi Connect dừng hoặc không xác nhận LSN đủ lâu:
WAL của mọi database cùng cluster vẫn tăng; vượt `max_slot_wal_keep_size=1GB`
và checkpoint có thể làm slot thành `unreserved` rồi `lost`. Container/REST khỏe không đủ.
Heartbeat 10 giây tạo logical message trong capstone, lọc prefix để không sinh record nguồn;
topic riêng `__debezium-heartbeat.vin` giữ dữ liệu 60 giây, Connect flush offset mỗi 10 giây.

Chạy SQL bằng admin trong Postgres và xem trạng thái cả connector lẫn task:

```sql
SELECT slot_name, active, wal_status, restart_lsn, confirmed_flush_lsn,
       pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn) AS retained_bytes
FROM pg_replication_slots WHERE slot_name = 'day28_cdc';
```
```sh
curl -fsS http://127.0.0.1:28115/connectors/day28-postgres/status
```

Rebuild có chủ đích (mất lịch sử CDC; giữ nguyên dữ liệu nguồn và publication):

1. Dừng các tiến trình ingest/lakehouse; lưu cấu hình cần thiết.
2. `PUT /connectors/day28-postgres/stop` qua REST trên; đợi trạng thái `STOPPED`, không còn task.
3. Khi connector vẫn tồn tại và đã dừng, `DELETE /connectors/day28-postgres/offsets`
   để xóa **source offsets của connector** (partition server `vin`); kiểm tra GET cùng endpoint trả offsets rỗng.
4. `DELETE /connectors/day28-postgres` để xóa đăng ký, rồi admin chạy
   `SELECT pg_drop_replication_slot('day28_cdc');` nếu slot tồn tại và không active.
5. Dùng `kafka-topics.sh --bootstrap-server kafka:9092 --delete --topic <tên>` trong Connect
   cho cả `vin.crm.accounts`, `vin.erp.orders`, `vin.erp.credit_requests`, `__debezium-heartbeat.vin`;
   đợi chúng biến mất. Không xóa các topic nội bộ `day28-connect-*` của worker.
6. **Rebuild Bronze trong lakehouse**, xóa checkpoint/offset ingest cũ và đặt lại consumer offsets:
   topic tạo lại bắt đầu offset từ đầu, không được nối dữ liệu mới vào Bronze cũ.
7. Chạy lại service `register-cdc`: tạo topic/slot mới và snapshot `initial` toàn bộ ba bảng.
   Đợi snapshot hoàn tất, chạy lại CP2 rồi ingest từ đầu để dựng lại các lớp downstream.

Rủi ro chấp nhận: Connect REST tại `127.0.0.1:28115` **không có xác thực**;
ai gọi được REST có thể resolve `${env:CDC_PASSWORD}` qua endpoint config validation
`PUT /connector-plugins/io.debezium.connector.postgresql.PostgresConnector/config/validate`.
Role `cdc` chỉ đọc ba bảng nguồn cộng quyền replication; cấu hình này **chỉ dùng trong lab**.
