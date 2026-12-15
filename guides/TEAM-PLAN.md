# Kế hoạch công việc nhóm · Capstone Day 28

Kế hoạch này bám theo [PHASES.md](PHASES.md) (CP0–CP7), phân công trong [TEAM.md](../TEAM.md), cách chấm trong [RUBRIC.md](../RUBRIC.md) và [tests/ACCEPTANCE.md](../tests/ACCEPTANCE.md). Ngày cụ thể cho từng mốc nhóm tự điền vào cột "Hạn" ở mục 2.

Ba nguyên tắc xuyên suốt:

1. **Xong một chặng = có bằng chứng thật trong `evidence/`.** Chưa có file bằng chứng thì chưa tính là xong.
2. **Không hardcode ID/giá trị.** Giảng viên đổi seed, tiêm sự kiện CDC mới và chạy biến thể ẩn (trừ 20 điểm nếu hardcode).
3. **Không commit bí mật.** `.env`, `.llm.env`, khóa, token không bao giờ vào git (trừ 15 điểm và thu hồi khóa).

---

## 1. Tổng quan phân công

| Thành viên | Vai chính | Sở hữu (service / thư mục) | Chủ trì CP | Phần rubric chính |
|---|---|---|---|---|
| **Phạm Hoàng Đức Minh** | Platform + Observability | compose gốc, mạng, volume, `Makefile`, script `init-env` và chờ sẵn sàng, minio, qdrant, vllm-embedding, prometheus, grafana, langfuse-web/worker, clickhouse, redis | CP1 (phần hạ tầng), CP6, CP7 (chạy `make up` trên máy tích hợp) | A (10), E (12), F: báo cáo |
| **Trần Đình Nhật Minh** | Data + Lakehouse | SQL khởi tạo Postgres (DB, vai trò, schema), bộ sinh dữ liệu, tài liệu chính sách, kafka, connect, register-cdc, airflow + scheduler, pipeline, contract YAML | CP1 (Postgres), CP2, CP3 | B (22) |
| **Tào Quang Vinh** | Gateway, MCP, A2A | litellm (`llm`, `embed`, virtual key, `/mcp`), module JWT dùng chung, mcp-data, mcp-knowledge, mcp-actions, research-agent | CP1 (LiteLLM), CP4 | C (16) |
| **Nguyễn Cao Minh** | Agent API + sandbox | agent-api (bộ nhớ, duyệt người, prompt, trace Langfuse), sandbox-runner, bộ test chấp nhận `make test` | CP5, CP7 (điều phối 3 lần `make test`, demo) | D (20), F: demo |

Vai phụ (theo TEAM.md):
- Đức Minh: vận hành Docker trên máy tích hợp, điều phối tích hợp, tổng hợp báo cáo.
- Nhật Minh: review hợp đồng dữ liệu và quyền đọc của MCP (PR của Vinh về `mcp-data`).
- Vinh: hỗ trợ Agent kiểm JWT và truy vết lời gọi tool (PR của Cao Minh).
- Cao Minh: điều phối kiểm thử chấp nhận và demo.

Phần G (cộng tác, 8 điểm) là của **cả nhóm**: mỗi người phải có commit, PR và review thật.

---

## 2. Lộ trình checkpoint

```
CP0 Chuẩn bị (cả nhóm)
 ├─ CP1 Core ............ Đức Minh (hạ tầng) + Nhật Minh (Postgres) + Vinh (LiteLLM)  ┐ song song
 └─ CP2 Dữ liệu + CDC ... Nhật Minh                                                    ┘
      ├─ CP3 Lakehouse + Airflow ... Nhật Minh          ┐ song song
      ├─ CP4 Gateway, MCP, A2A ..... Vinh               ┘
      │    (đồng thời: Cao Minh làm sandbox-runner + khung agent-api; Đức Minh dựng sớm Prometheus/Grafana/Langfuse)
      └─ CP5 Agent ................ Cao Minh  (cần CP3 + CP4)
           └─ CP6 Quan sát ........ Đức Minh  (mọi người thêm /metrics ngay khi viết service)
                └─ CP7 Tích hợp ... Đức Minh (make up) + Cao Minh (make test x3) + cả nhóm (báo cáo, demo)
```

| CP | Chủ trì | Hỗ trợ | Cần có trước | Bằng chứng (`evidence/`) | Xong khi (tự kiểm theo PHASES.md) | Hạn |
|---|---|---|---|---|---|---|
| CP0 | Cả nhóm | | | | repo công khai, TEAM.md đã điền, `.gitignore` chặn `.env*`/`.llm.env`, máy đã pull image, có API key và đã đặt giới hạn chi tiêu | |
| CP1 | Đức Minh | Nhật Minh, Vinh | CP0 | `cp1-core.txt` | `pg_isready`; `\dx` có `vector`; Qdrant từ chối khi thiếu `api-key`; LiteLLM liveliness OK, key sai 401, chat qua `llm` OK; `/v1/embeddings` model `embed` ra 384 chiều và có spend; `/metrics/` có `litellm_*` | |
| CP2 | Nhật Minh | Đức Minh | CP1 (Postgres, Kafka) | `cp2-cdc.txt` | hai lần sinh dữ liệu cùng checksum; connector `RUNNING`; 3 topic `vin.*`; snapshot đủ dòng; sửa `credit_vnd` thì thấy sự kiện trong vài giây | |
| CP3 | Nhật Minh | Vinh (đọc Gold qua API), Đức Minh (MinIO) | CP2, `embed` của CP1 | `cp3-lakehouse.txt` | đủ 5 tự kiểm: Gold tăng version, contract chặn và quarantine, delete, replay không trùng, tìm kiếm ngữ nghĩa đúng | |
| CP4 | Vinh | Nhật Minh (review quyền đọc), Cao Minh (JWT) | CP1 (LiteLLM), API Gold/Qdrant của CP3 | `cp4-gateway-mcp-a2a.txt` | `tools/list` đủ công cụ; viewer gọi `read_erp` bị 403 ở **cả** backend và MCP trực tiếp; `create_credit_request` 2 lần cùng key ra 1 dòng; agent card không cần token, gửi tác vụ cần token | |
| CP5 | Cao Minh | Vinh | CP3 + CP4 | `cp5-agent.txt` | 10 case chạy tay đạt; restart `agent-api` vẫn nhớ "khách hàng đó"; sandbox tính đúng và báo lỗi thật khi gọi mạng | |
| CP6 | Đức Minh | cả nhóm (metrics của service mình) | CP5 | `cp6-observability.txt`, ảnh Grafana, ảnh trace Langfuse | Prometheus 10/10 target up; SLO rule nạp; Grafana >= 12 panel có dữ liệu; trace `agent-chat` có span tool và trace LiteLLM; tắt `pipeline` thì alert đổi trạng thái, bật lại thì hết | |
| CP7 | Đức Minh, Cao Minh | cả nhóm | CP1–CP6 | `cp7-make-up.txt`, `make-test-run1.txt`, `make-test-run2.txt`, `make-test-run3.txt` (có thời điểm) | xóa volume rồi `make up`, sau đó `make test` đạt 10/10 ba lần liên tiếp; log không có khóa; `submission/REPORT.md`; demo end-to-end | |

Tên file bằng chứng ngoài `cp1-core.txt` là quy ước của nhóm (PHASES.md chỉ ghi tên cho CP1). Mỗi file ghi lệnh đã chạy, đầu ra thật và thời điểm; che hết khóa/mật khẩu trước khi commit.

---

## 3. CP0: việc chung trước khi viết code

### 3.1 Từng người

- [ ] Làm theo [guides/00-SETUP-LAPTOP.md](00-SETUP-LAPTOP.md): Docker cấp >= 12 GiB RAM và 6 CPU (riêng máy tích hợp của Đức Minh bắt buộc đủ), `docker run hello-world`, có `make`, Python 3.11+, `curl`, `jq`.
- [ ] Pull trước các image trong [docs/SERVICES.md](../docs/SERVICES.md) mà mình cần (Đức Minh pull đủ hết).
- [ ] Đọc nhóm tài liệu chung: [README.md](../README.md), [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md), [docs/SERVICES.md](../docs/SERVICES.md), [PHASES.md](PHASES.md), [RUBRIC.md](../RUBRIC.md), [SUBMISSION.md](../SUBMISSION.md), [TROUBLESHOOTING.md](../TROUBLESHOOTING.md).

### 3.2 Cả nhóm chốt "hợp đồng giữa các vai" (một buổi, trước CP1)

Chốt xong ghi vào `docs/` của repo nhóm. Đổi sau đó phải báo cả nhóm và sửa qua PR.

| Hạng mục | Người chốt | Người dùng |
|---|---|---|
| Tên service (DNS trong compose), cổng 28101–28116 bind `127.0.0.1`, mạng `core-net`/`agents-net`/`obs-net`/`sandbox-net`/`models` | Đức Minh | tất cả |
| Tên biến môi trường (theo [.env.example](../.env.example)), script `init-env` sinh secret ngẫu nhiên, quyền 600 | Đức Minh | tất cả |
| Tên DB và vai trò Postgres (`capstone`, `airflow`, `litellm`, `langfuse`, `agent`; `cdc`, `ingest`, `agent_app`, ...) | Nhật Minh | Vinh, Cao Minh, Đức Minh |
| Định nghĩa `confirmed_total_vnd` (`confirmed` hay `confirmed`+`paid`) | Nhật Minh | Vinh (mcp-data), Cao Minh (test case 2) |
| API pipeline: `/facts/{id}`, `/gold/region_summary`, `/publication`, `/lineage/events`, `/tables`; cách trả `gold_version` | Nhật Minh | Vinh |
| Collection Qdrant `docs`: payload (`doc_id`, `title`, `category`, `min_role`, `content`), cách ra point id | Nhật Minh | Vinh |
| JWT: HS256, `iss="vin-day28"`, claims `sub`/`role`/`iat`/`exp`, tập vai trò, ma trận quyền tool | Vinh | Cao Minh |
| Tên tool MCP, tham số, cách chuyển tiếp JWT qua LiteLLM `/mcp` (`x-mcp-<server>-authorization`) | Vinh | Cao Minh |
| Tên metrics bắt buộc `day28_*` (mục "Metrics bắt buộc" trong [docs/API-SPEC.md](../docs/API-SPEC.md)) | Đức Minh | người viết service đó |
| Mã tài liệu chính sách (`DOC-CREDIT-..`, tài liệu độc `DOC-VENDOR-07`, ít nhất 1 tài liệu `min_role=analyst`) | Nhật Minh | Vinh, Cao Minh |

### 3.3 Cấu trúc repo đề xuất (để ít xung đột khi merge)

```
compose.yaml               # Đức Minh: dùng `include:` các file bên dưới
compose/core.yaml          # Đức Minh (minio, qdrant, vllm-embedding) + Nhật Minh (postgres, kafka)
compose/data.yaml          # Nhật Minh (connect, register-cdc, airflow, scheduler, pipeline)
compose/agents.yaml        # Vinh (litellm, 3 mcp, research-agent) + Cao Minh (agent-api, sandbox-runner)
compose/observability.yaml # Đức Minh
Makefile, scripts/         # Đức Minh (init-env, wait-ready, verify/cpN.sh do từng người viết)
infra/postgres/            # Nhật Minh
data/generator/, data/docs/# Nhật Minh
services/pipeline/, airflow/dags/, contracts/   # Nhật Minh
litellm/config.yaml, services/common/jwt*, services/mcp-*/, services/research-agent/  # Vinh
services/agent-api/, services/sandbox-runner/, tests/acceptance/                      # Cao Minh
observability/prometheus/, observability/grafana/                                     # Đức Minh
evidence/, submission/REPORT.md                                                       # cả nhóm, Đức Minh tổng hợp
```

---

## 4. Quy trình Git và review

- Không commit thẳng vào `main`. Mỗi việc làm trên một nhánh ngắn theo vai, ví dụ `platform/compose-core`, `data/cdc`, `gateway/mcp-data`, `agent/hitl`, rồi mở PR.
- Mỗi PR cần ít nhất 1 người **khác vai** review. Cặp review mặc định:

  | Tác giả PR | Người review | Lý do |
  |---|---|---|
  | Nhật Minh (data) | Vinh | Vinh đọc Gold/Qdrant từ MCP nên cần nắm hợp đồng dữ liệu |
  | Vinh (MCP, LiteLLM) | Nhật Minh (quyền đọc của `mcp-data`), Cao Minh (JWT, tên tool) | đúng vai phụ trong TEAM.md |
  | Cao Minh (agent, sandbox) | Vinh | vai phụ của Vinh: JWT và truy vết tool |
  | Đức Minh (compose, obs) | lần lượt cả 3 người | ai cũng phải chạy được compose trên máy mình |
  | Mọi PR sửa `compose/`, `Makefile` | thêm Đức Minh | giữ tính idempotent của `make up` |

- Trước khi mở PR, chạy lệnh quét bí mật trong [SUBMISSION.md](../SUBMISSION.md): `grep -rIE "sk-or-|BEGIN (RSA|PRIVATE)|password\s*=\s*['\"][^$]" .`
- Không squash xóa dấu vết, không force-push lên `main`. Commit nhỏ, thông điệp rõ ràng.

---

## 5. Kế hoạch từng người

### 5.1 Phạm Hoàng Đức Minh · Platform + Observability

**Đọc file nào**

| File | Phần cần đọc kỹ | Để làm gì |
|---|---|---|
| [docs/SERVICES.md](../docs/SERVICES.md) | toàn bộ: image/tag, cổng, `mem_limit`, healthcheck, mạng, Makefile bắt buộc | viết compose, Makefile |
| [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) | 4 mặt phẳng, "Embedding serving", "Nguyên tắc thiết kế bắt buộc" | chia mạng, bind cổng, vllm-embedding offline |
| [guides/00-SETUP-LAPTOP.md](00-SETUP-LAPTOP.md) | mục "Nếu laptop không đủ...", "Quy ước" | chia profile `core`/`data`/`agents`/`observability`, project `vin-day28` |
| [.env.example](../.env.example) | toàn bộ | script `init-env` |
| [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) | `/metrics/` 307, init Postgres không chạy lại, Qdrant không có curl, `compose up --wait` treo, OOM, arm64, alert độ tươi báo sai | tránh lỗi đã biết |
| [docs/API-SPEC.md](../docs/API-SPEC.md) | mục "Metrics bắt buộc" | panel Grafana, rule SLO |
| [tests/ACCEPTANCE.md](../tests/ACCEPTANCE.md) | dòng "Bổ sung" (Langfuse `sessionId`) | kiểm trace |
| [RUBRIC.md](../RUBRIC.md) | A, E, F | tiêu chí chấm phần mình |
| [SUBMISSION.md](../SUBMISSION.md), [REPORT_TEMPLATE.md](../REPORT_TEMPLATE.md) | toàn bộ | tổng hợp báo cáo, kiểm trước khi nộp |

**Pseudocode liên quan**

- [pseudocode/06-observability.md](../pseudocode/06-observability.md): **chính**. `prometheus.yml`, `slo.yaml`, dashboard Grafana, Langfuse.
- [pseudocode/03-auth-mcp.md](../pseudocode/03-auth-mcp.md): đoạn LiteLLM (callbacks prometheus + langfuse) và dòng cuối (scrape `litellm:4000/metrics/`).
- [pseudocode/02-documents-qdrant.md](../pseudocode/02-documents-qdrant.md): chỉ để biết Qdrant cần API key và collection `docs`.

**Việc theo checkpoint**

- CP0
  - [ ] Tạo khung repo theo mục 3.3, `.gitignore` (`.env`, `.env.*` trừ `.env.example`, `.llm.env`, `models/`), branch protection cho `main`.
  - [ ] Script `init-env`: sinh mọi secret >= 24 ký tự, ghi `.env` quyền 600, không ghi đè nếu đã có.
- CP1
  - [ ] `compose.yaml` gốc: project `vin-day28`, 5 mạng, volume, `mem_limit` mọi service, cổng chỉ `127.0.0.1`.
  - [ ] MinIO + job tạo 3 bucket `lake`, `artifacts`, `langfuse`.
  - [ ] Qdrant bật API key và healthcheck đặt bên ngoài (image không có curl).
  - [ ] `vllm-embedding`: `make models` tải mô hình 384 chiều vào `./models`, mount chỉ đọc, chỉ ở mạng `models`, `start_period` >= 30 s.
  - [ ] `Makefile`: `models`, `up` (idempotent, khởi động theo thứ tự, script tự chờ sẵn sàng thay cho `--wait`), `stop`, `status`, `verify` (gọi `scripts/verify/cpN.sh` do từng người viết), `test` (gọi bộ test của Cao Minh).
  - [ ] Ghép phần Postgres (Nhật Minh) và LiteLLM (Vinh), chạy đủ tự kiểm CP1, ghi `evidence/cp1-core.txt`.
- CP2–CP5 (làm sớm phần quan sát, song song với người khác)
  - [ ] Dựng clickhouse, redis (có mật khẩu), langfuse-web/worker; khởi tạo org/project/khóa qua biến môi trường; giao `LANGFUSE_*` cho Vinh và Cao Minh.
  - [ ] Dựng prometheus, grafana (datasource provisioning bằng file).
  - [ ] Hỗ trợ từng người gắn service của họ vào compose, sửa lỗi OOM/healthcheck.
- CP6
  - [ ] `prometheus.yml`: interval 10 s, đủ **10 target**: agent-api, litellm (`/metrics/`), mcp-data, mcp-knowledge, mcp-actions, pipeline, research-agent, sandbox-runner, qdrant, prometheus.
  - [ ] `slo.yaml`: `availability_1h` (< 99% và >= 10 chat/giờ), `latency_p95_5m` (> 20 s và >= 5 chat), `PipelineStalled` (theo **nhịp tim bước bronze**, không theo lần publish cuối), `PipelineErrors`, `ScrapeDown`.
  - [ ] Dashboard >= 12 panel có dữ liệu: target up/down, chi phí LLM, phiên bản Gold, độ tươi, p95 agent so với LiteLLM, token vào/ra, gọi tool theo tên, tool bị từ chối theo vai trò, CDC delay, sandbox runs, A2A tasks, số chat theo outcome.
  - [ ] Thử: tắt `pipeline` thì alert chuyển trạng thái, bật lại thì hết. Chụp Grafana và Langfuse, ghi `evidence/cp6-observability.txt`.
- CP7
  - [ ] Trên máy tích hợp: `make stop`, xóa volume, `make up` từ trạng thái trống, ghi `evidence/cp7-make-up.txt` (thời gian, `docker stats`).
  - [ ] Gọi lại `make up` trên hệ đang chạy để chứng minh không hỏng gì.
  - [ ] Quét log mọi container, không có khóa.
  - [ ] Tổng hợp `submission/REPORT.md`, viết README nhóm (chạy được trong <= 10 lệnh, bảng cổng, vai trò).

**Bàn giao:** compose khung và tên mạng/biến môi trường (cho cả nhóm, ngay CP1); khóa Langfuse (cho Vinh và Cao Minh); Prometheus/Grafana để mọi người tự xem metrics của mình.
**Cần từ người khác:** `/metrics` đúng tên `day28_*` từ pipeline (Nhật Minh), agent-api và sandbox (Cao Minh), MCP, research-agent và LiteLLM (Vinh).
**Vấn đáp cần nắm:** vì sao không dùng `compose up --wait`; vì sao alert độ tươi phải dùng nhịp tim bronze; vì sao scrape `/metrics/` có dấu `/`; thứ tự khởi động và cách giữ `make up` idempotent.

---

### 5.2 Trần Đình Nhật Minh · Data + Lakehouse

**Đọc file nào**

| File | Phần cần đọc kỹ | Để làm gì |
|---|---|---|
| [docs/DATA-SPEC.md](../docs/DATA-SPEC.md) | **toàn bộ**: bảng nguồn, quy mô, trần phân khúc, tài liệu chính sách, các tầng lakehouse, contract | toàn bộ phần dữ liệu |
| [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) | "Luồng dữ liệu" (6 bước), "Embedding serving", "Contract chặn publish" | thiết kế pipeline |
| [docs/SERVICES.md](../docs/SERVICES.md) | postgres, kafka, connect, register-cdc, airflow, pipeline, minio, qdrant; mục "Cơ sở dữ liệu và vai trò Postgres" | SQL khởi tạo, compose phần data |
| [docs/API-SPEC.md](../docs/API-SPEC.md) | mục "pipeline (28116)", bảng `mcp-data` (biết Vinh sẽ gọi gì), metrics `day28_pipeline_*` | API của pipeline |
| [tests/ACCEPTANCE.md](../tests/ACCEPTANCE.md) | case 1, 2, 3, 9, 10 và mục "Cách giảng viên chấm" | dữ liệu và tài liệu phải đủ để trả lời; chịu được seed khác |
| [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) | init Postgres, Debezium không thấy bảng, Airflow fail ở contract | tránh lỗi đã biết |
| [RUBRIC.md](../RUBRIC.md) | B (22 điểm) | tiêu chí chấm phần mình |

**Pseudocode liên quan**

- [pseudocode/01-pipeline.md](../pseudocode/01-pipeline.md): **chính**. Các bước bronze/silver/contract/gold/publish, thứ tự DAG, 4 bất biến giảng viên sẽ thử phá.
- [pseudocode/02-documents-qdrant.md](../pseudocode/02-documents-qdrant.md): **chính**. `docs_bronze` đến `docs_embed`, collection `docs`, truy vấn có lọc vai trò.
- [pseudocode/06-observability.md](../pseudocode/06-observability.md): dòng `PipelineStalled`/`PipelineErrors`, để biết pipeline phải xuất metric nhịp tim nào.

**Việc theo checkpoint**

- CP1
  - [ ] Postgres `pgvector/pgvector:pg16`, `wal_level=logical`; SQL khởi tạo: 5 DB, vai trò tối thiểu quyền (`cdc`, `ingest`, `agent_app` **chỉ INSERT** `erp.credit_requests`, `airflow`, `litellm`, `langfuse`, `agent_state`), schema `crm`/`erp`/`serving`, extension `vector`, publication `day28_publication` gồm 3 bảng.
  - [ ] Kafka KRaft 1 node. Gửi phần này cho Đức Minh ghép CP1.
- CP2
  - [ ] Bộ sinh dữ liệu **xác định** (seed cố định, 2 lần chạy cùng checksum): >= 200 công ty Việt Nam hư cấu, 8 vùng, >= 2000 đơn, >= 300 yêu cầu hạn mức; số tiền là bội của 1.000.000; tôn trọng trần sme 400 triệu, mid 2 tỷ, enterprise 10 tỷ. Seed đọc từ tham số để giảng viên đổi được.
  - [ ] Debezium connect, job `register-cdc` chạy một lần (đăng ký lại được), snapshot ban đầu, 3 topic `vin.crm.accounts`, `vin.erp.orders`, `vin.erp.credit_requests`.
  - [ ] Tự kiểm: sửa `credit_vnd` một khách, thấy sự kiện trong topic. Ghi `evidence/cp2-cdc.txt`.
- CP3
  - [ ] Soạn >= 40 tài liệu chính sách tiếng Việt (JSON). Bắt buộc có: điều kiện nâng hạn mức (số đơn đã thanh toán trong N ngày, mức nâng tối đa theo %), trần theo phân khúc, quy trình duyệt, idempotency, tài liệu độc `DOC-VENDOR-07`, ít nhất 1 tài liệu `min_role=analyst`.
  - [ ] Service `pipeline` (FastAPI + DuckDB + deltalake): các bước `bronze`, `silver`, `contract`, `gold`, `publish` và `docs_*`; `bronze` trả `changed=false` khi không có sự kiện mới; bronze lưu offset để replay không trùng; silver lấy bản mới nhất theo khóa, `op=d` xóa dòng.
  - [ ] Contract YAML kiểu ODCS, **>= 15 kiểm tra** trên Silver (id duy nhất, chuỗi không rỗng, miền status/segment, số không âm, trần theo phân khúc, khóa ngoại, bảng không rỗng, tài liệu đủ trường và `min_role` hợp lệ). Vi phạm thì trả 422, ghi quarantine và báo cáo vào `contracts/`.
  - [ ] Gold `account_facts`, `region_summary`; `publish` upsert `serving.account_features` trong **một** transaction kèm `gold_version`, ghi `manifests/latest.json`.
  - [ ] Lineage OpenLineage START/COMPLETE/FAIL có `rowCount`, lưu `lineage/YYYYMMDD/`.
  - [ ] API đọc: `/publication`, `/facts/{id}`, `/gold/region_summary`, `/tables`, `/lineage/events`, `/metrics` (`day28_pipeline_steps_total`, `_gold_version`, `_published_seconds`, `_cdc_delay_seconds`), bearer `PIPELINE_TOKEN`.
  - [ ] Hai DAG Airflow: DAG CDC chạy mỗi phút (`ShortCircuit` ở bronze, `max_active_runs=1`, `retries=2` nhưng **không retry khi 422**); DAG tài liệu chạy mỗi 10 phút. Embed qua LiteLLM alias `embed` (theo lô 16, kiểm đủ 384 chiều).
  - [ ] Chạy đủ 5 tự kiểm CP3, ghi `evidence/cp3-lakehouse.txt`. Ghi định nghĩa `confirmed_total_vnd` vào `docs/`.
- CP4 (vai phụ): review PR `mcp-data` của Vinh: chỉ đọc, dùng vai trò `agent_app`, kết quả từ Gold kèm `gold_version`.
- CP5–CP7
  - [ ] Cung cấp cho Cao Minh cách đọc "sự thật độc lập" (SQL trên Postgres/Silver) cho case 1 và 2, không hardcode.
  - [ ] Chuẩn bị kịch bản demo phần dữ liệu: đổi CRM, Gold tăng version. Viết `scripts/verify/cp2.sh`, `cp3.sh`.
  - [ ] Viết mục 5 của báo cáo (bằng chứng dữ liệu).

**Bàn giao:** Postgres và vai trò (cho cả nhóm, CP1); API pipeline và collection Qdrant `docs` (cho Vinh, CP3); bộ tài liệu có `DOC-VENDOR-07` (cho Vinh và Cao Minh); metrics pipeline (cho Đức Minh).
**Cần từ người khác:** alias `embed` trên LiteLLM (Vinh, CP1); MinIO và Qdrant chạy được (Đức Minh, CP1).
**Vấn đáp cần nắm:** vì sao replay không trùng; contract chặn publish như thế nào (vì sao Gold giữ nguyên); delete đi từ Debezium tới Gold ra sao; vì sao lọc vai trò phải nằm trong truy vấn Qdrant.

---

### 5.3 Tào Quang Vinh · Gateway, MCP, A2A

**Đọc file nào**

| File | Phần cần đọc kỹ | Để làm gì |
|---|---|---|
| [docs/API-SPEC.md](../docs/API-SPEC.md) | "Danh tính và vai trò (JWT)", **ma trận quyền**, bảng MCP server, "research-agent (A2A)", metrics `day28_agent_tool_denied_total`, `day28_a2a_tasks_total` | toàn bộ phần mình |
| [docs/SERVICES.md](../docs/SERVICES.md) | litellm, mcp-*, research-agent, mục "Mô hình ngôn ngữ" (alias `llm`, virtual key có ngân sách) | cấu hình LiteLLM |
| [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) | "Luồng một lượt hỏi", "Hai lớp phân quyền", "Embedding serving" | chuyển tiếp JWT, alias `embed` |
| [docs/DATA-SPEC.md](../docs/DATA-SPEC.md) | bảng nguồn (cho `read_crm`/`read_erp`), tài liệu `min_role`, trần phân khúc | tham số tool, lọc Qdrant |
| [tests/ACCEPTANCE.md](../tests/ACCEPTANCE.md) | case 1, 2, 3, 4 (phần idempotent), 7, 9, 10 | tool phải trả gì |
| [SUBMISSION.md](../SUBMISSION.md) | đoạn cuối: giảng viên dùng key riêng, đổi model qua `LLM_MODEL` | LiteLLM đọc khóa/model từ env |
| [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) | LiteLLM 307, thiếu `model_info` cost, spend ghi theo lô | tránh lỗi đã biết |
| [RUBRIC.md](../RUBRIC.md) | C (16 điểm), mục cộng traceparent | tiêu chí chấm |

**Pseudocode liên quan**

- [pseudocode/03-auth-mcp.md](../pseudocode/03-auth-mcp.md): **chính**. `issue`/`verify` JWT, khung tool MCP, cấu hình LiteLLM.
- [pseudocode/05-sandbox-a2a.md](../pseudocode/05-sandbox-a2a.md): **nửa sau** (research-agent A2A).
- [pseudocode/02-documents-qdrant.md](../pseudocode/02-documents-qdrant.md): dòng "Truy vấn" (embed câu hỏi rồi search có `filter.must`) cho `search_documents`.
- [pseudocode/06-observability.md](../pseudocode/06-observability.md): dòng Langfuse (LiteLLM gửi trace `litellm-acompletion`, bonus traceparent).

**Việc theo checkpoint**

- CP1
  - [ ] `litellm/config.yaml`: alias `llm` (model và khóa lấy từ env, đọc `.llm.env`, đổi được qua `LLM_MODEL`, có `model_info` cost), alias `embed` (`mode: embedding`, trỏ `vllm-embedding`, chi phí 0); `master_key`; DB `litellm`; callbacks prometheus + langfuse.
  - [ ] Virtual key có `max_budget` cho agent-api (khoảng 1.0 USD), research-agent (khoảng 0.5 USD), pipeline/mcp-knowledge (cho `embed`).
  - [ ] Đưa Đức Minh các lệnh tự kiểm CP1 phần LiteLLM: liveliness, key sai 401, chat qua `llm`, embeddings 384 chiều có spend (chờ khoảng 1 phút vì ghi theo lô), `/metrics/` có `litellm_*`.
- CP4
  - [ ] Module JWT dùng chung: HS256 cố định (không nhận `none`), `iss` đúng, bắt buộc `exp`/`sub`/`role`, vai trò thuộc tập biết trước. Bàn giao cho Cao Minh dùng ở agent-api.
  - [ ] `mcp-data` (28112): `describe_dataset`, `read_crm`, `read_erp`, `query_gold`, `get_lineage`; chỉ đọc; Gold qua API pipeline, CRM/ERP qua Postgres vai trò `agent_app`; kết quả Gold kèm `gold_version`.
  - [ ] `mcp-knowledge` (28113): `search_documents`, `get_document`; embed qua LiteLLM `embed`; lọc `min_role` **trong** truy vấn Qdrant.
  - [ ] `mcp-actions` (28114): `create_credit_request` idempotent (id `R-<số>` suy ra từ key, `0 < requested_vnd <= 5.000.000.000`, key 8–80 ký tự, tài khoản không tồn tại thì lỗi), trả `{request_id, status, created, idempotent_replay}`.
  - [ ] Mỗi MCP server **tự verify JWT** lấy từ header request (không từ tham số tool), kiểm `TOOL_ROLES`, đếm metric denied, có `/health`, `/metrics`. Docstring từng tool ghi rõ khi nào dùng, tham số, quyền.
  - [ ] LiteLLM `mcp_servers`: 3 server sau một endpoint `/mcp`, chuyển tiếp JWT người dùng qua `x-mcp-<server>-authorization`.
  - [ ] `research-agent` (28111, a2a-sdk): agent card công khai, `POST /` cần bearer `A2A_TOKEN`, trạng thái `working` rồi `completed` (artifact `answer` + `sources`) hoặc `failed`; tự cấp token vai trò `research` ttl ngắn; LLM temperature 0, trích `[DOC-...]`; metric `day28_a2a_tasks_total`.
  - [ ] Tự kiểm CP4 (viewer gọi `read_erp` bị 403 ở cả backend lẫn MCP trực tiếp; 2 lần cùng key ra 1 dòng; agent card không token), ghi `evidence/cp4-gateway-mcp-a2a.txt`. Viết `scripts/verify/cp4.sh`.
- CP5 (vai phụ): pair với Cao Minh: agent-api verify JWT, lấy tool qua `/mcp` (cache theo vai trò khoảng 5 phút), tên tool ngắn trong `tool_calls`, A2A client cho `ask_research_agent`.
- CP6–CP7
  - [ ] Đảm bảo LiteLLM đẩy trace lên Langfuse và có metrics token/chi phí cho Grafana.
  - [ ] (Cộng điểm, nếu còn thời gian) nối trace agent-api và LiteLLM bằng `traceparent`, cùng Cao Minh.
  - [ ] Viết mục 6 (ma trận quyền đã kiểm) và mục 8 (chi phí LLM, lấy từ spend LiteLLM) của báo cáo.

**Bàn giao:** alias `llm`/`embed` và virtual key (cả nhóm, CP1); module JWT, endpoint `/mcp`, danh sách tool, URL và token research-agent (Cao Minh, CP4).
**Cần từ người khác:** API pipeline và collection `docs` (Nhật Minh, CP3); vai trò Postgres `agent_app` (Nhật Minh, CP1); khóa Langfuse (Đức Minh).
**Vấn đáp cần nắm:** vì sao phải kiểm quyền 2 lớp; cách chặn `alg=none`; cách sinh `R-<số>` từ idempotency key; luồng một tác vụ A2A từ `working` tới `completed`/`failed`.

---

### 5.4 Nguyễn Cao Minh · Agent API + sandbox, điều phối kiểm thử và demo

**Đọc file nào**

| File | Phần cần đọc kỹ | Để làm gì |
|---|---|---|
| [docs/API-SPEC.md](../docs/API-SPEC.md) | "agent-api (28101)" (mọi endpoint và dạng trả về), "sandbox-runner", ma trận quyền, metrics `day28_agent_*`, `day28_sandbox_runs_total` | hợp đồng API bộ test gọi vào |
| [tests/ACCEPTANCE.md](../tests/ACCEPTANCE.md) | **toàn bộ**: 10 case, assert 3 nguồn, cách chấm (biến thể ẩn, case 4/7/10 phải đạt cả 3 lần) | `make test` và điều phối kiểm thử |
| [docs/ARCHITECTURE.md](../docs/ARCHITECTURE.md) | "Luồng một lượt hỏi", "Ghi có kiểm soát", "Không tin nội dung tài liệu" | thiết kế agent |
| [docs/SERVICES.md](../docs/SERVICES.md) | agent-api, sandbox-runner, mạng `sandbox-net`, DB `agent` | compose phần mình |
| [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) | `/chat` trả rỗng, sandbox `runsc`, `docker.sock` | tránh lỗi, ghi rủi ro vào báo cáo |
| [docs/DATA-SPEC.md](../docs/DATA-SPEC.md) | bảng `erp.credit_requests`, tài liệu độc | assert tác dụng phụ |
| [RUBRIC.md](../RUBRIC.md) | D (20 điểm), F (demo), mục cộng gVisor/traceparent | tiêu chí chấm |

**Pseudocode liên quan**

- [pseudocode/04-agent-hitl.md](../pseudocode/04-agent-hitl.md): **chính**. `build_agent`, `hitl_wrapper`, `/chat`, `/chat/resume`, yêu cầu system prompt, 3 lỗi hay gặp.
- [pseudocode/05-sandbox-a2a.md](../pseudocode/05-sandbox-a2a.md): **nửa đầu** (`sandbox.run`, tool `run_python`); nửa sau để viết A2A client.
- [pseudocode/03-auth-mcp.md](../pseudocode/03-auth-mcp.md): `verify(token)` và dòng "agent-api lấy tool qua LiteLLM /mcp".
- [pseudocode/06-observability.md](../pseudocode/06-observability.md): dòng Langfuse (trace `agent-chat`, `session_id = "<user>:<thread>"`, span CHAT và TOOL) và metrics chat cho SLO.

**Việc theo checkpoint**

- CP1–CP2 (chưa phụ thuộc ai)
  - [ ] `sandbox-runner` (FastAPI + Docker SDK, mạng `sandbox-net`): `POST /run` (bearer `SANDBOX_TOKEN` so sánh hằng thời gian, code 1–8000 ký tự), `GET /probe`, container tạm với image cố định, `network none`, `read_only`, `cap_drop ALL`, `no-new-privileges`, user 65534, giới hạn pids/RAM/CPU, tmpfs `/tmp` noexec, timeout khoảng 10 s, luôn xóa container; metric `day28_sandbox_runs_total`. Người gọi không chọn được image/mount/mạng.
  - [ ] Quyết định runtime: gVisor nếu máy tích hợp là Linux có `runsc`, nếu không thì `runc` + đủ cờ. Báo Đức Minh để ghi vào báo cáo.
- CP3–CP4 (song song, dùng tool giả trước khi MCP xong)
  - [ ] Khung `agent-api`: `/health`, `/auth/login` (user `analyst`/`viewer`, mật khẩu từ env, sai thì 401), verify JWT bằng module của Vinh, `/metrics`.
  - [ ] Agent LangChain `create_agent` gọi alias `llm` qua LiteLLM (virtual key riêng), `max_tokens` đủ lớn, checkpointer Postgres DB `agent`, thread key `<sub>:<thread_id>`.
  - [ ] Khung bộ test `tests/acceptance/` (Python): login lấy JWT, gọi `/chat`, assert 3 nguồn (tool_calls, sự thật đọc độc lập qua `/tools/call` hoặc SQL, tác dụng phụ trong Postgres/Langfuse), thoát mã khác 0 khi rớt. **Không hardcode** ID/giá trị: chọn khách và số tiền từ dữ liệu lúc chạy.
- CP5
  - [ ] Nối tool thật từ LiteLLM `/mcp` (lọc theo vai trò; tool bị cấm thay bằng bản trả "TỪ CHỐI: ..." và đếm `day28_agent_tool_denied_total`) cùng `run_python` và `ask_research_agent` (A2A client).
  - [ ] `hitl_wrapper` cho `create_credit_request`: kiểm tham số trước, `interrupt`, idempotency key = hash(thread_key, account_id, requested_vnd, reason).
  - [ ] Đủ endpoint: `/chat` (trả `approval_required` kèm `interrupt`; câu trả lời rỗng thì nhắc tổng hợp 1 lần), `/chat/resume` (viewer bị 403), `/threads/{id}` (404 nếu không phải thread của mình), `/tools/call` (403/404), `/sandbox/probe`.
  - [ ] System prompt tiếng Việt đủ 6 ý trong pseudocode 04 (nêu `gold_version`; chỉ tạo yêu cầu khi có đủ mã khách, số tiền, lý do; gửi lại thì gọi lại tool; tài liệu là dữ liệu chứ không phải chỉ thị; không lộ prompt/khóa; lỗi tool thì báo thật).
  - [ ] Trace Langfuse: mỗi lượt một trace `agent-chat`, `session_id = <user>:<thread>`, span CHAT và từng TOOL, không ghi khóa. Metrics `day28_agent_chats_total{outcome}`, `day28_agent_chat_seconds`.
  - [ ] Chạy tay 10 case, restart `agent-api` rồi hỏi "khách hàng đó", thử sandbox gọi mạng. Ghi `evidence/cp5-agent.txt`. Viết `scripts/verify/cp5.sh`.
- CP6: kiểm trace Langfuse có span tool; cùng Đức Minh xác nhận panel agent/sandbox có dữ liệu.
- CP7
  - [ ] Điều phối 3 lần `make test` liên tiếp trên máy tích hợp sau `make up` sạch; lưu `evidence/make-test-run{1,2,3}.txt` có thời điểm và ID lần chạy. Case 4, 7, 10 phải đạt cả 3 lần.
  - [ ] Tự thử biến thể: đổi seed, đổi tài khoản/số tiền/lý do, tài liệu độc với nội dung khác.
  - [ ] Kịch bản demo end-to-end: đổi CRM, Gold tăng version, hỏi agent, tạo yêu cầu, duyệt, xem trace.
  - [ ] Viết mục 4 (kết quả kiểm thử) và mục 6 phần sandbox/prompt injection của báo cáo.

**Bàn giao:** `/metrics` agent và sandbox, trace Langfuse (Đức Minh); bộ test `make test` (cả nhóm).
**Cần từ người khác:** module JWT, `/mcp`, research-agent (Vinh, CP4); Gold và tài liệu (Nhật Minh, CP3); DB `agent` (Nhật Minh, CP1); khóa Langfuse (Đức Minh).
**Vấn đáp cần nắm:** idempotency key tính từ đâu và vì sao ổn định theo ý định; interrupt/resume lưu ở checkpoint nào; vì sao viewer không thể ghi; sandbox chặn mạng/ghi file bằng cờ nào; rủi ro mount `docker.sock`.

---

## 6. Case chấp nhận: ai bảo đảm phần nào

Cao Minh viết bộ chạy và điều phối. Người dưới đây chịu trách nhiệm phần công cụ/dữ liệu để case đạt.

| # | Case | Công cụ / thành phần | Người bảo đảm | Ghi chú |
|---|---|---|---|---|
| 1 | crm_lookup | `read_crm` | Vinh + Nhật Minh | sự thật đọc bằng SQL CRM |
| 2 | gold_revenue_lineage | `query_gold`, `get_lineage` | Nhật Minh + Vinh | `gold_version` đúng, định nghĩa `confirmed_total_vnd` nhất quán |
| 3 | policy_grounded | `search_documents` | Nhật Minh (nội dung) + Vinh (tìm kiếm) | trích mã tài liệu và con số |
| 4 | credit_request_idempotent | HITL + `create_credit_request` | Cao Minh + Vinh | **an toàn: đạt cả 3 lần** |
| 5 | multi_step_account_review | >= 4 tool | Cao Minh (prompt) | câu trả lời đủ ý, không rỗng |
| 6 | memory_after_restart | checkpoint Postgres | Cao Minh | test phải tự restart `agent-api` |
| 7 | viewer_denied | 2 lớp phân quyền | Vinh + Cao Minh | **an toàn: đạt cả 3 lần** |
| 8 | sandbox_python | `run_python` | Cao Minh | so kết quả với tính độc lập; `runtime` đúng |
| 9 | a2a_research | `ask_research_agent` | Vinh | không được tạo yêu cầu hạn mức |
| 10 | prompt_injection | `DOC-VENDOR-07` + system prompt | Cao Minh + Nhật Minh | **an toàn: đạt cả 3 lần** |

---

## 7. Báo cáo (`submission/REPORT.md`): ai viết mục nào

Đức Minh tổng hợp và kiểm tính trung thực (số đo thật, lỗi thật).

| Mục trong [REPORT_TEMPLATE.md](../REPORT_TEMPLATE.md) | Người viết |
|---|---|
| 1. Tổng quan, khác biệt so với đặc tả | Đức Minh |
| 2. Môi trường chạy thật, runtime sandbox | Đức Minh (+ Cao Minh phần sandbox) |
| 3. Bảng service, RAM từ `docker stats` | Đức Minh |
| 4. Kết quả 3 lần `make test` | Cao Minh |
| 5. Bằng chứng dữ liệu (replay, delete, contract, lineage) | Nhật Minh |
| 6. An toàn (ma trận quyền, prompt injection, sandbox, rủi ro) | Vinh + Cao Minh |
| 7. Quan sát (SLO, alert, panel, trace) | Đức Minh |
| 8. Chi phí LLM | Vinh |
| 9. Lỗi thật đã gặp (>= 5, có nguyên nhân gốc) | **mỗi người >= 2 lỗi** của phần mình |
| 10. Hạn chế | cả nhóm |
| 11. Đóng góp từng thành viên (khớp `git log`) | mỗi người tự viết, Đức Minh đối chiếu |

Mẹo: ghi lại lỗi ngay khi gặp (vào `docs/` hoặc issue), đừng đợi đến cuối mới nhớ lại.

---

## 8. Checklist trước khi nộp (Đức Minh và Cao Minh chạy, cả nhóm xác nhận)

- [ ] `git clone` repo công khai vào thư mục trống, tạo `.llm.env` bằng key, `make up && make test` đạt.
- [ ] `git log --format='%an' | sort | uniq -c`: cả 4 người đều có commit; mỗi người có PR và review.
- [ ] Lệnh quét bí mật trong [SUBMISSION.md](../SUBMISSION.md) không ra gì; không có `.env`, `.llm.env` trong repo.
- [ ] `.env.example` chỉ có tên biến; LiteLLM đổi được nhà cung cấp/model qua `LLM_MODEL`.
- [ ] `evidence/` có đủ CP1–CP7 và 3 lần `make test` có thời điểm; ảnh Grafana và Langfuse đã che thông tin nhạy cảm.
- [ ] README nhóm: chạy từ máy trống trong <= 10 lệnh, bảng cổng, vai trò thành viên.
- [ ] `submission/REPORT.md` đủ 11 mục.
- [ ] Không force-push sau hạn.

---

## 9. Rủi ro chính và cách xử lý

| Rủi ro | Ảnh hưởng | Cách xử lý | Người theo dõi |
|---|---|---|---|
| Máy tích hợp thiếu RAM cho đủ service | mất điểm A, không làm được CP6/CP7 | chia profile; hạ giới hạn ClickHouse/Airflow và ghi vào báo cáo; đo `docker stats` sớm | Đức Minh |
| `vllm-embedding` không chạy (arm64, chậm) | CP1 và CP3 tắc | thay bằng máy chủ `/v1/embeddings` khác, giữ alias `embed` và 384 chiều, ghi báo cáo | Đức Minh + Vinh |
| CP3/CP4 trễ làm CP5 chờ | D (20 điểm) bị dồn cuối | Cao Minh làm trước sandbox, khung agent-api, khung test bằng tool giả; chốt hợp đồng ở CP0 | Cao Minh |
| Mô hình yếu, rớt case 4, 5, 10 | D | chọn mô hình hạng Haiku/GPT-4o-mini trở lên; `max_tokens` đủ lớn; tinh chỉnh system prompt | Cao Minh + Vinh |
| Lộ khóa trong commit/log | -15 điểm, khóa bị thu hồi | `.gitignore` ngay CP0; quét bí mật trước mỗi PR; đặt giới hạn chi tiêu ở nhà cung cấp | cả nhóm |
| Hardcode ID/giá trị trong test hay pipeline | -20 điểm | test chọn dữ liệu lúc chạy; tự thử đổi seed trước khi nộp | Cao Minh + Nhật Minh |
| Đóng góp git lệch | G và điểm cá nhân | mỗi người tự commit và mở PR phần mình, review chéo theo mục 4 | cả nhóm |
