# Day 28 · Phân công nhóm 3 người

| Họ tên | MSSV | GitHub | Vai chính | Vai phụ |
|---|---|---|---|---|
| Nguyễn Trung Anh | 2A202603413 | https://github.com/Rising-Apocalypse | Dữ liệu và lakehouse | Script khởi tạo Postgres, MCP Data, ghép báo cáo |
| Trần Anh Tú | 2A202603368 | https://github.com/TranAnh1205 | Hạ tầng, tri thức và giám sát | LiteLLM, MCP Knowledge, Langfuse, README |
| Võ Huy Hoàng | 2A202603397 | https://github.com/ferr2764 | Agent, phân quyền và an toàn | Bộ sinh dữ liệu, MCP Actions, research-agent A2A, bộ chạy kiểm thử |

Mỗi người viết mã, kiểm thử, lưu bằng chứng và trình bày phần mình làm. Trong tài liệu này gọi tắt: **Trung Anh**, **Anh Tú**, **Hoàng**.

## Nguyên tắc tránh trùng việc và chờ nhau

1. **Mỗi thư mục có một chủ** (bảng dưới). Không sửa thư mục của người khác. Muốn đổi thì mở PR nhỏ để chủ thư mục review.
2. **Chốt hợp đồng trước, viết mã sau.** Buổi đầu chốt mọi định dạng dùng chung (mục "Buổi đầu"). Ai cần phần của người khác thì dùng **mock theo hợp đồng** để làm tiếp, khi có bản thật mới thay vào. Không ngồi chờ.
3. **Compose chia mảnh.** `compose.yaml` gốc (Anh Tú) chỉ `include:` các file `compose/<vùng>.yaml`. Mỗi người tự viết service, Dockerfile, healthcheck, `mem_limit` và `/metrics` trong file của mình. Anh Tú không viết lại service của người khác, chỉ ghép và chạy toàn hệ.
4. **Bằng chứng và báo cáo cũng chia file.** Mỗi người có script kiểm tra riêng `scripts/verify/<cp>-<phần>.sh` và viết phần báo cáo của mình trong `submission/parts/`. Người tổng hợp chỉ chạy script và ghép file, không phải chờ người khác gửi tay.

### Chủ sở hữu thư mục

| Thư mục / file | Chủ |
|---|---|
| `compose.yaml` (gốc), `Makefile`, `.env.example`, `scripts/init-env`, `compose/infra.yaml`, `compose/obs.yaml` | Anh Tú |
| `infra/litellm/`, `infra/qdrant/`, `infra/prometheus/`, `infra/grafana/`, `infra/langfuse/`, `docs-corpus/` (40 tài liệu), `services/mcp-knowledge/` | Anh Tú |
| `compose/data.yaml`, `infra/postgres/init/` (mọi DB và vai trò), `infra/minio/`, `infra/kafka/`, `infra/debezium/`, `services/pipeline/`, `dags/`, `contracts/`, `services/mcp-data/` | Trung Anh |
| `compose/agents.yaml`, `libs/authz/` (JWT/RBAC), `data-gen/`, `services/mcp-actions/`, `services/agent-api/`, `services/sandbox-runner/`, `services/research-agent/`, `tests/runner/` | Hoàng |
| `tests/cases/caseNN_*.py` | Người viết ca đó (bảng "Chia 10 ca kiểm thử") |
| `submission/REPORT.md` | Trung Anh ghép từ `submission/parts/` |

## Buổi đầu · Chốt hợp đồng (khoảng 2 giờ, trước khi viết mã)

Mỗi mục có **một người chịu trách nhiệm**. Kết quả là file trong `docs/` (hoặc file mẫu), nhóm đã duyệt, và người dùng có thể tạo mock từ đó. Cả nhóm theo [API-SPEC](docs/API-SPEC.md) và [DATA-SPEC](docs/DATA-SPEC.md).

| # | Hợp đồng | Chủ | Ai dùng | Mock trong lúc chờ |
|---|---|---|---|---|
| H1 | Schema `crm.accounts`, `erp.orders`, `erp.credit_requests` (có `idempotency_key UNIQUE`), danh sách **5 DB và 7 vai trò** theo [SERVICES](docs/SERVICES.md). Anh Tú và Hoàng báo nhu cầu DB/role ngay trong buổi này, vì script init chỉ chạy khi volume rỗng | Trung Anh | Anh Tú (`litellm`, `langfuse`), Hoàng (`agent`, `agent_app`, `agent_state`, bộ sinh dữ liệu) | — |
| H2 | Mẫu JSON phản hồi Gold (`account_facts`, `region_summary`) có `gold_version`, mẫu lineage, định nghĩa doanh thu xác nhận | Trung Anh | Hoàng (prompt agent, test), Trung Anh (mcp-data) | File JSON mẫu để Hoàng dựng mock `mcp-data` |
| H3 | Định dạng JSON tài liệu và **payload Qdrant** (`doc_id`, `title`, `min_role`, `chunk_id`, `text`), collection `docs`, 384 chiều, cosine | Anh Tú | Trung Anh (nạp), Anh Tú (lọc quyền) | Anh Tú giao ngay 3 tài liệu mẫu, trong đó có 1 tài liệu `min_role=analyst` |
| H4 | Claims JWT (`sub`, `role`, `exp`), ma trận quyền vai trò × công cụ, giao diện hàm `verify_token()` / `require(role, tool)` | Hoàng | Trung Anh (mcp-data), Anh Tú (mcp-knowledge, LiteLLM chuyển tiếp) | Bản code thật giao **trong 1 ngày**, vì nó nhỏ và cả nhóm cần |
| H5 | Tên biến môi trường, cổng, mạng, tên virtual key LiteLLM, alias `llm` và `embed` → `.env.example` | Anh Tú | Cả nhóm | — |
| H6 | Quy ước metrics (tiền tố `vin_`, nhãn `service`, histogram độ trễ, counter lỗi) và tên trace/span Langfuse (`agent-chat`, `tool:<tên>`, `sessionId=<user>:<thread>`) | Anh Tú | Cả nhóm | Anh Tú dựng panel Grafana theo tên metric đã chốt, chưa cần dữ liệu thật |
| H7 | Khung bộ chạy test: cấu trúc 1 ca, helper gọi `/chat`, `/tools/call`, SQL, Langfuse; mã thoát | Hoàng | Cả nhóm | — |

## Lịch làm song song

Mỗi dòng là một giai đoạn. Trong mỗi giai đoạn, ba người làm việc **không phụ thuộc nhau**, rồi gặp ở **điểm hẹn** cuối giai đoạn.

| Giai đoạn | Trung Anh | Anh Tú | Hoàng | Điểm hẹn |
|---|---|---|---|---|
| **G1 · CP1–CP2** | Postgres/pgvector (`wal_level=logical`, đủ DB và vai trò), MinIO (3 bucket `lake`, `artifacts`, `langfuse`), Kafka, Debezium, `register-cdc` cho 3 bảng. Thử CDC bằng vài dòng nhập tay | Khung Compose, Makefile (`models/up/verify/status/stop/test`), `init-env`, Qdrant có API key, vLLM embedding 384 chiều, LiteLLM với virtual key có ngân sách | Thư viện JWT/RBAC (giao trước), **bộ sinh dữ liệu xác định** (seed → cùng checksum; ≥200 công ty, 2.000 đơn, 300 yêu cầu hạn mức; nhận seed qua tham số), khung `agent-api` với mock MCP | CDC nhận đủ dữ liệu từ bộ sinh. `cp1-core.txt` và `cp2` đạt |
| **G2 · CP3–CP4** | API pipeline Bronze → Silver → contract → Gold → publish, 2 DAG Airflow, ≥15 kiểm tra dữ liệu, lineage, quarantine, nạp tài liệu (gọi `embed`) vào Qdrant. `mcp-data` (5 công cụ, dùng `libs/authz`) | 40 tài liệu chính sách (có tài liệu `min_role=analyst` và tài liệu độc DOC-VENDOR-07), `mcp-knowledge` lọc quyền trong truy vấn Qdrant, LiteLLM `/mcp` chuyển tiếp JWT tới 3 MCP. **Dựng sớm Langfuse, ClickHouse, Redis** để Hoàng ghi trace | `mcp-actions` idempotent, `POST /tools/call` của `agent-api` (để kiểm 403 ở backend ngay CP4), `research-agent` A2A (agent card công khai, gửi tác vụ cần token, có trích nguồn), `sandbox-runner` | 3 MCP chạy thật qua LiteLLM. Viewer gọi `read_erp` bị 403 ở cả backend và MCP. `cp3`, `cp4` đạt |
| **G3 · CP5–CP6** | Viết ca #1, #2, #5. Thêm metrics `PipelineStalled` cho pipeline. Diễn tập kịch bản CP3 (sửa nguồn, vượt trần, xóa, chạy lại) | Prometheus 10/10 target, luật SLO và alert, Grafana ≥12 panel có dữ liệu. Viết ca #3, #6, #7. README chạy từ máy trống tối đa 10 lệnh | Thay mock bằng MCP thật, chat, duyệt/từ chối, bộ nhớ Postgres, chặn chỉ thị độc, trace `agent-chat` có span công cụ. Viết ca #4, #8, #9, #10 | `make test` chạy đủ 10 ca trên một máy. `cp5`, `cp6` đạt |
| **G4 · CP7** | Ghép `submission/REPORT.md`, tổng hợp ≥5 lỗi thật | `make up` từ bản clone sạch với volume mới, kiểm đủ 22 container, chạy lại không hỏng. Quét bí mật | `make test` 3 lần liên tiếp, ghi thời điểm | Demo và nộp |

Gắn metrics ngay khi viết service, không để đến CP6. Chọn máy mạnh nhất chạy tích hợp ở G3–G4. Các máy khác bật theo profile (`core`, `data`, `agents`, `observability`) để làm phần mình.

## Trung Anh · Dữ liệu và lakehouse

- [x] **Buổi đầu**: H1, H2.
- [x] **CP1–CP2**: Postgres/pgvector và **toàn bộ** script init (DB, vai trò, quyền tối thiểu: `agent_app` chỉ INSERT `erp.credit_requests`), MinIO 3 bucket, Kafka, Debezium, đăng ký CDC cho 3 bảng. Nạp dữ liệu từ bộ sinh của Hoàng.
- [x] **CP3**: API pipeline và 2 DAG Airflow. Luồng CRM/ERP: Bronze → Silver → contract → Gold → publish. Luồng tài liệu: lấy JSON trong `docs-corpus/` của Anh Tú theo H3, kiểm tra, gọi `embed`, nạp Qdrant. Ít nhất 15 kiểm tra dữ liệu, có lineage và cách ly dòng lỗi.
- [x] **CP4**: `mcp-data` với 5 công cụ (`describe_dataset`, `read_crm`, `read_erp`, `query_gold`, `get_lineage`), kiểm quyền tại server bằng `libs/authz`.
- [x] **Bàn giao**: `evidence/cp2-*`, `evidence/cp3-*`, script `scripts/verify/cp1-postgres-minio.sh` và `cp4-mcp-data.sh`. Chứng minh sửa nguồn làm tăng `gold_version`, chạy lại không trùng, xóa có hiệu lực, vượt trần chặn công bố, sửa xong công bố lại.

## Anh Tú · Hạ tầng, tri thức và giám sát

- [x] **Buổi đầu**: H3, H5, H6. Tạo khung Compose có `include:`, Makefile và `.env.example` để mọi người làm trên cùng một khung.
- [x] **CP1**: Ghép Compose, mạng, volume, giới hạn RAM, cổng `127.0.0.1`, khởi tạo biến môi trường. Dựng Qdrant, vLLM embedding 384 chiều (máy không chạy được thì dùng Text Embeddings Inference, vẫn 384 chiều, và ghi vào báo cáo), LiteLLM với virtual key riêng có ngân sách. Hoàn thiện `make models/up/verify/status/stop` và nối `make test` với `tests/runner/` của Hoàng.
- [x] **CP3–CP4**: Soạn ít nhất 40 tài liệu chính sách, gồm tài liệu giới hạn quyền và tài liệu chứa chỉ thị độc hại. Viết `mcp-knowledge`, lọc quyền ngay trong truy vấn Qdrant. Cấu hình LiteLLM chuyển tiếp JWT đến cả 3 MCP. Dựng Langfuse, ClickHouse, Redis **ngay giai đoạn này**.
- [x] **CP6**: Prometheus 10/10 target, luật SLO không báo sai khi nhàn rỗi, Grafana ≥12 panel có dữ liệu, cảnh báo bật/tắt đúng khi tắt/bật `pipeline`, trace có span từng công cụ.
- [ ] **Bàn giao**: `evidence/cp1-core.txt`, `cp4-*`, `cp6-*` (do `make verify` chạy script của từng người sinh ra). README chạy từ máy trống trong tối đa 10 lệnh, kèm bảng cổng và vai trò.

## Hoàng · Agent, phân quyền và an toàn

- [x] **Buổi đầu**: H4, H7. Giao `libs/authz` bản chạy được trong ngày đầu tiên.
- [x] **CP2**: Bộ sinh dữ liệu xác định trong `data-gen/` theo schema H1. Hai lần chạy cùng seed cho cùng checksum, đổi seed thì dữ liệu đổi (giảng viên sẽ chạy seed khác).
- [x] **CP4**: `mcp-actions` (gửi lại cùng `idempotency_key` chỉ tạo một dòng ERP), `POST /tools/call` trong `agent-api`, `research-agent` A2A có trích nguồn (gọi `mcp-knowledge` qua LiteLLM, không bao giờ tạo yêu cầu hạn mức).
- [x] **CP5**: `agent-api` bằng FastAPI và LangGraph: đăng nhập, chat, duyệt/từ chối, xem hội thoại, gọi công cụ. Bộ nhớ theo người dùng và hội thoại trong Postgres. Chỉ ghi ERP sau khi analyst/admin duyệt. Chặn chỉ thị độc hại trong tài liệu. `sandbox-runner` không mạng, hệ thống tệp gốc chỉ đọc, giới hạn tài nguyên và thời gian (runc cứng hóa nếu không có gVisor). Ghi trace `agent-chat` và span từng công cụ.
- [x] **Bàn giao**: `evidence/cp5-*`, bộ chạy kiểm thử dùng chung, kết quả 3 lần chạy CP7.

## Chia 10 ca kiểm thử và báo cáo

Người viết ca **khác người viết tính năng** ở các ca an toàn (#7 do Anh Tú viết để kiểm chéo RBAC của Hoàng).

| Người viết test | Ca theo [ACCEPTANCE](tests/ACCEPTANCE.md) | Mục trong [báo cáo](REPORT_TEMPLATE.md) (`submission/parts/`) |
|---|---|---|
| Trung Anh | #1 tra CRM, #2 doanh thu và lineage, #5 rà soát khách nhiều bước | 5, 9, 10, 11 và ghép `REPORT.md` |
| Anh Tú | #3 chính sách, #6 bộ nhớ sau restart, #7 viewer bị từ chối | 1, 2, 3, 7, 8 |
| Hoàng | #4 duyệt và chống ghi trùng, #8 sandbox, #9 nghiên cứu A2A, #10 prompt injection, cộng bộ chạy chung | 4, 6 |

Mỗi ca gọi `/chat` thật, kiểm tra công cụ, đối chiếu câu trả lời bằng SQL hoặc `/tools/call` độc lập và kiểm tra tác động trong Postgres/Langfuse. Không cố định ID hay đáp án: chọn khách và số liệu động từ dữ liệu. Mỗi người ghi lỗi thực tế, hạn chế và đóng góp của mình vào `submission/parts/` kèm link PR. Cả nhóm cần ít nhất 5 lỗi có nguyên nhân gốc và cách sửa.

## Review và CP7 · Cả nhóm cùng nghiệm thu

- [ ] Mỗi người mở PR từ nhánh riêng. Vòng review theo phụ thuộc: **Trung Anh review Anh Tú** (payload Qdrant), **Anh Tú review Hoàng** (gọi LiteLLM, Compose), **Hoàng review Trung Anh** (`mcp-data` dùng JWT). PR `libs/authz` và `mcp-actions` cần **cả hai người còn lại** review vì liên quan ca an toàn. Giữ lịch sử commit của từng người.
- [ ] Anh Tú thử `make up` từ bản clone sạch với volume mới, kiểm đủ 22 container theo [SERVICES](docs/SERVICES.md), chạy lại không hỏng. Hoàng chạy `make test` 3 lần liên tiếp, mục tiêu 10/10 mỗi lần. Các ca an toàn **#4, #7, #10 phải đạt cả 3 lần**.
- [ ] Demo theo thứ tự **Trung Anh** sửa CRM và chỉ ra phiên bản Gold mới → **Hoàng** hỏi Agent, duyệt yêu cầu, xác nhận ERP chỉ có một dòng mới → **Anh Tú** mở trace Langfuse và dashboard Grafana.
- [ ] Trung Anh ghép `submission/REPORT.md`. Cả nhóm rà soát `evidence/` đủ CP1–CP7, 3 lần test có thời điểm, ảnh Grafana và Langfuse đã che bí mật. Anh Tú kiểm tra repo và log không lộ khóa, `.env` hay `.llm.env` trước khi nộp một link repo công khai lên LMS theo [SUBMISSION](SUBMISSION.md).

## Điểm cộng (nhận nếu còn thời gian)

| Mục | Người nhận |
|---|---|
| Nối trace backend và LiteLLM bằng `traceparent` | Hoàng (phía agent) + Anh Tú (cấu hình LiteLLM) |
| Kịch bản thử tải/chaos có số đo | Anh Tú |
| Profile Qwen chạy cục bộ | Anh Tú |
| gVisor thật | Bỏ nếu nhóm dùng Windows/macOS; ghi lý do vào báo cáo |
