# Lỗi và giới hạn của phần dữ liệu

## Lỗi đã tái hiện và sửa trong lượt bàn giao

| Lỗi | Nguyên nhân | Sửa và cách kiểm |
|---|---|---|
| `make init`/Python trên Windows lỗi `UnicodeDecodeError`, codec cp1258 | Đọc `.env.example` tiếng Việt bằng encoding mặc định hệ điều hành | Chỉ rõ UTF-8 khi đọc config, dữ liệu, COPY và ghi evidence; generator trên Windows cho cùng SHA-256 với bản Đức Minh |
| NULL vượt qua nhiều contract `NOT IN` hoặc so sánh số | SQL ba trạng thái: điều kiện với NULL không trả TRUE nên không được đếm | Thêm IS NULL vào cột bắt buộc; test hồi quy tiêm NULL ở 9 trường và xác nhận HTTP 422 |
| Hai tài liệu cùng ID không làm unique contract thất bại | `docs_silver` dùng dict theo ID và làm mất bản trùng trước kiểm tra | Giữ các dòng snapshot để contract phát hiện trùng; kiểm quarantine và 422 |
| File tài liệu rỗng lỗi schema trước contract | Arrow suy luận list rỗng thành bảng không có cột | Schema tài liệu tường minh, snapshot rỗng đi đến kiểm `documents_present` và trả 422 |
| Quay lại revision tài liệu cũ có thể append cả snapshot lần nữa | Mã chỉ so revision đang staged, không xét revision đã tồn tại trong Bronze | Append mỗi hash snapshot một lần; test chuỗi A → B → A không sinh bản lặp |
| Chứng nhận contract chỉ gắn version Bronze | Silver có thể đã thay đổi sau lần kiểm tra trong khi version Bronze không đổi | Lưu fingerprint version của mọi bảng Silver; Gold/docs_embed từ chối chứng nhận cũ |
| Lỗi mount khi chạy test trong image nhóm | Docker không tạo được mount con `/srv/tests` bên trong bind mount `/srv` chỉ đọc | Mount repo vào `/workspace:ro`, chạy test tại đó và dùng đúng dependency image |

## Giới hạn cần ghi trung thực

- Một pipeline writer và một partition mỗi topic, phù hợp lab. Chưa kiểm nhiều replica hoặc thay partition.
- Postgres serving commit và manifest S3 không thuộc cùng distributed transaction; retry cần hoàn tất khi S3 lỗi sau DB commit.
- Qdrant cập nhật theo lô rồi xóa stale point, chưa có chuyển collection atomic.
- Chưa stress-test, chaos test, hoặc nghiệm thu toàn bộ 22 container và 10 case agent.
- Test hồi quy dùng Delta/DuckDB thật, stub metadata S3 và adapter ngoài; evidence live kiểm riêng pipeline/MCP/Qdrant thực.
- `chmod 0600` chỉ được assert trên POSIX. Windows cần dựa vào ACL của thư mục người dùng, không diễn giải mode POSIX là kiểm chứng ACL.
- RustFS thay MinIO và ONNX CPU thay vLLM là quyết định môi trường từ bản tích hợp của Đức Minh; xem `docs/CP1-CP2.md`.
