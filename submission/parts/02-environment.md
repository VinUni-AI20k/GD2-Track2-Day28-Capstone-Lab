## 2. Môi trường chạy thật

| Mục | Giá trị |
|---|---|
| Máy | Laptop, Intel Core i7-1185G7 @ 3,0 GHz (4 nhân / 8 luồng), **15,7 GiB RAM**, không GPU |
| Hệ điều hành | Windows 11 Pro 10.0.26300; chạy `make`/script trong **WSL2 Ubuntu** (make 4.4.1, jq 1.8.1) |
| Docker | Docker Desktop, Engine 29.0.1, Compose 2.40.3, kiến trúc x86_64 |
| Cấp cho Docker | **10 GiB RAM, 6 vCPU, swap 4 GiB** (`.wslconfig`) |
| Runtime sandbox | Docker `runc` (không có gVisor); sandbox-runner dùng `network_mode=none`, rootfs chỉ đọc, giới hạn tài nguyên và thời gian (chi tiết ở mục 6) |
| Mô hình LLM | `llm` = OpenRouter `anthropic/claude-haiku-4.5` qua LiteLLM; `embed` = TEI cục bộ |

### Điều chỉnh riêng cho máy này (không đưa vào repo)
- `~/.docker/daemon.json` có `"bridge": "none"`: mạng mới bị cấp `172.17.0.0/16` trùng `docker0` → lỗi *overlapping IPv4*. Khắc phục bằng `compose.local.yaml` (gitignored) khai báo subnet tường minh cho `core-net`, `agents-net`, `obs-net`, `models`, `sandbox-net`. Cũng vì không có bridge mặc định nên `docker build` cần `network: host` (đặt trong file cục bộ này).
- `make` chạy trong WSL nhưng gọi `docker.exe` của Docker Desktop (hoặc bật WSL integration) để dùng chung một engine; truyền `PROJECT_DIR=<đường dẫn Windows>/compose` khi dùng cách đầu.
