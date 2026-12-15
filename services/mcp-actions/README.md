# mcp-actions

CP4 · Cổng 28114. Tạo yêu cầu tín dụng đã được duyệt và tránh ghi trùng bằng idempotency_key.

Xem [đặc tả API](../../docs/API-SPEC.md) và [tiêu chí nghiệm thu](../../guides/PHASES.md).

## Cách chạy

Từ thư mục gốc trong PowerShell, khi PostgreSQL CP2 đã healthy, chạy

```powershell
docker compose --profile '*' up -d --build --no-deps --wait mcp-actions
curl.exe -fsS http://127.0.0.1:28114/health
.\tests\cp4\verify-actions.ps1
```

Script dùng image vừa build và tạo project Compose riêng có PostgreSQL
trên tmpfs, chạy schema CP2 và thêm một khách kiểm thử. Script không mở cổng
host cho project tạm. Sau khi kiểm tra, script dừng và gỡ project tạm.

## Hợp đồng

MCP Streamable HTTP tại `http://mcp-actions:8000/mcp` trong Docker.
Gửi JWT của người dùng qua Authorization Bearer. Chỉ analyst và admin
được gọi `create_credit_request(account_id, requested_vnd, reason, idempotency_key)`.

- Mã khách theo mẫu `C-<số>`, số tiền nguyên từ 1 tới 5 tỷ VND, lý do có nội dung.
- CP5 tạo khóa dài 8–80 ký tự, ổn định theo thread, khách, số tiền và lý do.
- Ghi mới trả `created=true`, `idempotent_replay=false` và trạng thái `submitted`.
  Gửi lại cùng dữ liệu trả cùng mã và trạng thái hiện tại. Đổi dữ liệu nhưng
  giữ khóa sẽ báo lỗi. Service không cập nhật hạn mức trong CRM.

## Ranh giới phê duyệt

CP4 kiểm tra JWT và quyền. Một lệnh gọi trực tiếp với quyền hợp lệ sẽ ghi vào ERP.
CP5 phải tạm dừng ở bước đề xuất và chỉ gọi công cụ sau khi người dùng xác nhận.
Không đưa công cụ ghi thẳng vào danh sách công cụ tự động của agent.
