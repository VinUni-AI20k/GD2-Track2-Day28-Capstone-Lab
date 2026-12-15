# H1 · Postgres

Image `pgvector/pgvector:pg16`, `wal_level=logical`. Mount `infra/postgres/init/` chỉ đọc vào `/docker-entrypoint-initdb.d`. Admin là `POSTGRES_USER`; chuyển `PG_ADMIN_PASSWORD` trong `.env` thành `POSTGRES_PASSWORD` của container. `POSTGRES_DB` có thể là `capstone` hoặc DB khởi tạo khác, nhưng không được là `airflow`, `litellm`, `langfuse`, `agent`: init từ chối trước mọi SQL của H1 để tránh trùng DB dịch vụ. Tên admin phải khác 7 role bên dưới.

| DB | Chủ sở hữu | Role được CONNECT và quyền |
|---|---|---|
| capstone | `POSTGRES_USER` | `cdc`: REPLICATION, SELECT 3 bảng nguồn; `ingest`: SELECT/INSERT/UPDATE/DELETE `serving.account_features`; `agent_app`: SELECT nguồn và serving, INSERT 5 cột yêu cầu bên dưới |
| airflow | airflow | airflow: sở hữu DB, tự chạy migration |
| litellm | litellm | litellm: sở hữu DB, tự chạy migration |
| langfuse | langfuse | langfuse: sở hữu DB, tự chạy migration |
| agent | agent_state | agent_state: sở hữu DB, lưu checkpoint/hội thoại |

Cả 7 role đều LOGIN, NOSUPERUSER, NOCREATEDB, NOCREATEROLE; chỉ `cdc` có REPLICATION. PUBLIC bị thu hồi CONNECT và TEMP trên 5 DB. Trong 5 DB ứng dụng, mỗi role chỉ kết nối DB trong bảng; admin vẫn quản trị tất cả. Ba role ở `capstone` không được tạo bảng hay bảng tạm. Chủ 4 DB dịch vụ được tự tạo bảng.

| Role | Biến mật khẩu khi kết nối | DB |
|---|---|---|
| cdc | `CDC_PASSWORD` | capstone |
| ingest | `INGEST_DB_PASSWORD` | capstone |
| agent_app | `APP_DB_PASSWORD` | capstone |
| airflow | `AIRFLOW_DB_PASSWORD` | airflow |
| litellm | `LITELLM_DB_PASSWORD` | litellm |
| langfuse | `LANGFUSE_DB_PASSWORD` | langfuse |
| agent_state | `AGENT_DB_PASSWORD` | agent |

Kết nối trong mạng Docker: host `postgres`, port `5432`, user là role, password lấy từ biến tương ứng; không ghép mật khẩu chưa URL-encode vào URI. Init từ chối biến mật khẩu thiếu/rỗng trước khi tạo role, DB hay bảng của H1. Nếu bất kỳ role nào trong 7 role đã tồn tại, init dừng trước DDL chứa mật khẩu. Phiên psql tắt log câu lệnh, câu lệnh lỗi và thời lượng trước DDL này; không ghi mật khẩu vào log hoặc tham số dòng lệnh.

Mọi cột dưới đây đều NOT NULL, chuỗi là `text`, tiền là `bigint` VND. PK cũng NOT NULL. `updated_at` là `timestamptz DEFAULT now()`; bên ghi chịu trách nhiệm cập nhật khi UPDATE.

| crm.accounts | Kiểu / ràng buộc |
|---|---|
| id | text PK |
| display_name, region | text |
| segment | text: sme, mid, enterprise |
| status | text: active, paused, pending |
| credit_vnd | bigint >= 0 |
| updated_at | timestamptz DEFAULT now() |

| erp.orders | Kiểu / ràng buộc |
|---|---|
| id | text PK |
| account_id | text FK → crm.accounts(id), có index |
| amount_vnd | bigint >= 0 |
| status | text: draft, confirmed, paid |
| updated_at | timestamptz DEFAULT now() |

| erp.credit_requests | Kiểu / ràng buộc |
|---|---|
| id | text PK |
| account_id | text FK → crm.accounts(id), có index |
| requested_vnd | bigint > 0 |
| reason | text |
| status | text: submitted, approved, rejected; DEFAULT 'submitted' |
| idempotency_key | text UNIQUE |
| updated_at | timestamptz DEFAULT now() |

| serving.account_features | Kiểu / ràng buộc |
|---|---|
| account_id | text PK, không FK về CRM |
| display_name, region, segment, status | text |
| credit_vnd, confirmed_orders, confirmed_total_vnd, open_credit_requests | bigint |
| gold_version | bigint |
| published_at | timestamptz |

`agent_app` chỉ INSERT các cột `(id, account_id, requested_vnd, reason, idempotency_key)` trên `erp.credit_requests`. **Không gửi `status` hoặc `updated_at`**, kể cả gửi DEFAULT; DB tự đặt `submitted` và thời gian. Dùng `ON CONFLICT (idempotency_key) DO NOTHING` để gửi lại an toàn. Role này không UPDATE/DELETE ở bất kỳ bảng nào. `ingest` không đọc/ghi nguồn; `cdc` không đọc serving.

Hai FK dùng `ON DELETE CASCADE`: xóa account xóa cả orders và credit_requests, CDC nhận sự kiện xóa. Serving giữ bản Gold đã công bố nên không có FK về nguồn; bước publish sau sẽ đồng bộ xóa.

Không có CHECK cho **trần hạn mức theo segment** và **định dạng ID** ở cả 3 bảng nguồn. Bộ chấm cần chèn dòng sai để contract Silver phát hiện. Các CHECK miền giá trị và số tiền vẫn áp dụng theo [DATA-SPEC](../DATA-SPEC.md).

Publication `day28_publication` chỉ gồm `crm.accounts`, `erp.orders`, `erp.credit_requests`. Debezium bắt buộc dùng `plugin.name=pgoutput`, `publication.name=day28_publication`, `publication.autocreate.mode=disabled`, `database.user=cdc` (mật khẩu `CDC_PASSWORD`). Publication do admin tạo sẵn với đúng 3 bảng; `cdc` chỉ có REPLICATION và SELECT, không có quyền tạo/sửa publication. Các thiết lập này dùng publication đã chốt, tránh Debezium tự tạo publication cần quyền rộng hơn.

Extension `vector` nằm trong `capstone`. Nạp seed bằng admin, không dùng `ingest` hay `agent_app`. Init chỉ chạy trên volume rỗng; thay đổi sau đó cần migration hoặc tạo lại volume. `CREATE PUBLICATION` là câu lệnh cuối, đánh dấu H1 hoàn tất. Compose **phải dùng** [healthcheck.sh](../../infra/postgres/healthcheck.sh): mount chỉ đọc thành `/usr/local/bin/day28-postgres-healthcheck.sh`, đặt `healthcheck.test: ["CMD", "bash", "/usr/local/bin/day28-postgres-healthcheck.sh"]`. Script chỉ thành công khi TCP `127.0.0.1` sẵn sàng (loại server tạm của entrypoint) và truy vấn qua socket thấy publication trong `capstone`; dùng `POSTGRES_PASSWORD` của container nếu xác thực socket cần mật khẩu.

Nếu init lỗi rồi restart, Postgres có thể chạy nhưng chưa có role/bảng H1, healthcheck vẫn thất bại. Khôi phục: sửa `.env`, dừng Postgres, xóa volume Postgres, rồi khởi động lại. **Xóa volume sẽ hủy toàn bộ dữ liệu trong đó.** Kiểm tra độc lập: `bash scripts/verify/cp1-postgres-init.sh` (Docker phải hoạt động).
