# mcp-data

CP4 · Cổng 28112. Đọc CRM và ERP từ PostgreSQL, lấy dữ liệu Gold và lineage từ Pipeline API.

Xem [đặc tả API](../../docs/API-SPEC.md) và [tiêu chí nghiệm thu](../../guides/PHASES.md).

## Kiểm tra với dữ liệu CP2–CP3

Chạy từ thư mục gốc trong PowerShell sau khi PostgreSQL và Pipeline đã healthy,
đã nạp dữ liệu và công bố Gold.

```powershell
docker compose --profile '*' up -d --build --no-deps --wait mcp-data
Get-Content -Raw -Encoding UTF8 tests/cp4/verify_live.py | docker compose --profile '*' exec -T mcp-data python -
```

Script chọn khách có cả đơn hàng và yêu cầu tín dụng, gọi trực tiếp MCP
Streamable HTTP ở `/mcp` bằng JWT ngắn hạn trong container, so sánh với SQL
chỉ đọc và Pipeline API. Nếu nguồn vừa thay đổi, chờ Gold công bố rồi chạy lại.
Kết quả mẫu ở [evidence](../../evidence/cp4-mcp-data.txt).

Script này kiểm tra riêng MCP Data. Đường qua Agent API và LiteLLM cần kiểm tra
khi tích hợp gateway. Test dùng dữ liệu giả trong `tests/cp4/test_mcp_data.py`
phục vụ phát triển độc lập khi chưa có nền.
