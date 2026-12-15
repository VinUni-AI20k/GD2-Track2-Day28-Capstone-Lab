# Capstone Day 28 · Trợ lý dữ liệu nội bộ (repo học viên)

Nhóm 3–6 người dựng lại **toàn bộ** một nền tảng "trợ lý dữ liệu nội bộ" chạy bằng Docker Compose trên laptop, rồi nộp **link repo công khai** lên LMS.

> Đã triển khai **CP1 và CP2**. Hệ thống hiện có 7 dịch vụ chạy liên tục và tác vụ `register-cdc` chạy một lần. Sơ đồ 22 container bên dưới mô tả mục tiêu toàn bài. CP3–CP7 và 10 ca kiểm thử agent chưa được triển khai.

## Chạy và nghiệm thu CP1–CP2

Cần Docker Compose v2 trở lên, Python ≥3.11, Make và curl. Chạy tại thư mục gốc repo.

```bash
make init
# Điền LLM_API_KEY trong .llm.env trước khi thử chat thật
make up
make status
make verify-cp2
make verify-cp1
```

- `make up` tự tạo các biến còn thiếu, tải và kiểm tra SHA-256 của MiniLM, sinh dữ liệu và khởi động dịch vụ. Có thể chạy lại. `make stop` dừng riêng project `vin-day28` và giữ volume.
- `.llm.env` chỉ được cấp cho LiteLLM. Mặc định dùng `LLM_MODEL=openai/gpt-5.4-mini` với khóa OpenAI. Với khóa OpenRouter, dùng `LLM_MODEL=openrouter/openai/gpt-5.4-mini`. Có thể thay bằng tên model khác theo cú pháp LiteLLM. Sau khi đổi, chạy lại `make up`.
- `make verify-cp1` kiểm tra hạ tầng và gọi một lượt chat thật nếu có khóa. Khi khóa trống, các bước nội bộ vẫn chạy, CP1 báo `INCOMPLETE` và trả mã khác 0. Không đưa khóa vào Git, ảnh hoặc bản ghi nghiệm thu.
- `make verify-cp2` đối chiếu checksum, snapshot và thử một cập nhật CRM trên dữ liệu lab. Hạn mức và timestamp được khôi phục sau phép thử. Hai sự kiện cập nhật vẫn nằm trong Kafka để giữ vết. Chạy lúc không có người khác đang sửa dữ liệu mẫu.
- `make verify` chạy cả hai chặng. `make test` hiện chạy thêm các unit test cho CP1–CP2. Xem [kết quả CP1](evidence/cp1-core.txt) và [kết quả CP2](evidence/cp2-cdc.txt) của lần nghiệm thu gần nhất.

| Dịch vụ | Cổng trên 127.0.0.1 | Kiểm tra |
|---|---|---|
| S3 / giao diện quản trị | 28103 / 28104 | Ba bucket `lake`, `artifacts`, `langfuse` |
| Qdrant | 28107 | `GET /collections` yêu cầu `api-key` |
| LiteLLM | 28108 | `GET /health/liveliness`, `POST /v1/embeddings`, `POST /v1/chat/completions` |
| Debezium Connect | 28115 | [Trạng thái connector](http://127.0.0.1:28115/connectors/day28-postgres/status) |
| Postgres, Kafka, embedding | Chỉ mạng nội bộ | `make status` và `make verify` |

Trên máy Docker giới hạn RAM, service `vllm-embedding` chạy MiniLM đa ngôn ngữ qua ONNX Runtime CPU, tương thích OpenAI, chỉ nhận truy cập từ LiteLLM qua mạng nội bộ. Alias `embed` trả 384 chiều. Service `minio` dùng RustFS tương thích S3. Xem [quy ước triển khai](docs/CP1-CP2.md) để biết cách đổi seed và giới hạn của bản lab.

## Bài toán

Một nhà phân phối thiết bị văn phòng cần trợ lý trả lời bằng tiếng Việt về khách hàng, đơn hàng, hạn mức tín dụng và chính sách nội bộ; được phép đề xuất **nâng hạn mức** nhưng chỉ ghi vào ERP sau khi người có quyền duyệt. Mọi câu trả lời phải đi qua dữ liệu thật của hệ thống (CRM/ERP -> CDC -> lakehouse Gold), có phân quyền, có vết (trace) và đo được (metrics).

## Hệ thống cần dựng (22 container, ~9 GiB RAM đo thực tế)

```
Postgres(CRM,ERP) --Debezium--> Kafka --> Bronze -> Silver -> [contract] -> Gold -> publish   (Delta trên MinIO, Airflow điều phối)
Tài liệu chính sách --> embed (LiteLLM -> vLLM embedding) --> Qdrant (lọc theo vai trò)
Agent API (FastAPI + LangChain/LangGraph, nhớ hội thoại trong Postgres, duyệt người trước khi ghi)
   -> LiteLLM gateway (alias `llm` -> nhà cung cấp mô hình của nhóm: OpenRouter, OpenAI, Anthropic...) -> 3 MCP server (data / knowledge / actions) -> Postgres, Gold, Qdrant
   -> sandbox-runner (chạy Python lạ, không mạng) ; research-agent (A2A)
Prometheus + Grafana (SLO) ; Langfuse (+ClickHouse, Redis) trace
```

![Tổng quan kiến trúc](assets/diagrams/overview.png)

## Đọc theo thứ tự

Mở [checklist thực hiện CP0–CP7](CHECKLIST.md) để chia việc, kiểm tra từng chặng và lưu bằng chứng trước khi nộp.

1. [guides/00-SETUP-LAPTOP.md](guides/00-SETUP-LAPTOP.md) : máy, Docker, API key mô hình của nhóm, chia vai
2. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SERVICES.md](docs/SERVICES.md) : kiến trúc, danh sách service, cổng, phiên bản
3. [docs/DATA-SPEC.md](docs/DATA-SPEC.md), [docs/API-SPEC.md](docs/API-SPEC.md) : dữ liệu và hợp đồng API
4. [guides/PHASES.md](guides/PHASES.md) : 7 chặng với checkpoint tự kiểm
5. [pseudocode/](pseudocode/) : thuật toán từng thành phần (không phải code để chép)
6. [tests/ACCEPTANCE.md](tests/ACCEPTANCE.md) : 10 case chấp nhận + cách giảng viên chấm
7. [RUBRIC.md](RUBRIC.md), [SUBMISSION.md](SUBMISSION.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md)

## Quy trình làm việc

Một người tạo repo công khai của nhóm từ repo này (Use this template / fork), mời các bạn còn lại. Mỗi vai một nhánh, hợp nhất bằng Pull Request có review chéo (lịch sử commit là bằng chứng đóng góp). Điền [TEAM.md](TEAM.md). Không commit bí mật (`.env`, khóa mô hình): repo công khai, lộ khóa là bị trừ điểm nặng và khóa bị thu hồi.
