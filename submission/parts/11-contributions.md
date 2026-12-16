## 11. Đóng góp từng thành viên

Số commit đếm trên `main` ngày 16/12/2026, không tính merge commit. `main` còn 7 commit của `Haiduongcable`, là phần đề bài có sẵn.

| Thành viên | Tên trong git | Commit | PR đã merge | PR đang mở |
|---|---|---|---|---|
| Nguyễn Trung Anh | `Rising-Apocalypse` | 18 | #1, #5, #6, #10, #16, #17, #18 | |
| Trần Anh Tú | `AnhTu`, `Trần Anh Tú` | 7 | #7, #8, #9, #12, #14 | |
| Võ Huy Hoàng | `Võ Huy Hoàng` | 20 | #2, #3, #4, #11, #13, #15, #19 | |

| Thành viên | Phần đã làm |
|---|---|
| **Trung Anh** · Dữ liệu và lakehouse | Hợp đồng H1, H2; Postgres, MinIO, Kafka, Debezium; pipeline CRM/ERP và tài liệu; 2 DAG Airflow; contract, quarantine, lineage; `mcp-data`; ca #1, #2, #5; mục 5, 9, 10, 11 và ghép báo cáo |
| **Anh Tú** · Hạ tầng, tri thức và giám sát | Hợp đồng H3, H5, H6; khung Compose, Makefile, `init-env`; Qdrant, TEI, LiteLLM; 42 tài liệu chính sách; `mcp-knowledge`; Langfuse, Prometheus, Grafana, SLO; ca #3, #6, #7; mục 1, 2, 3, 7, 8 |
| **Hoàng** · Agent, phân quyền và an toàn | Hợp đồng H4, H7; `libs/authz`, `libs/mcpgw`; bộ sinh dữ liệu; `agent-api`, `mcp-actions`, `research-agent`, `sandbox-runner`; bộ chạy kiểm thử; ca #4, #8, #9, #10; sửa ca #6; chạy tích hợp và 3 lượt `make test`; mục 4, 6, cập nhật mục 2, 3, 7, 8 |

**Review:** kế hoạch là review chéo trên PR, nhưng tới thời điểm này GitHub chưa ghi nhận lượt review nào của thành viên trên các PR đã merge.

**Dùng công cụ AI:** phần của Trung Anh được viết với sự hỗ trợ của GPT (viết phần lớn mã) và Claude (rà soát, sửa, chạy thử, soạn tài liệu). Commit chỉ ghi Claude ở dòng `Co-Authored-By`. Phần của Hoàng được viết và rà soát với sự hỗ trợ của Claude, gồm mã, ca kiểm thử và bản nháp báo cáo.
