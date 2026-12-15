# Phần Data/Lakehouse — Trần Đình Nhật Minh (gửi Đức Minh ghép vào mục 5, 9, 10, 11)

Nhánh `data/handoff`, dựa trên bản tích hợp `7e9ed1a`. Mọi kết quả dưới đây lấy từ `evidence/`.

## Mục 5. Bằng chứng dữ liệu

| Nội dung | Kết quả | Nguồn |
|---|---|---|
| Sinh dữ liệu xác định | seed 28, hai lần chạy cùng SHA-256 cho 3 CSV và `documents.json` (43 tài liệu tiếng Việt) | `evidence/cp2-cdc.txt` |
| CDC snapshot | `vin.crm.accounts` 200, `vin.erp.orders` 2000, `vin.erp.credit_requests` 300, khớp seed và SQL | `evidence/cp2-cdc.txt` |
| CDC thay đổi | sửa `credit_vnd` C-1007 thấy sự kiện `op=u` sau ~1,5 s; đã khôi phục giá trị gốc | `evidence/cp2-cdc.txt` |
| Replay không trùng | gọi lại bronze hai lần: `changed=false`, `rows=0`, version Bronze giữ nguyên | `evidence/cp3-lakehouse.txt` |
| Gold tăng version | đổi hạn mức C-1018, DAG chạy theo lịch (không publish tay): Gold v0 → v1 sau 40,5 s | `evidence/cp3-lakehouse.txt` |
| Contract chặn publish | hạn mức vượt trần phân khúc → 422, quarantine ghi file, Gold giữ v1, task `contract_check` failed, `silver_to_gold`/`publish` upstream_failed | `evidence/cp3-lakehouse.txt` |
| Publish lại sau sửa | khôi phục dữ liệu hợp lệ → contract COMPLETE → publish COMPLETE | `evidence/cp3-lakehouse.txt` |
| Delete | xóa khách thử: Gold v1 → v2, `/facts/{id}` 404, `serving.account_features` không còn dòng | `evidence/cp3-lakehouse.txt` |
| Lineage | OpenLineage START/COMPLETE/FAIL kèm `rowCount`, tên dataset, version Delta | `evidence/cp3-lakehouse.txt`, test lineage |
| Gold độc lập | cả 200 facts, 8 vùng và snapshot serving khớp SQL độc lập trên Silver (tổng `confirmed_total_vnd` = 99.232.000.000) | `evidence/data-handoff-live.txt` |
| Tìm kiếm ngữ nghĩa | truy vấn chính sách duyệt hạn mức trả `DOC-CREDIT-03` đầu tiên, qua MCP/LiteLLM `embed` | `evidence/data-handoff-live.txt` |
| Lọc vai trò trong Qdrant | doc `min_role=analyst`: analyst thấy, viewer/research không | `evidence/cp4-data-review.txt` |
| Sửa/xóa tài liệu | point ID ổn định, nội dung mới thấy qua MCP; xóa thì mất khỏi Qdrant và `get_document` | `evidence/data-handoff-live.txt` |
| Test hồi quy | 13 test đạt trong image của nhóm | `evidence/data-handoff-tests.txt` |

`confirmed_total_vnd` = tổng đơn `confirmed` và `paid`, mỗi đơn một lần (xem `docs/DATA-HANDOFF.md`).

## Mục 9. Lỗi thật đã gặp (phần data)

Đủ 7 lỗi, nguyên nhân gốc và cách sửa nằm ở `docs/DATA-ISSUES.md`. Tóm tắt:

1. Python trên Windows lỗi `UnicodeDecodeError` (cp1258): đọc file tiếng Việt bằng encoding mặc định → chỉ định UTF-8 mọi nơi.
2. NULL lọt qua contract: SQL ba trạng thái, `NOT IN`/so sánh với NULL không trả TRUE → thêm `IS NULL` cho cột bắt buộc, test hồi quy 9 trường.
3. ID tài liệu trùng không làm contract fail: dict theo ID làm mất bản trùng trước kiểm → giữ nguyên các dòng snapshot.
4. File tài liệu rỗng lỗi schema: Arrow suy luận list rỗng thành bảng không cột → khai báo schema tường minh, để contract trả 422.
5. Quay lại revision tài liệu cũ bị append trùng Bronze → mỗi hash snapshot chỉ append một lần.
6. Chứng nhận contract chỉ gắn version Bronze, Silver đổi vẫn dùng lại → lưu fingerprint version mọi bảng Silver.
7. Test trong image lỗi mount `/srv/tests` trong bind mount chỉ đọc → mount repo vào `/workspace:ro`.

## Mục 10. Hạn chế (phần data)

- Một pipeline writer, một partition mỗi topic; chưa kiểm nhiều replica.
- Commit serving Postgres và manifest S3 không cùng transaction phân tán; cần retry khi S3 lỗi sau DB commit.
- Qdrant cập nhật theo lô rồi xóa point stale, chưa chuyển collection nguyên tử.
- Chưa stress/chaos test; chưa nghiệm thu toàn bộ 22 container và 10 case agent (phần agent-api chưa có trong nhánh này).
- Test hồi quy dùng Delta/DuckDB thật nhưng stub metadata S3; evidence live kiểm riêng pipeline/MCP/Qdrant thật.
- `chmod 0600` chỉ assert được trên POSIX; Windows dựa vào ACL.
- RustFS thay MinIO và ONNX CPU thay vLLM là quyết định môi trường của Đức Minh (`docs/CP1-CP2.md`).

## Mục 11. Đóng góp

Nhật Minh: bộ sinh dữ liệu, 43 tài liệu chính sách, contract (27 kiểm tra CDC + 7 tài liệu), pipeline Bronze/Silver/Gold/publish, lineage, embedding, test hồi quy (`tests/data_handoff/`), `check_data_units.py`, `check_data_handoff.py`, `scripts/verify/cp2.sh`/`cp3.sh`, review MCP (`evidence/cp4-data-review.txt`). Phần gốc CP1–CP3/JWT/MCP do Đức Minh làm trong bản tích hợp, giữ nguyên trong lịch sử Git. Số commit/PR đối chiếu bằng `git log` sau khi commit và mở PR.
