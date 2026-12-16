## 2. Môi trường chạy thật

| Mục | Máy tích hợp (Hoàng) | Máy hạ tầng (Anh Tú) |
|---|---|---|
| Dùng cho | `make test` 3 lượt, CP4–CP6, bảng service ở mục 3 | Dựng và kiểm CP1, `mcp-knowledge`, quan sát |
| CPU, RAM | Intel x86_64, 20 luồng, 23,8 GiB RAM | Intel Core i7-1185G7, 8 luồng, 15,7 GiB RAM, không GPU |
| Hệ điều hành | Windows 11 Pro, chạy `make` trong WSL2 Ubuntu | Windows 11 Pro, chạy `make` trong WSL2 Ubuntu |
| Docker | Docker Desktop, Engine 28.4.0, Compose 2.39.2 | Docker Desktop, Engine 29.0.1, Compose 2.40.3 |
| Cấp cho Docker | 11,6 GiB RAM | 10 GiB RAM, 6 vCPU, swap 4 GiB |

Trung Anh kiểm vùng dữ liệu trên macOS arm64, Docker được cấp 3,8 GiB, với giới hạn RAM hạ thấp.

| Thành phần | Giá trị |
|---|---|
| Runtime sandbox | `runc` cứng hóa, không có gVisor (chi tiết ở mục 6) |
| Mô hình chat `llm` | Claude Haiku 4.5. Ba lượt `make test` để nộp gọi qua một máy chủ LiteLLM khác (`litellm_proxy/claude-haiku-4-5-20251001`); Anh Tú kiểm chéo bằng Claude Haiku 5.5. Danh sách mô hình đã thử ở mục 8 |
| Mô hình `embed` | TEI `cpu-1.8` cục bộ, `paraphrase-multilingual-MiniLM-L12-v2`, 384 chiều |

### Điều chỉnh riêng cho máy Anh Tú (không đưa vào repo)
- `~/.docker/daemon.json` có `"bridge": "none"`: mạng mới bị cấp `172.17.0.0/16` trùng `docker0` → lỗi *overlapping IPv4*. Khắc phục bằng `compose.local.yaml` (gitignored) khai báo subnet tường minh cho `core-net`, `agents-net`, `obs-net`, `models`, `sandbox-net`. Cũng vì không có bridge mặc định nên `docker build` cần `network: host` (đặt trong file cục bộ này).
- `make` chạy trong WSL nhưng gọi `docker.exe` của Docker Desktop (hoặc bật WSL integration) để dùng chung một engine; truyền `PROJECT_DIR=<đường dẫn Windows>/compose` khi dùng cách đầu.
