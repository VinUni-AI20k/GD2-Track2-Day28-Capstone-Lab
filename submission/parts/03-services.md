## 3. Bảng service

Đo bằng `docker stats --no-stream` ngày 16/12/2026 lúc 15:22, ngay sau `make up` trên máy tích hợp (23,8 GiB RAM, Docker được cấp 11,6 GiB). **Đủ 22 container chạy cùng lúc, tất cả healthy**; 3 container chạy một lần (`minio-init`, `seed-data`, `register-cdc`) đã thoát mã 0.

| Container | Máy tích hợp (Hoàng) | Máy Anh Tú | Giới hạn | Chủ |
|---|---|---|---|---|
| langfuse-web | 1004 MiB | 992 MiB | 3 GiB | Anh Tú |
| litellm | 847 MiB | 1013 MiB | 2 GiB | Anh Tú |
| tei-embedding | 782 MiB | 964 MiB | 2 GiB | Anh Tú |
| clickhouse | 372 MiB | 331 MiB | 2 GiB | Anh Tú |
| langfuse-worker | 352 MiB | 381 MiB | 1,5 GiB | Anh Tú |
| grafana | 126 MiB | 112 MiB | 512 MiB | Anh Tú |
| qdrant | 113 MiB | 49 MiB | 1 GiB | Anh Tú |
| prometheus | 78 MiB | 69 MiB | 512 MiB | Anh Tú |
| mcp-knowledge | 51 MiB | 52 MiB | 384 MiB | Anh Tú |
| redis | 11 MiB | 11 MiB | 256 MiB | Anh Tú |
| connect | 712 MiB | 629 MiB | 1,3 GiB | Trung Anh |
| airflow | 679 MiB | chưa chạy | 1,8 GiB | Trung Anh |
| kafka | 520 MiB | 372 MiB | 1,2 GiB | Trung Anh |
| airflow-scheduler | 423 MiB | chưa chạy | 1,8 GiB | Trung Anh |
| minio | 203 MiB | 120 MiB | 800 MiB | Trung Anh |
| postgres | 141 MiB | 127 MiB | 1 GiB | Trung Anh |
| pipeline | 97 MiB | 85 MiB | 2 GiB | Trung Anh |
| mcp-data | 61 MiB | 64 MiB | 384 MiB | Trung Anh |
| agent-api | 114 MiB | 118 MiB | 512 MiB | Hoàng |
| research-agent | 76 MiB | 78 MiB | 384 MiB | Hoàng |
| mcp-actions | 64 MiB | 64 MiB | 384 MiB | Hoàng |
| sandbox-runner | 47 MiB | 47 MiB | 384 MiB | Hoàng |

**Tổng trên máy tích hợp ≈ 6,7 GiB** (6.873 MiB, 22 container). Máy Anh Tú (15,7 GiB RAM, Docker được cấp 10 GiB) đo cùng ngày được ≈ 5,5 GiB (5.668 MiB) với 20 container, chưa bật Airflow. Số của máy tích hợp đo lúc nhàn rỗi, ngay sau khi vài container vừa được bật lại. `clickhouse` được hạ từ gợi ý 3 GiB xuống 2 GiB và dùng `infra/langfuse/clickhouse-low-mem.xml` để vừa laptop 16 GiB. Sau khi đặt `TOKENIZATION_WORKERS=2`, `tei-embedding` giữ dưới 1 GiB trên cả hai máy.
