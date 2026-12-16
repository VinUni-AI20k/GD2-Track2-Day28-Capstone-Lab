# Capstone Day 28 · Trợ lý dữ liệu nội bộ (repo học viên)

Nhóm 3–6 người dựng lại **toàn bộ** một nền tảng "trợ lý dữ liệu nội bộ" chạy bằng Docker Compose trên laptop, rồi nộp **link repo công khai** lên LMS.

> Repo chứa code chạy được bằng Docker Compose (`make up`); phần đặc tả, hướng dẫn và rubric nằm ở các thư mục `docs/`, `guides/`, `tests/`. Xem mục "Chạy nhanh" bên dưới.

## Bài toán

Một nhà phân phối thiết bị văn phòng cần trợ lý trả lời bằng tiếng Việt về khách hàng, đơn hàng, hạn mức tín dụng và chính sách nội bộ; được phép đề xuất **nâng hạn mức** nhưng chỉ ghi vào ERP sau khi người có quyền duyệt. Mọi câu trả lời phải đi qua dữ liệu thật của hệ thống (CRM/ERP -> CDC -> lakehouse Gold), có phân quyền, có vết (trace) và đo được (metrics).

## Chạy nhanh (máy trống, 8 lệnh)

Cần: Docker Desktop (hoặc Docker Engine) có Compose v2, `make`, `bash`, `curl`, `jq`, `openssl`, `python3`. Windows: dùng **WSL2** và bật *WSL integration* cho Docker Desktop. RAM đề nghị >= 12 GiB cấp cho Docker (xem [docs/CONTRACT-H3-H5-H6.md](docs/CONTRACT-H3-H5-H6.md)).

```bash
git clone <link-repo-cua-nhom> && cd <thu-muc-repo>   # 1. lay ma nguon
make init                                              # 2. sinh .env va khoa ngau nhien; tao .llm.env mau
$EDITOR .llm.env                                       # 3. dien LLM_API_KEY va LLM_MODEL (vd OpenRouter); KHONG commit
make models                                            # 4. tai mo hinh embedding 384 chieu vao ./models (mot lan)
make up                                                # 5. dung toan he: core -> khoa LiteLLM -> cac profile con lai
make status                                            # 6. xem container va RAM
make verify                                            # 7. chay cac script kiem tung chang, ghi evidence/*.txt
make test                                              # 8. bo kiem thu chap nhan (can agent-api da len)
```

`make stop` dừng (giữ dữ liệu), `make down` gỡ container, `make reset CONFIRM=yes` **xóa cả volume**. Lệnh `make up` chạy lại nhiều lần không hỏng.

### Cổng (chỉ mở trên `127.0.0.1`)

| Cổng | Dịch vụ | Cổng | Dịch vụ |
|---|---|---|---|
| 28101 | agent-api (`/docs`, `/metrics`) | 28109 | Langfuse (trace) |
| 28102 | Airflow | 28111 | research-agent (A2A) |
| 28103 / 28104 | MinIO API / console | 28112 | mcp-data |
| 28105 | Grafana | 28113 | mcp-knowledge |
| 28106 | Prometheus | 28114 | mcp-actions |
| 28107 | Qdrant (cần API key) | 28115 | Debezium Connect |
| 28108 | LiteLLM (gateway, `/mcp`) | 28116 | pipeline |

Mật khẩu và khóa nằm trong `.env` (sinh bởi `make init`, đã `.gitignore`).

### Vai trò

| Vai trò | Đăng nhập `agent-api` | Được làm |
|---|---|---|
| `viewer` | `viewer` / `VIEWER_PASSWORD` | Đọc CRM, tài liệu `min_role=viewer`; **không** đọc ERP, không tạo yêu cầu |
| `analyst` | `analyst` / `ANALYST_PASSWORD` | Thêm: ERP, Gold, lineage, tài liệu `analyst`, duyệt yêu cầu hạn mức |
| `admin` | token cấp bởi `libs/authz` | Toàn quyền (kể cả tài liệu `admin`) |
| `research` | token nội bộ của `research-agent` | Chỉ đọc tài liệu `viewer` qua `mcp-knowledge`; không bao giờ tạo yêu cầu |

Mỗi MCP server tự kiểm JWT bằng `libs/authz`; `mcp-knowledge` lọc quyền **ngay trong truy vấn Qdrant**.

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

1. [guides/00-SETUP-LAPTOP.md](guides/00-SETUP-LAPTOP.md) : máy, Docker, API key mô hình của nhóm, chia vai
2. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/SERVICES.md](docs/SERVICES.md) : kiến trúc, danh sách service, cổng, phiên bản
3. [docs/DATA-SPEC.md](docs/DATA-SPEC.md), [docs/API-SPEC.md](docs/API-SPEC.md) : dữ liệu và hợp đồng API
4. [guides/PHASES.md](guides/PHASES.md) : 7 chặng với checkpoint tự kiểm
5. [pseudocode/](pseudocode/) : thuật toán từng thành phần (không phải code để chép)
6. [tests/ACCEPTANCE.md](tests/ACCEPTANCE.md) : 10 case chấp nhận + cách giảng viên chấm
7. [RUBRIC.md](RUBRIC.md), [SUBMISSION.md](SUBMISSION.md), [TROUBLESHOOTING.md](TROUBLESHOOTING.md)

## Quy trình làm việc

Một người tạo repo công khai của nhóm từ repo này (Use this template / fork), mời các bạn còn lại. Mỗi vai một nhánh, hợp nhất bằng Pull Request có review chéo (lịch sử commit là bằng chứng đóng góp). Điền [TEAM.md](TEAM.md). Không commit bí mật (`.env`, khóa mô hình): repo công khai, lộ khóa là bị trừ điểm nặng và khóa bị thu hồi.
