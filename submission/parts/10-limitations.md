## 10. Hạn chế chưa làm / chưa kiểm chứng

Trạng thái ngày 16/12/2026.

### Kiểm thử và vận hành

- **Chưa dựng lại từ bản clone sạch bằng phiên bản mã cuối cùng.** Máy tích hợp chạy đủ 22 container và `make up` chạy lại không hỏng, nhưng trên volume đã có sẵn dữ liệu.
- **Chưa kiểm với bộ câu hỏi ẩn.** Ba lượt 10/10 dùng bộ ca của nhóm với Claude Haiku 4.5. Đổi mô hình có thể đổi hành vi: hai ca từng đạt với mô hình này lại rớt với mô hình kia trước khi sửa hướng dẫn cho agent (mục 4).
- **Agent có thể cộng nhẩm sai.** Trong trace ca #5 ở mục 7, agent tự tính tổng riêng cho đơn `confirmed` (1.997 triệu) và `paid` (1.031 triệu), cộng lại lệch 90 triệu so với doanh thu đúng 2.938 triệu mà nó cũng nêu. Số lấy trực tiếp từ công cụ thì đúng, nên ca test vẫn đạt. Cách sửa dự kiến: `read_erp` trả sẵn tổng theo trạng thái, hoặc bắt agent tính bằng `run_python`.
- **Backend embedding `vllm` chưa được chạy thử.** Nhóm dùng và kiểm chứng `tei`, nay là mặc định.
- **Trace của agent và của LiteLLM chưa nối với nhau** bằng `traceparent`.
- **Một unit test của `pipeline` từng rớt 1 trong 3 lượt chạy cả bộ** (`test_api_auth_shapes_lineage_bounds_and_metrics_restore`), chưa tìm ra nguyên nhân.

### Dữ liệu và lakehouse

- **Các script CP2, CP3 mới chạy trên máy 3,8 GiB RAM** với giới hạn hạ thấp. Trên máy tích hợp, vùng dữ liệu chạy với giới hạn mặc định và Airflow nạp tài liệu bằng embedding thật, nhưng hai script này chưa được chạy lại ở đó.
- **Chưa thử trường hợp slot CDC mất hẳn** (`wal_status=lost`). Quy trình dựng lại connector đã thử và đạt, nhưng với slot còn nguyên.
- **`pipeline` chỉ chạy được một bản sao**, vì khóa giữa các bước nằm trong tiến trình.
- **Lineage chưa ghi phiên bản Silver ở đầu vào của bước Gold.** Phiên bản này có trong kết quả bước công bố, nhưng không có trong sự kiện lineage.
- **Tìm kiếm tài liệu chưa hoàn hảo:** với câu "Ai được phê duyệt hạn mức tín dụng?", quy trình duyệt `DOC-CREDIT-04` không nằm trong 3 đoạn đầu.

### Hạ tầng và bảo mật

- **Dùng bản MinIO do cộng đồng duy trì** (`pgsty/minio`), vì không kéo được image chính thức khi chưa đăng nhập.
- **Cổng Kafka Connect không có xác thực.** Cổng chỉ mở ở `127.0.0.1`, nhưng ai vào được máy có thể lấy mật khẩu vai trò `cdc` (chỉ đọc).
- **`scripts/init-env` lỗi trên macOS**, vì `sed -i` của BSD cần tham số hậu tố. Trên Linux và WSL2 vẫn chạy.
- Rủi ro của sandbox và bước duyệt yêu cầu nằm ở mục 6.
