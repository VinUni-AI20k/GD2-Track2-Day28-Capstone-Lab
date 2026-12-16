## 5. Bằng chứng dữ liệu

Luồng CRM/ERP: Postgres → Debezium → Kafka → Bronze → Silver → contract → Gold → công bố. Doanh thu xác nhận là tổng các đơn `confirmed` và `paid`. Mọi nơi đọc Gold (API pipeline, `mcp-data`) chỉ thấy phiên bản đã công bố.

### Diễn tập từ đầu đến cuối

Khách thử `C-97777` thuộc phân khúc `mid` (trần 2 tỷ VND). Nguồn: `evidence/cp3-walkthrough.txt`, 16/12/2026, gọi trực tiếp từng bước pipeline.

| Bước | Thao tác ở nguồn | Kết quả | `gold_version` |
|---|---|---|---|
| 0 | Trạng thái đầu | | 22 |
| 1 | Thêm khách, hạn mức 1 tỷ, 3 đơn: 100 triệu `confirmed`, 50 triệu `paid`, 999 triệu `draft` | Doanh thu xác nhận 150 triệu, 2 đơn; đơn nháp không được tính | 23 |
| 2 | Hạn mức thành 1,5 tỷ | Gold có hạn mức mới | 24 |
| 3 | Hạn mức thành 5 tỷ, vượt trần | Contract trả 422, nêu đúng `accounts_credit_cap` và `C-97777`. Gold vẫn là 1,5 tỷ, `published_at` không đổi | 24 |
| 4 | Sửa lại thành 1,8 tỷ | Công bố lại | 25 |
| 5 | Chạy lại Bronze 2 lần, nguồn không đổi | `changed=false`; Bronze giữ 3.156 dòng | 25 |
| 6 | Xóa khách | API trả 404, 0 dòng trong `serving.account_features` | 26 |

### Các yêu cầu đã kiểm

| Yêu cầu | Kết quả | Bằng chứng |
|---|---|---|
| CDC thật | Nội dung 3 topic khớp SQL nguồn (trừ `updated_at`); thêm, sửa, xóa tới Kafka trong 15 giây. 22/22 | `cp2-cdc.txt` |
| Gold đúng | Từng khách và từng vùng khớp SQL tính độc lập trên nguồn. 21/21 qua DAG Airflow | `cp3-pipeline.txt` |
| Contract và quarantine | 26 kiểm tra cho CRM/ERP, 6 cho tài liệu. Vi phạm làm DAG rớt ngay, không retry. Dòng sai định dạng ID bị cách ly, không chặn dữ liệu khác | `cp3-pipeline.txt` |
| Tài liệu vào Qdrant | Thêm, sửa, xóa tài liệu đều có hiệu lực; tài liệu sai quyền bị chặn; mất collection thì lượt sau dựng lại. 20/20 với embedding thật trên 42 tài liệu | `cp3-docs-real-embed.txt` |
| Đổi seed | `SEED=2026` trên volume trống, qua Airflow: CRM/ERP 21/21, tài liệu 20/20 (embedding giả lập) | `cp3-seed-2026.txt` |
| Tra cứu qua `mcp-data` | 58/58, gồm ma trận 4 vai trò × 5 công cụ và đối chiếu SQL | `cp4-mcp-data.txt` |

### Chịu lỗi

| Thử | Kết quả | Bằng chứng |
|---|---|---|
| Dừng đột ngột (`SIGKILL`) pipeline 4 lần khi DAG đang chạy | Tự phục hồi sau 12–16 giây, 0 sự kiện trùng | `cp3-failure-drills.txt` |
| Nguồn ghi mỗi 0,3 giây trong 3 phút | Gold vẫn lên phiên bản mới 2 lần trong lúc nguồn đang ghi, 0 sự kiện trùng | `cp3-failure-drills.txt` |
| Xóa khách có 21 đơn khi Debezium đang tắt | Bật lại thì nhận đủ sự kiện xóa; tắt và dựng lại không phát trùng | `cp2-failure-drills.txt` |

### Lineage

Mỗi bước ghi sự kiện OpenLineage START và COMPLETE hoặc FAIL. Trích lượt chạy ở bước 4:

| Trường | Giá trị |
|---|---|
| Job | `silver_to_gold`, run `3d2b1a03…` |
| Đầu vào | `silver/accounts`, `silver/orders`, `silver/credit_requests` |
| Đầu ra | `gold/account_facts` v25, 201 dòng; `gold/region_summary` v25, 8 dòng |

Phiên bản v25 ở đầu ra trùng với `gold_version` đang công bố, nên từ một con số agent trả lời có thể lần ngược về lượt chạy tạo ra nó.
