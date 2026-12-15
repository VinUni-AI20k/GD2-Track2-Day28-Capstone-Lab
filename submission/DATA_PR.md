# Hoàn thiện nghiệm thu và bàn giao Data/Lakehouse

Nhánh `data/handoff` dựa trên `origin/main` tại `7e9ed1a`. Bổ sung kiểm chứng CP3 và sửa các
trường hợp contract/tài liệu có thể bỏ sót: NULL, ID trùng, snapshot rỗng, phục hồi revision cũ
và chứng nhận contract không còn khớp Silver. Chuẩn hóa UTF-8 cho Windows, kiểm index embedding,
và bổ sung thông tin dataset/version trong lineage.

Validation và bằng chứng cuối được liệt kê trong `submission/DATA_REPORT.md`.
Các lệnh review: `make test-data`, `make verify-cp2`, `make verify-cp3`.

Reviewer đề xuất theo TEAM-PLAN: Vinh (hợp đồng dữ liệu/MCP) và Đức Minh (Makefile/tích hợp).
Đóng góp gốc CP1–CP3/JWT/MCP của Đức Minh được giữ nguyên trong lịch sử Git; PR này chỉ mô tả phần bổ sung của Nhật Minh.
