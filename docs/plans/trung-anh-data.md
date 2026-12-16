# Plan phần Dữ liệu và lakehouse (Trung Anh)

Nhánh: `trung-anh/data-lakehouse`. Nguồn: [TEAM](../../TEAM.md), [DATA-SPEC](../DATA-SPEC.md), [API-SPEC](../API-SPEC.md), [SERVICES](../SERVICES.md), [PHASES](../../guides/PHASES.md).

Phần này gánh phần lớn mục B của rubric (22 điểm) và một phần mục C (`mcp-data`).

## 1. Cần chốt với nhóm trước khi viết mã

| # | Vấn đề | Đề xuất | Chốt với |
|---|---|---|---|
| 1 | Định nghĩa "doanh thu xác nhận" do nhóm tự chọn | `confirmed` + `paid`: đơn đã thanh toán thì đã qua xác nhận. Dùng chung cho Gold, `serving.account_features` và prompt agent | Hoàng |
| 2 | Image `minio/minio` chính thức không kéo được khi chưa đăng nhập (kiểm tra 15/12/2026: Docker Hub 404, Quay 401) | `pgsty/minio:RELEASE.2026-08-04T00-00-00Z`, bản fork cộng đồng, có amd64 và arm64. Cần chạy thử, rồi ghi vào báo cáo | Cả nhóm |
| 3 | TEAM (H6) ghi tiền tố metric `vin_`, nhưng API-SPEC quy định tên cố định `day28_*` | Theo API-SPEC: `day28_pipeline_*`. Sửa H6 | Anh Tú |
| 4 | Payload Qdrant ở H3 thiếu `category`, trong khi `search_documents` lọc theo `category` | Thêm `category`. ID point suy ra từ `doc_id` + `chunk_id`, vì một tài liệu có thể có nhiều chunk | Anh Tú |
| 5 | Chưa ai nhận bước nạp dữ liệu sinh ra vào Postgres trong `make up` | Trung Anh thêm job chạy một lần `seed-data` trong `compose/data.yaml`, gọi bộ sinh của Hoàng, chỉ nạp khi bảng rỗng | Hoàng, Anh Tú |
| 6 | Máy Trung Anh có 8 GiB RAM, dưới mức tối thiểu 16 GiB | Chỉ chạy vùng dữ liệu trên máy này. Tích hợp 22 container trên máy khác | Cả nhóm |

## 2. Chia PR

Mỗi PR là một nhánh ngắn từ `main`. PR 1 làm trước vì Anh Tú và Hoàng đều chờ.

| PR | Nội dung | Cần từ người khác | Trong lúc chờ |
|---|---|---|---|
| 1 | Hợp đồng H1, H2 | Nhu cầu DB/vai trò của Anh Tú, Hoàng | Theo SERVICES |
| 2 | CP1–CP2: Postgres, MinIO, Kafka, Debezium | Khung compose (Anh Tú), bộ sinh (Hoàng) | File compose chạy độc lập, vài dòng nhập tay |
| 3 | CP3a: pipeline CRM/ERP và DAG mỗi phút | — | — |
| 4 | CP3b: luồng tài liệu vào Qdrant và DAG 10 phút | `docs-corpus/`, alias `embed`, Qdrant (Anh Tú) | 3 tài liệu mẫu, server embed giả 384 chiều |
| 5 | CP4: `mcp-data` | `libs/authz` (Hoàng) | Mock theo H4 |
| 6 | CP5–CP6: ca #1, #2, #5 và diễn tập CP3 | Bộ chạy test, `agent-api` (Hoàng) | Viết phần đối chiếu SQL/Gold trước |
| 7 | CP7: ghép báo cáo | `submission/parts/` của cả nhóm | — |

## 3. Việc cụ thể

### PR 1 · Hợp đồng

- [x] `infra/postgres/init/`: 5 DB (`capstone`, `airflow`, `litellm`, `langfuse`, `agent`), 7 vai trò, schema `crm`, `erp`, `serving`, publication `day28_publication`. Mật khẩu lấy từ biến môi trường.
- [x] Quyền `agent_app`: SELECT trên CRM/ERP/serving, INSERT chỉ trên `erp.credit_requests`, không UPDATE/DELETE.
- [x] **Không** đặt trần hạn mức thành CHECK trong Postgres. Giảng viên sẽ chèn dòng vượt trần; contract ở Silver mới là nơi chặn.
- [x] Khóa ngoại dùng `ON DELETE CASCADE`, để xóa một khách là xóa được ngay và CDC phát đủ sự kiện của bảng con.
- [x] `docs/contracts/`: JSON mẫu `account_facts`, `region_summary`, `lineage`, kèm định nghĩa doanh thu.

Xong khi: init chạy sạch trên volume rỗng, thử quyền `agent_app` đúng cả chiều được và bị chặn (đã đạt, `scripts/verify/cp1-postgres-init.sh`). Còn chờ hai bạn duyệt.

### PR 2 · CP1–CP2

- [x] `compose/data.yaml`: postgres, minio, kafka, connect, và các job chạy một lần (tạo 3 bucket, `register-cdc`, `seed-data`). Mỗi service có healthcheck và `mem_limit`; chỉ publish cổng có trong SERVICES, bind `127.0.0.1`.
- [x] Topic `vin.<schema>.<table>` có 1 partition, để offset cho đúng thứ tự sự kiện.
- [x] Postgres dùng `infra/postgres/healthcheck.sh`, không dùng `pg_isready` trần: init hỏng rồi restart thì server vẫn chạy nhưng thiếu role.
- [x] `register-cdc` đặt `publication.autocreate.mode=disabled` và dùng PUT config để chạy lại không lỗi.
- [x] `scripts/verify/cp1-postgres-minio.sh` và script kiểm CP2.

Xong khi: connector `RUNNING`, số dòng snapshot ở 3 topic bằng số dòng nguồn, sửa `credit_vnd` thấy sự kiện sau vài giây, chạy lại không nạp trùng.

### PR 3 · Pipeline CRM/ERP

- [x] `services/pipeline/`: 5 bước `bronze → silver → contract → gold → publish`, các API đọc trong API-SPEC, `/metrics`, bearer `PIPELINE_TOKEN`.
- [x] `contracts/*.yaml`: 26 kiểm tra CRM/ERP, cộng khoảng 5 kiểm tra tài liệu ở PR 4 (yêu cầu tối thiểu 15).
- [x] `dags/`: DAG mỗi phút, `max_active_runs=1`, `retries=2`, gặp 422 thì fail ngay không retry.
- [x] Lineage START/COMPLETE/FAIL có `rowCount`.

Các điểm dễ sai, xử lý ngay từ thiết kế:

| Rủi ro | Cách xử lý |
|---|---|
| Sự kiện hỏng không vào Bronze nên lần nào cũng bị đọc lại | Offset đã xử lý = lớn nhất của Bronze **và** quarantine |
| Lỗi giữa chừng sau bronze, lượt sau `changed=false` nên Gold kẹt bản cũ | `changed=true` cả khi phiên bản Bronze hiện tại chưa công bố xong và chưa bị contract từ chối |
| Replay làm `gold_version` tăng dù dữ liệu không đổi | Chỉ ghi Silver/Gold khi nội dung khác |
| API trả Gold chưa công bố | `/facts` và `/gold/region_summary` đọc đúng phiên bản trong manifest |
| Khách đã xóa vẫn còn trong `serving.account_features` | `publish` xóa cả dòng không còn trong Gold, cùng transaction với upsert |
| Đọc được sự kiện xóa khách nhưng chưa có sự kiện xóa đơn, vi phạm khóa ngoại giả | Bronze đọc tới khi cả 3 topic yên 2 giây, tối đa 20 giây để nguồn ghi liên tục không làm Gold kẹt. Nếu vẫn lọt, lượt sau tự xanh |

Xong khi đủ 5 tình huống CP3: sửa nguồn làm tăng `gold_version`; vượt trần thì chặn và có quarantine, Gold giữ nguyên, sửa lại thì công bố; xóa khách thì mất khỏi Gold; chạy lại bronze 2 lần không thêm dòng; mỗi bước có lineage.

### PR 4 · Tài liệu

- [x] `docs_bronze → docs_silver → docs_contract → docs_embed`, revision là hash nội dung.
- [x] Gọi `embed` theo lô 16, kiểm tra đúng 384 chiều, xóa point của tài liệu không còn.
- [x] Payload index `doc_id`, `category`, `min_role`.

Xong khi: "Ai được phê duyệt hạn mức tín dụng?" trả đúng tài liệu tín dụng với **embed thật**. Server giả chỉ chứng minh luồng chạy, không dùng làm bằng chứng.

### PR 5 · `mcp-data`

- [x] 5 công cụ, cổng 28112 (trong container 8000), kiểm JWT từ header ở từng công cụ. Gold đọc qua API pipeline, CRM/ERP đọc Postgres bằng phiên chỉ đọc.
- [x] Kết quả từ Gold luôn kèm `gold_version`. Docstring nêu khi nào dùng, tham số và quyền.
- [x] `scripts/verify/cp4-mcp-data.sh`: đủ ma trận 4 vai trò × 5 công cụ, thêm token hết hạn, sai chữ ký và `alg=none`.

### PR 6–7 · Kiểm thử và báo cáo

- [x] Ca #1, #2, #5: chọn khách động từ dữ liệu, đối chiếu bằng SQL và `/tools/call`, không cố định ID hay số. Đã tự kiểm bằng mô hình giả lập.
- [ ] Chạy ca #1, #2, #5 với mô hình chat thật.
- [x] Chạy lại toàn bộ CP3 với seed khác (`SEED=2026`).
- [x] Ghi lỗi thật kèm nguyên nhân gốc. Viết mục 5, 9, 10, 11 và ghép `REPORT.md` bằng `python3 scripts/build-report.py`.
- [ ] Ghép lại `REPORT.md` sau khi có 3 lượt `make test` và số đo đủ 22 container.

## 4. Chạy trên máy 8 GiB

Docker Desktop phải để lại RAM cho macOS, nên cấp khoảng 5 GiB. Giới hạn gợi ý trong SERVICES cho riêng vùng dữ liệu cộng lại đã gần 10 GiB, nên máy này chạy theo nhóm:

- **CDC**: postgres, minio, kafka, connect.
- **Pipeline**: thêm `pipeline`, gọi từng bước bằng `curl`, chưa bật Airflow.
- **DAG**: thêm Airflow khi cần thử DAG. Nếu thiếu RAM thì chuyển bước này sang máy mạnh hơn.
- `vllm-embedding`, Langfuse, ClickHouse: không chạy ở đây.

Giới hạn RAM hạ thấp để trong file override cục bộ, không đổi giá trị chung của nhóm. Các con số RAM trên là ước tính, sẽ đo lại bằng `docker stats` ở PR 2.
