## 3. Bảng service

Đo bằng `docker stats --no-stream` ngày 2026-12-15 (máy 15,7 GiB, Docker VM 10 GiB). **17 container đang chạy, chưa đủ 22**: còn thiếu `mcp-data`, `pipeline` (Trung Anh, chưa có trên `main`), Airflow, Debezium Connect và các container khởi tạo. Bảng sẽ đo lại khi đủ (xem mục Hạn chế).

| Container | Trạng thái | RAM đo | Giới hạn | Chủ |
|---|---|---|---|---|
| litellm | healthy | 833 MiB | 2 GiB | Anh Tú |
| langfuse-web | healthy | 1106 MiB | 3 GiB | Anh Tú |
| tei-embedding | healthy | 1060 MiB | 2 GiB | Anh Tú |
| clickhouse | healthy | 603 MiB | 2 GiB | Anh Tú |
| langfuse-worker | healthy | 410 MiB | 1,5 GiB | Anh Tú |
| grafana | healthy | 160 MiB | 512 MiB | Anh Tú |
| prometheus | healthy | 80 MiB | 512 MiB | Anh Tú |
| qdrant | healthy | 64 MiB | 1 GiB | Anh Tú |
| mcp-knowledge | healthy | 50 MiB | 384 MiB | Anh Tú |
| redis | healthy | 11 MiB | 256 MiB | Anh Tú |
| kafka | healthy | 382 MiB | 1,2 GiB | Trung Anh |
| postgres | healthy | 114 MiB | 1 GiB | Trung Anh |
| minio | healthy | 87 MiB | 800 MiB | Trung Anh |
| agent-api | healthy | 101 MiB | 512 MiB | Hoàng |
| mcp-actions | healthy | 60 MiB | 384 MiB | Hoàng |
| research-agent | healthy | 57 MiB | 384 MiB | Hoàng |
| sandbox-runner | healthy | 44 MiB | 384 MiB | Hoàng |

**Tổng 17 container đo được ≈ 5,1 GiB** (5221 MiB), trong đó phần của Anh Tú (10 container) ≈ 4,4 GiB. Hạ `clickhouse` từ gợi ý 3 GiB xuống 2 GiB và dùng `infra/langfuse/clickhouse-low-mem.xml` để vừa laptop 16 GiB.
