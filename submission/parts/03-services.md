## 3. Bảng service

Đo bằng `docker stats --no-stream` ngày 2026-12-15 (máy 15,7 GiB, Docker VM 10 GiB), khi stack đang chạy một phần. **Chưa đủ 22 container** vì `mcp-data`, `pipeline` (Trung Anh) chưa có trên `main` và `mcp-actions`/`agent-api` (Hoàng) chưa chạy được ở thời điểm đo; bảng sẽ được đo lại khi đủ (xem mục Hạn chế).

| Container | Trạng thái | RAM đo | Giới hạn | Chủ |
|---|---|---|---|---|
| litellm | healthy | 1013 MiB | 2 GiB | Anh Tú |
| langfuse-web | healthy | 955 MiB | 3 GiB | Anh Tú |
| tei-embedding | healthy | 1076 MiB | 2 GiB | Anh Tú |
| clickhouse | healthy | 595 MiB | 2 GiB | Anh Tú |
| langfuse-worker | healthy | 400 MiB | 1,5 GiB | Anh Tú |
| grafana | healthy | 159 MiB | 512 MiB | Anh Tú |
| prometheus | healthy | 68 MiB | 512 MiB | Anh Tú |
| qdrant | healthy | 62 MiB | 1 GiB | Anh Tú |
| mcp-knowledge | healthy | 49 MiB | 384 MiB | Anh Tú |
| redis | healthy | 11 MiB | 256 MiB | Anh Tú |
| kafka | healthy | 372 MiB | 1,2 GiB | Trung Anh |
| postgres | healthy | 97 MiB | 1 GiB | Trung Anh |
| minio | healthy | 85 MiB | 800 MiB | Trung Anh |
| research-agent | healthy | 57 MiB | 384 MiB | Hoàng |
| sandbox-runner | healthy | 43 MiB | 384 MiB | Hoàng |

**Tổng 15 container đo được ≈ 4,9 GiB** (5042 MiB). Phần của Anh Tú (10 container) ≈ 4,3 GiB (4388 MiB). Hạ `clickhouse` từ gợi ý 3 GiB xuống 2 GiB và dùng `infra/langfuse/clickhouse-low-mem.xml` để vừa laptop 16 GiB.
