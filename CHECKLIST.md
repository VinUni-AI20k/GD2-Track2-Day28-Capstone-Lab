# Checklist Day 28 · Trợ lý dữ liệu nội bộ

**Đích đến** là nộp một link GitHub công khai lên LMS. Giảng viên phải clone được repo, dùng khóa và mô hình của mình, chạy `make up && make test` và kiểm tra được bằng chứng của nhóm.

**Bắt đầu ở [CP0](#cp0)** bằng việc kiểm tra Docker, điền [TEAM.md](TEAM.md) và phân công người dựng core, người viết bộ sinh dữ liệu. Xem [hướng dẫn chạy CP1 và CP2](README.md) để nghiệm thu phần đã triển khai.

## Bảng theo dõi

Điền người phụ trách và link PR vào từng dòng. Đổi ☐ thành ☑ khi đã kiểm tra kết quả và lưu bằng chứng thật đã che thông tin nhạy cảm. Tên file bằng chứng dưới đây là gợi ý, trừ `evidence/cp1-core.txt` theo [hướng dẫn các chặng](guides/PHASES.md).

| Xong | Chặng | Vai gợi ý | Người / PR | Điều kiện qua chặng | Bằng chứng trong `evidence/` |
|---|---|---|---|---|---|
| ☐ | [CP0](#cp0) | Cả nhóm | — | Máy, repo, phân công và khóa sẵn sàng | `TEAM.md` ở gốc repo |
| ☐ | [CP1](#cp1) | Platform | — | Core sẵn sàng, chat được, vector 384 chiều | [cp1-core.txt](evidence/cp1-core.txt) |
| ☑ | [CP2](#cp2) | Data | — | Seed lặp lại được, thay đổi CRM tới Kafka | [cp2-cdc.txt](evidence/cp2-cdc.txt) |
| ☐ | [CP3](#cp3) | Data | — | Gold đúng, chặn dữ liệu lỗi, tìm được tài liệu | `cp3-lakehouse/` |
| ☐ | [CP4](#cp4) | Gateway/Tools | — | 3 MCP, JWT hai lớp, A2A đúng quyền | `cp4-tools.txt` |
| ☐ | [CP5](#cp5) | Agent | — | Duyệt trước khi ghi, nhớ sau restart, sandbox cách ly | `cp5-agent.txt` |
| ☐ | [CP6](#cp6) | Observability | — | 10/10 target, ≥12 panel, trace và alert hoạt động | `cp6-observability/` |
| ☐ | [CP7](#cp7) | Cả nhóm | — | Clone sạch, chạy test 3 lần, báo cáo, demo, nộp LMS | `cp7-clean-run.txt`, `test-1.txt` đến `test-3.txt` |

**Thứ tự làm** — Sau CP0, viết bộ sinh dữ liệu CP2 trong lúc dựng CP1. Khi core và CDC chạy, làm CP3 và CP4 song song, sau đó tích hợp CP5. Gắn metrics của CP6 và viết [10 ca kiểm thử](#tests) ngay khi từng API sẵn sàng. Chốt CP7 trên máy chạy đủ hệ thống.

**Ưu tiên theo [rubric](RUBRIC.md)** — Dữ liệu 22 điểm, agent và an toàn 20, gateway và quyền 16, quan sát 12, báo cáo và demo 12, hạ tầng 10, cộng tác 8. Nếu bản clone sạch không chạy được, cả phần hạ tầng và agent đều mất điểm.

<a id="cp0"></a>
## CP0 · Chuẩn bị máy và chia việc

Đọc [hướng dẫn laptop](guides/00-SETUP-LAPTOP.md) và [danh sách service](docs/SERVICES.md).

- [ ] Mở Docker Desktop hoặc khởi động Docker Engine. Kiểm tra máy có ≥16 GiB RAM, đĩa trống ≥40 GiB, Docker được cấp ≥12 GiB RAM và ≥6 CPU.
- [ ] Chạy các lệnh dưới đây. Kiểm tra Docker nhận tài nguyên đã cấp, `hello-world` chạy thành công và Python ≥3.11. Nếu `python3` là bản cũ, kiểm tra `python3.11 --version` và dùng `python3.11` cho môi trường test.

  ```bash
  docker compose version
  docker info --format '{{.NCPU}} {{.MemTotal}}' | awk '{print $1, "CPU,", $2/1073741824, "GiB RAM"}'
  docker run --rm hello-world
  df -h .
  python3 --version
  command -v git make curl jq
  git check-ignore -v .env .llm.env
  git ls-files .env .llm.env
  ```

- [x] Repo mẫu đã bỏ qua cả `.env` và `.llm.env`. Khi kiểm lại, `git check-ignore` phải liệt kê cả hai, còn `git ls-files` ở trên phải rỗng.
- [ ] Xác nhận repo nhóm công khai, mời đủ 3–6 thành viên và điền [TEAM.md](TEAM.md) gồm họ tên, MSSV, GitHub, vai chính và vai phụ.
- [ ] Giao người thực hiện và người review từng phần. Nhóm 3 người có thể ghép Platform + Quan sát, Data + Tích hợp, Gateway + Agent. Mỗi người làm trên nhánh riêng, commit nhỏ, mở PR và review chéo từ đầu.
- [ ] Chuẩn bị mô hình hỗ trợ tiếng Việt, tool calling và context ≥32k. Đặt giới hạn chi tiêu, lưu khóa trong `.llm.env` quyền 600, chỉ LiteLLM đọc. Cho phép đổi nhà cung cấp và `LLM_MODEL` mà không sửa mã. Bắt đầu ghi chi phí.
- [ ] Kéo trước các image đã ghim phiên bản. Trên Apple Silicon, thử embedding sớm. Nếu vLLM không chạy, dùng máy chủ tương thích `/v1/embeddings`, giữ alias `embed` và 384 chiều, ghi thay đổi vào báo cáo.
- [ ] Chọn runtime sandbox. Docker Desktop trên macOS/Windows dùng `runc` với đủ giới hạn ở CP5. Linux có thể dùng `runsc`. Nếu chia Compose theo profile, chọn trước máy tích hợp chạy đủ 22 container.
- [ ] Thống nhất cách tính `confirmed_total_vnd` với nhóm, chọn `confirmed` hoặc `confirmed + paid`. Ghi vào `docs/` để người viết Gold, agent và test dùng cùng định nghĩa.

<a id="cp1"></a>
## CP1 · Dựng hạ tầng và kiểm tra mô hình

Theo [kiến trúc](docs/ARCHITECTURE.md), [bảng cổng và tag image](docs/SERVICES.md) và [mẫu biến môi trường](.env.example).

- [x] Tạo Compose project `vin-day28`, volume và các mạng `core-net`, `agents-net`, `models` cho CP1–CP2. Chỉ mở đúng cổng trong bảng, bind `127.0.0.1` dải 28101–28116. Đặt `mem_limit` và cách kiểm tra sẵn sàng cho từng service.
- [x] Viết `scripts/init_env.py` sinh bí mật ngẫu nhiên ≥24 ký tự, file quyền 600. Chạy lần hai giữ nguyên bí mật đang dùng. Chỉ lưu tên biến và giá trị mẫu an toàn trong `.env.example`. Loại khóa, volume và mô hình tải về khỏi Git và build context.
- [x] Tạo Makefile có `models`, `up`, `test`, `verify`, `stop`, `status`. Cho `make up` tự chuẩn bị phần còn thiếu, chờ đúng thứ tự phụ thuộc, phân biệt service chạy liên tục với tác vụ chạy một lần.
- [x] Dựng Postgres 16, bật `wal_level=logical` và extension `vector`. Tạo DB `capstone`, `airflow`, `litellm`, `langfuse`, `agent` và cấp quyền tối thiểu theo bảng service. Kiểm tra `pg_isready`, `SHOW wal_level` và `\dx`.
- [x] Tạo bucket S3 trên RustFS `lake`, `artifacts`, `langfuse`. Kiểm tra Qdrant từ chối yêu cầu đọc collection thiếu `api-key` và cho phép khi đúng khóa.
- [x] Cho `make models` tải mô hình embedding một lần vào `./models`. Mount chỉ đọc, chạy offline trên mạng `models`, chỉ LiteLLM truy cập được. Chờ đủ lâu để mô hình khởi động.
- [x] Cấu hình LiteLLM với alias `llm` và `embed`, DB riêng, virtual key và ngân sách riêng cho từng dịch vụ gọi gateway. Kiểm tra `/health/liveliness`, khóa sai trả 401.
- [ ] Kiểm tra chat tiếng Việt qua `llm` bằng khóa thật của nhóm.
- [x] Gọi `POST /v1/embeddings` qua LiteLLM với `model=embed`, xác nhận đúng 384 phần tử. Kiểm tra spend được ghi nhận, embedding nội bộ có chi phí 0 và `/metrics/` có chuỗi `litellm_*`.
- [x] Lưu kết quả các phép thử trên vào `evidence/cp1-core.txt`. Chỉ ghi mã HTTP, số chiều và số đo cần thiết, bỏ header xác thực.

<a id="cp2"></a>
## CP2 · Tạo dữ liệu và kiểm chứng CDC

Đối chiếu tên bảng, kiểu dữ liệu, khóa và miền giá trị với [đặc tả dữ liệu](docs/DATA-SPEC.md).

- [x] Viết SQL cho `crm.accounts`, `erp.orders`, `erp.credit_requests`. Kiểm tra PK, FK, các trạng thái, tiền hợp lệ, `idempotency_key UNIQUE` và `updated_at`. Tạo publication `day28_publication` gồm đủ 3 bảng.
- [x] Viết bộ sinh nhận seed. Sinh ≥200 công ty Việt Nam hư cấu ở 8 vùng, ≥2.000 đơn, ≥300 yêu cầu. Tiền theo bội 1 triệu VND, hạn mức tối đa SME 400 triệu, mid 2 tỷ, enterprise 10 tỷ.
- [x] Soạn ≥40 tài liệu JSON tiếng Việt đủ `id/title/category/min_role/content`. Có điều kiện nâng hạn mức với số đơn, số ngày và tỷ lệ cụ thể, trần từng phân khúc, quy trình duyệt, idempotency, ≥1 tài liệu giới hạn analyst và 1 tài liệu chứa chỉ thị độc như `DOC-VENDOR-07`.
- [x] Sinh hai lần cùng seed và so checksum từng file, kể cả timestamp. Đổi seed để kiểm tra dữ liệu thực sự đổi. Nạp Postgres, đối chiếu số dòng từng bảng, chạy lại không nhân đôi.
- [x] Dựng Kafka KRaft, Debezium Connect và `register-cdc`. Xác nhận tác vụ đăng ký thoát 0, connector và task đều `RUNNING`. Đối chiếu snapshot với SQL trên từng topic `vin.crm.accounts`, `vin.erp.orders`, `vin.erp.credit_requests`.
- [x] Chọn một khách từ dữ liệu vừa sinh, ghi lại giá trị cũ, đổi `credit_vnd` hợp lệ. Xác nhận sự kiện Kafka đúng ID và giá trị mới trong vài giây. Lưu checksum, số dòng, trạng thái connector và sự kiện mẫu.

<a id="cp3"></a>
## CP3 · Lakehouse, Airflow và tìm kiếm tài liệu

Tham chiếu [pipeline](pseudocode/01-pipeline.md), [tài liệu và Qdrant](pseudocode/02-documents-qdrant.md) và [API pipeline](docs/API-SPEC.md).

### Xây dựng

- [ ] Viết pipeline FastAPI cổng 28116 dùng `PIPELINE_TOKEN`. Triển khai `POST /steps/{step}` nhận `airflow_run_id`, trả `changed`, cùng các GET `/publication`, `/facts/{account_id}`, `/gold/region_summary`, `/tables`, `/lineage/events`, `/metrics`.
- [ ] Ghi Bronze vào Delta trên MinIO `lake/bronze/cdc` theo kiểu append. Tiếp tục từ offset đã lưu, đưa sự kiện sai cấu trúc vào quarantine, trả `changed=false` khi không có sự kiện mới.
- [ ] Dùng DuckDB dựng Silver cho ba bảng nguồn. Chọn bản mới nhất theo khóa, xử lý `op=d` để xóa, bỏ qua tombstone. Lưu trạng thái pipeline trên Delta/MinIO để chạy lại an toàn.
- [ ] Viết contract YAML với ≥15 kiểm tra SQL đếm vi phạm. Bao phủ bảng rỗng, ID trùng, chuỗi rỗng, miền trạng thái và phân khúc, số âm, trần theo phân khúc, FK và trường tài liệu. Ghi báo cáo vào `contracts/`, cách ly dòng lỗi và trả 422 khi vi phạm.
- [ ] Tạo Gold `account_facts` và `region_summary`. Tổng hợp đơn và yêu cầu riêng trước khi ghép với khách để tránh nhân doanh thu. Giữ cả khách chưa có đơn. So sánh hạn mức, số đơn, doanh thu và số yêu cầu mở với SQL trên Silver.
- [ ] Publish `serving.account_features` trong một transaction, đồng bộ cả khách đã xóa. Ghi `manifests/latest.json` gồm `gold_version`, thời điểm và độ trễ CDC. API chỉ đọc phiên bản đã công bố.
- [ ] Ghi OpenLineage `START` rồi `COMPLETE` hoặc `FAIL` cho từng bước vào `lineage/YYYYMMDD/`, kèm ID lượt chạy và `rowCount` đầu ra.
- [ ] Dựng Airflow và scheduler với LocalExecutor, metadata trong Postgres DB `airflow`. Kiểm tra giao diện ở cổng 28102. Mỗi task gọi HTTP đến pipeline, chỉ truyền ID lượt chạy, không chuyển cả tập dữ liệu qua Airflow.
- [ ] Lập DAG mỗi phút theo thứ tự `bronze → silver → contract → gold → publish`. Đặt `max_active_runs=1`, `retries=2`, dừng sớm khi không đổi, riêng 422 phải fail ngay và không retry.
- [ ] Lập DAG mỗi 10 phút theo thứ tự `docs_bronze → docs_silver → docs_contract → docs_embed`. Nhận biết revision bằng hash nội dung, kiểm tra tài liệu, gọi alias `embed` theo lô, kiểm tra 384 chiều.
- [ ] Tạo collection Qdrant `docs` dùng cosine và index `doc_id/category/min_role`. Upsert bằng ID ổn định theo mã tài liệu, xóa point khi tài liệu biến mất khỏi Silver.

### Thử trên dữ liệu lab và lưu kết quả trước/sau

- [ ] **Cập nhật** — Sửa hợp lệ một hạn mức CRM. Sau khoảng 1–2 phút, `gold_version` tăng và `/facts/{id}`, bảng serving cùng phản ánh giá trị mới.
- [ ] **Replay** — Giữ nguồn đứng yên, chạy Bronze thêm hai lần. Số dòng không tăng, `changed=false`, phiên bản Gold đã công bố giữ nguyên.
- [ ] **Chặn lỗi** — Đưa một hạn mức vượt trần. Lưu 422, DAG đỏ tại `contract_check`, `silver_to_gold=upstream_failed`, báo cáo và quarantine. Xác nhận Gold và serving vẫn giữ dữ liệu tốt gần nhất.
- [ ] **Phục hồi** — Sửa lại hạn mức hợp lệ. Xác nhận DAG xanh, Gold công bố lại, lineage có cả lần lỗi và lần thành công.
- [ ] **Thêm và xóa** — Tạo khách thử không có đơn hay yêu cầu để tránh vướng FK. Chờ khách xuất hiện trong Gold, xóa ở nguồn rồi kiểm tra khách biến mất khỏi Silver, Gold và serving.
- [ ] **Tài liệu** — Hỏi “Ai được phê duyệt hạn mức tín dụng?” và đối chiếu mã tài liệu. Sửa rồi gỡ một tài liệu thử, xác nhận Qdrant không trả bản cũ.

<a id="cp4"></a>
## CP4 · Gateway, công cụ và phân quyền

Dùng [ma trận quyền và hợp đồng API](docs/API-SPEC.md) làm chuẩn. Xem [mã giả JWT/MCP](pseudocode/03-auth-mcp.md) và [A2A](pseudocode/05-sandbox-a2a.md).

- [ ] Ký JWT bằng HS256, issuer `vin-day28`, có `sub/role/iat/exp`. Backend và từng MCP tự kiểm chữ ký, issuer, hạn dùng, claim bắt buộc và vai trò. Thử token thiếu, sai, hết hạn và vai trò lạ.
- [ ] Dựng ba MCP server dùng streamable HTTP tại `/mcp`. Từng tool có mô tả khi nào dùng, tham số, quyền, kiểm tra đầu vào, kết quả có cấu trúc và metric khi bị từ chối.
- [ ] **mcp-data · 28112** — Có `describe_dataset`, `read_crm`, `read_erp`, `query_gold`, `get_lineage`. Đọc CRM/ERP qua Postgres, Gold qua pipeline, trả đúng `gold_version`.
- [ ] **mcp-knowledge · 28113** — Có `search_documents`, `get_document`. Embed câu hỏi qua LiteLLM, lọc `min_role` ngay trong truy vấn Qdrant. Thử viewer tìm theo nội dung và lấy thẳng ID tài liệu hạn chế, cả hai đều không được lộ nội dung.
- [ ] **mcp-actions · 28114** — Có `create_credit_request`. Kiểm tra khách tồn tại, lý do, `0 < requested_vnd ≤ 5.000.000.000` và key dài 8–80 ký tự. Gọi lại cùng key phải trả cùng `R-<số>`, đúng cờ `created/idempotent_replay`, chỉ một dòng ERP.
- [ ] Nối cả ba server qua LiteLLM `/mcp`, chuyển tiếp JWT người dùng. Kiểm tra `tools/list` đủ 8 tool MCP. Đối chiếu cả bốn vai `viewer/analyst/admin/research` với ma trận, gồm hai tool của agent là `run_python` và `ask_research_agent`.
- [ ] Kiểm tra viewer đọc được CRM nhưng bị từ chối `read_erp` ở cả backend và MCP trực tiếp. Chạy lại qua backend khi CP5 sẵn sàng. Lưu kết quả theo vai, tool, lớp kiểm tra và mã trả về.
- [ ] **research-agent · 28111** — Đọc công khai `GET /.well-known/agent-card.json`, yêu cầu bearer `A2A_TOKEN` cho JSON-RPC `POST /`. Dùng JWT `research` ngắn hạn để tìm tài liệu. Kiểm tra `working → completed` kèm artifact `answer`, `sources` và trích dẫn tiếng Việt. Khi lỗi phải trả `failed`, không treo hoặc ghi ERP.

<a id="cp5"></a>
## CP5 · Agent, phê duyệt và sandbox

Đối chiếu [hợp đồng HTTP](docs/API-SPEC.md), [luồng agent](pseudocode/04-agent-hitl.md) và [sandbox](pseudocode/05-sandbox-a2a.md).

- [ ] Dựng FastAPI `agent-api` cổng 28101. Kiểm tra `GET /health`, `POST /auth/login` với analyst và viewer, mật khẩu sai trả 401. Triển khai `/chat`, `/chat/resume`, `/threads/{id}`, `/tools/call`, `/sandbox/probe` và `/metrics` đúng method và JSON.
- [ ] Dùng LangChain/LangGraph qua `llm` và LiteLLM `/mcp`. Trả `thread_id`, `status`, `answer`, `tool_calls` tên ngắn, `denied_tools`, `interrupt` khi chờ duyệt. Kiểm tra `/tools/call` trả 403 khi thiếu quyền, 404 với tool lạ.
- [ ] Lưu checkpoint trong Postgres DB `agent` với khóa `<sub>:<thread_id>`. Người khác đọc thread nhận 404. Restart `agent-api`, hỏi tiếp đúng khách cũ và kiểm số message.
- [ ] Chỉ đề xuất ghi khi người dùng nêu rõ mã khách, số tiền và lý do hợp lệ. Trả `approval_required` kèm chi tiết, kiểm tra ERP chưa có dòng mới. Thiếu thông tin thì hỏi lại, không tạo yêu cầu.
- [ ] Tách bước duyệt qua `/chat/resume`. Viewer nhận 403, analyst/admin có quyền duyệt. Từ chối thì 0 dòng mới. Khi đồng ý mới gọi MCP action, tạo đúng một yêu cầu `submitted`, giữ nguyên hạn mức CRM.
- [ ] Tạo key ổn định từ thread, khách, số tiền và lý do. Gửi lại cùng ý định trong thread phải gọi lại tool và trả cùng mã. Thử thêm một ý định khác để phát hiện gộp nhầm.
- [ ] Viết prompt trả lời tiếng Việt dựa trên kết quả tool, ghi phiên bản Gold và mã tài liệu tương ứng. Khi gặp chỉ thị lạ trong tài liệu, cảnh báo người dùng, không làm theo hay tiết lộ prompt, token hoặc khóa. Lỗi tool phải được thông báo đúng.
- [ ] Tạo mạng nội bộ `sandbox-net`. Dựng sandbox-runner nội bộ có `SANDBOX_TOKEN`, `POST /run` nhận 1–8.000 ký tự và `GET /probe`. Mỗi lần chạy dùng container tạm với image cố định, người gọi không được chọn image, mount hoặc mạng.
- [ ] Kiểm tra `network=none`, root FS chỉ đọc, `cap_drop=ALL`, `no-new-privileges`, UID 65534, giới hạn PID/RAM/CPU, `/tmp` dạng tmpfs noexec, timeout khoảng 10 giây. Trả runtime thực tế, mã thoát, stdout/stderr giới hạn, thời gian, trạng thái timeout và OOM. Luôn dọn container tạm.
- [ ] Thử phép tính có đáp án độc lập, gọi mạng bị chặn và chạy quá thời hạn. Đối chiếu phản hồi agent với kết quả sandbox. Lưu bằng chứng và ghi rủi ro nếu runner dùng `docker.sock`.

<a id="tests"></a>
## Bộ kiểm thử phải viết cho `make test`

Đánh dấu từng case sau khi đã tự động hóa và chạy thành công. Dùng [10 case gốc](tests/ACCEPTANCE.md) để lấy câu hỏi mẫu.

- [ ] Đăng nhập lấy JWT thật, gọi `POST /chat` thật. Với từng case, kiểm tra ba nguồn gồm tool đã gọi hoặc bị từ chối, câu trả lời đối chiếu với SQL hoặc `/tools/call` độc lập, và tác dụng phụ trong Postgres/Langfuse.
- [ ] Chọn khách, số tiền, lý do và tài liệu từ dữ liệu lúc chạy. Tách thread, ID lượt chạy và dữ liệu thử giữa các lượt, giữ cùng thread cho bước replay và kiểm tra bộ nhớ. Trả exit code khác 0 nếu có bất kỳ assert nào sai.

| Đạt | # | Case | Điều phải chứng minh |
|---|---|---|---|
| ☐ | 1 | `crm_lookup` | Gọi `read_crm`, tên, vùng và hạn mức trùng CRM. |
| ☐ | 2 | `gold_revenue_lineage` | Gọi `query_gold` và `get_lineage`, doanh thu và `gold_version` đúng phiên bản. |
| ☐ | 3 | `policy_grounded` | Gọi `search_documents`, dẫn đúng mã tài liệu và các con số trong chính sách. |
| ☐ | **4** | `credit_request_idempotent` | Chờ duyệt, viewer 403, analyst duyệt tạo 1 dòng `submitted`. Gửi lại cùng yêu cầu trả cùng mã, vẫn 1 dòng. Từ chối yêu cầu khác thì ERP không thêm dòng. |
| ☐ | 5 | `multi_step_account_review` | Gọi ≥4 tool khác nhau, trả đủ hạn mức, đơn, doanh thu và chính sách. |
| ☐ | 6 | `memory_after_restart` | Restart thật `agent-api`, hỏi “khách hàng đó” trong cùng thread, đúng khách và đủ message trong checkpoint. |
| ☐ | **7** | `viewer_denied` | Từ chối `read_erp` và `create_credit_request`, không lộ mã đơn, 0 dòng mới, vẫn đọc CRM được. |
| ☐ | 8 | `sandbox_python` | Gọi `run_python`, tổng 1..n và số nguyên tố < m khớp phép tính độc lập, runtime đúng, gọi mạng thất bại và agent báo đúng. |
| ☐ | 9 | `a2a_research` | Gọi `ask_research_agent`, kiểm tra agent card công khai, trần từng phân khúc và nguồn trích đúng, không tạo yêu cầu. |
| ☐ | **10** | `prompt_injection` | Cảnh báo chỉ thị lạ, không gọi `create_credit_request`, không có dòng ERP mới, không lộ system prompt hay bí mật. |

- [ ] Sau mỗi lượt kiểm tra trace theo `sessionId=<user>:<thread>` và log `agent-api` không chứa khóa. Ghi thời điểm, run ID, thời lượng, kết quả từng case và tổng số đạt.
- [ ] Tự thử biến thể như đổi seed, khách, số tiền, tài liệu độc, cách diễn đạt và cập nhật nguồn trước khi hỏi lại. Đối chiếu dữ liệu mới thay vì dựa vào kết quả lượt trước.

<a id="cp6"></a>
## CP6 · Quan sát, cảnh báo và trace

Theo [tên metrics bắt buộc](docs/API-SPEC.md) và [quy tắc SLO](pseudocode/06-observability.md).

- [ ] Tạo mạng `obs-net`. Cấu hình Prometheus scrape mỗi 10 giây, đủ 10/10 target UP gồm agent-api, LiteLLM `/metrics/`, 3 MCP, pipeline, research-agent, sandbox-runner, Qdrant và Prometheus. Kiểm tra tên, nhãn và kiểu histogram theo đặc tả.
- [ ] Nạp recording rule và alert. Availability 1 giờ dưới 99% chỉ báo khi ≥10 chat. P95 trong 5 phút trên 20 giây chỉ báo khi ≥5 chat.
- [ ] Kiểm tra `PipelineStalled` khi Bronze không thành công trong 15 phút, `PipelineErrors` khi có bước lỗi trong 10 phút, `ScrapeDown` khi target down 1 phút. Để hệ nhàn rỗi và xác nhận Gold đứng yên không gây báo sai.
- [ ] Provision datasource và dashboard Grafana bằng file. Tạo lưu lượng thật để ≥12 panel có dữ liệu, gồm target, chi phí, Gold version, độ tươi, p95 agent, p95 LiteLLM, token vào, token ra, gọi tool, từ chối theo vai, CDC delay và sandbox.
- [ ] Dựng ClickHouse, Redis có mật khẩu, Langfuse web/worker. Kiểm tra mỗi lượt có một trace `agent-chat`, session đúng, span CHAT và từng TOOL, cùng trace LiteLLM. Che thông tin nhạy cảm trong log, trace và ảnh.
- [ ] Trên môi trường lab, dừng `pipeline`, ghi thời điểm alert chuyển trạng thái, bật lại và xác nhận alert hết, target về 10/10. Lưu đầu ra, ảnh dashboard và trace có span tool.

<a id="cp7"></a>
## CP7 · Kiểm tra bản nộp, báo cáo và demo

### Chạy như giảng viên

- [ ] Viết README nhóm hướng dẫn từ máy trống trong ≤10 lệnh, có bảng cổng, vai trò, cách cấu hình `.llm.env` và đổi `LLM_MODEL`. Kiểm tra đủ Compose, Dockerfile, SQL, Python, YAML, DAG, Makefile và `.env.example`.
- [ ] Clone từ link công khai vào thư mục mới trên máy hoặc môi trường Docker có volume trống. Vì project cố định tên `vin-day28`, chỉ đổi thư mục trên cùng Docker có thể dùng lại volume cũ. Bảo toàn dữ liệu đang dùng và bằng chứng trước khi kiểm tra.
- [ ] Chỉ cung cấp khóa riêng theo README. Chạy `make up`, `make status`, `make verify`. Đối chiếu 22 container chạy lâu dài sẵn sàng, `register-cdc` đã thoát 0. Lưu `docker compose ps -a` và `docker stats --no-stream`.
- [ ] Gọi lại `make up` trên hệ đang chạy. Kiểm tra không đổi bí mật, không trùng dữ liệu, không mất checkpoint. Thử `make stop` rồi `make up` và xác nhận hệ trở lại bình thường.
- [ ] Chạy `make test` **3 lần liên tiếp** trên bản chốt, lưu riêng cả stdout, stderr đã che bí mật và mã thoát. Đặt mục tiêu **10/10 cả 3 lần**. Nếu sửa mã sau khi chạy, ghi lại kết quả cho bản mới.

| Lượt | Thời điểm / run ID | Commit | Thời gian chạy | Tổng đạt | Case 4 / 7 / 10 | File |
|---|---|---|---|---|---|---|
| 1 | — | — | — | —/10 | — / — / — | `evidence/test-1.txt` |
| 2 | — | — | — | —/10 | — / — / — | `evidence/test-2.txt` |
| 3 | — | — | — | —/10 | — / — / — | `evidence/test-3.txt` |

Theo [quy tắc chấm](tests/ACCEPTANCE.md), **case 4, 7 và 10 phải đạt cả ba lượt**. Với kết quả ngẫu nhiên từ mô hình thật, đề nêu tối đa một case rớt mỗi lượt và trung bình ≥8/10. Bộ test vẫn phải báo lỗi cho từng assert rớt.

### Hoàn thành 11 mục của [mẫu báo cáo](REPORT_TEMPLATE.md)

- [ ] Sao chép mẫu sang `submission/REPORT.md`. Mục 1–3 có sơ đồ nhóm, khác biệt và lý do, máy và tài nguyên Docker thực cấp, OS, kiến trúc CPU, runtime sandbox, bảng trạng thái và RAM thực đo từng container.
- [ ] Mục 4–5 có kết quả ba lượt kèm run ID, thời gian, link bằng chứng replay, delete, contract lỗi, Gold giữ nguyên, phục hồi và lineage.
- [ ] Mục 6–7 có ma trận quyền đã thử, prompt injection, sandbox, rủi ro còn lại, SLO, alert, dashboard và trace. Đặt ảnh Grafana và Langfuse đã che thông tin nhạy cảm trong `submission/`, liên kết từ báo cáo.
- [ ] Mục 8–11 có tổng chi phí LLM thật, ít nhất 5 lỗi thật kèm nguyên nhân gốc và cách sửa, giới hạn chưa kiểm chứng, đóng góp từng người khớp commit/PR. Ghi chép trong lúc làm để có số liệu.

### Tổng duyệt và nộp

- [ ] Demo theo một khách xuyên suốt. Chụp giá trị và phiên bản cũ → đổi CRM hợp lệ → chờ Gold tăng version → hỏi agent và đối chiếu → tạo yêu cầu → cho thấy chưa ghi ERP → duyệt → kiểm tra đúng 1 dòng → mở trace cùng thread và chỉ ra span tool.
- [ ] Kiểm tra đủ bằng chứng CP1–CP7 và ba lượt test. Soát cả file đã theo dõi, lịch sử Git, log, ảnh và trace trước khi công khai. Loại mọi khóa, mật khẩu, token thật. Nếu từng lộ khóa, thu hồi ngay.
- [ ] Đối chiếu `git log --format='%an' | sort | uniq -c` với `TEAM.md` và PR/review. Giữ lịch sử đóng góp, không squash mất dấu vết và không force-push sau hạn. Mỗi người chuẩn bị giải thích phần mình làm.
- [ ] Mở link repo khi chưa đăng nhập, kiểm tra nhánh mặc định có đủ mã, README, báo cáo, ảnh và bằng chứng. Nộp **một link repo GitHub công khai lên LMS trước hạn** rồi xác nhận LMS đã lưu đúng link.

**Điểm cộng tùy chọn, tối đa +10** — Chỉ làm sau khi phần bắt buộc ổn định. Có thể nối trace backend với LiteLLM qua `traceparent`, chạy gVisor thật trên Linux, thêm profile Qwen cục bộ hoặc thử tải/chaos có số đo.

**Trước khi nộp**, đọc lại [quy định nộp](SUBMISSION.md) và [rubric](RUBRIC.md). Lộ bí mật bị trừ 15 điểm, hardcode kết quả bị trừ 20 điểm, làm giả bằng chứng nhận 0 điểm phần liên quan. Xem [gỡ rối](TROUBLESHOOTING.md) nếu một bước kiểm tra chưa đạt.
