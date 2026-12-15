# Giao diện CP0–CP3 cho người làm CP4–CP7

Phần nền (CP0–CP3) đã dựng sẵn trong `compose.yaml`. Người làm CP4+ chỉ **thêm service** vào file này (profile `agents` hoặc `observability`), không đổi tên/cổng của service có sẵn.

## Chạy

```bash
make init-env      # sinh .env (secret ngẫu nhiên), không ghi đè giá trị đã có
cp .llm.env.example .llm.env && chmod 600 .llm.env   # điền LLM_API_KEY, LLM_MODEL
make up            # models + build + up + chờ sẵn sàng (idempotent)
make verify        # CP1–CP3, ghi evidence/cp1-core.txt, cp2-cdc.txt, cp3-lakehouse.txt
make up PROFILES=core,data   # chỉ bật phần nền nếu máy yếu
```

## Khác biệt so với đặc tả (ghi vào báo cáo)

| Đặc tả | Thực tế | Lý do |
|---|---|---|
| `vllm-embedding` (vLLM CPU, ~3,5 GiB) | service `embedding` = Text Embeddings Inference `cpu-1.8`, cùng mô hình `paraphrase-multilingual-MiniLM-L12-v2`, 384 chiều, giao thức OpenAI `/v1/embeddings` | máy nhóm chỉ ~9 GiB RAM cho WSL; đặc tả cho phép thay bằng máy chủ embedding OpenAI-compatible |
| MinIO | service tên `minio` nhưng image `chrislusf/seaweedfs:4.54` (S3 ở `minio:9000`) | MinIO đã gỡ image cộng đồng khỏi Docker Hub; giữ tên `minio` để không ai phải sửa cấu hình |
| `confirmed_total_vnd` tự chọn | tổng `amount_vnd` các đơn `confirmed` **và** `paid` | đơn paid là đơn đã xác nhận rồi thanh toán |

## Service, cổng, mạng

| Service | Trong mạng Docker | Host | Mạng |
|---|---|---|---|
| postgres | `postgres:5432` | không | core-net |
| minio (SeaweedFS S3) | `minio:9000` | 28103 (S3), 28104 (filer UI) | core-net |
| qdrant | `qdrant:6333` (header `api-key: $QDRANT_API_KEY`) | 28107 | core-net, agents-net |
| embedding (TEI) | `embedding:80` | không | models (internal) |
| litellm | `litellm:4000` | 28108 | core-net, agents-net, models |
| kafka | `kafka:9092` | không | core-net |
| connect (Debezium) | `connect:8083` | 28115 | core-net |
| pipeline | `pipeline:8080` (Bearer `$PIPELINE_TOKEN`) | 28116 | core-net, agents-net |
| airflow / airflow-scheduler | `airflow:8080` (user `admin` / `$AIRFLOW_ADMIN_PASSWORD`) | 28102 | core-net |

Mạng `obs-net`, `sandbox-net` (internal) đã khai báo sẵn, chưa ai dùng. Prometheus của người 3 cần gắn thêm `core-net`/`agents-net` để scrape. Job chạy một lần: `minio-init`, `litellm-init`, `seed`, `register-cdc` (thoát mã 0 là đúng).

## Biến môi trường dùng chung (`.env`)

- Postgres: user DB đã có sẵn, mật khẩu trong `.env`.
  - `agent_app` / `APP_DB_PASSWORD`: đọc `crm.*`, `erp.*`, `serving.*`; **chỉ INSERT** `erp.credit_requests` (dùng cho mcp-data, mcp-actions).
  - `agent_state` / `AGENT_DB_PASSWORD`: chủ DB `agent` (checkpoint LangGraph).
  - `langfuse` / `LANGFUSE_DB_PASSWORD`: chủ DB `langfuse`. `litellm` / `LITELLM_DB_PASSWORD`: chủ DB `litellm`.
- LiteLLM virtual key (tạo sẵn bởi `litellm-init`, giá trị nằm trong `.env`):
  `AGENT_LLM_KEY` (llm+embed, 1.0 USD), `RESEARCH_LLM_KEY` (llm+embed, 0.5 USD), `KNOWLEDGE_LLM_KEY` (embed, 0.1 USD), `PIPELINE_LLM_KEY` (embed, 0.1 USD).
- Đã sinh sẵn cho CP4+: `JWT_SECRET`, `SANDBOX_TOKEN`, `A2A_TOKEN`, `ANALYST_PASSWORD`, `VIEWER_PASSWORD`.
  Thêm biến mới: thêm tên vào `.env.example` (để trống nếu là secret) rồi `make init-env`.

## Dữ liệu

- `erp.credit_requests.id` của dữ liệu mẫu là `R-100001..R-100300`; mcp-actions suy ra `R-<số>` từ `idempotency_key` nên chọn dải khác (ví dụ số từ hash, >= 10^7) để không đụng.
- Xóa khách cascade xóa đơn và yêu cầu (FK `ON DELETE CASCADE`).
- `updated_at` tự cập nhật bằng trigger khi UPDATE.

## API pipeline (cho mcp-data)

Mọi đường dẫn trừ `/health`, `/metrics` cần `Authorization: Bearer $PIPELINE_TOKEN`.

| Path | Trả về |
|---|---|
| `GET /publication` | `{gold_version, region_summary_version, bronze_version, published_at, published_ms, cdc_delay_seconds, ...}` |
| `GET /facts/{account_id}` | `{gold_version, published_at, account_id, display_name, region, segment, status, credit_vnd, confirmed_orders, confirmed_total_vnd, total_orders, open_requests, updated_at}`, 404 nếu không có; luôn đọc ở phiên bản **đã công bố** |
| `GET /gold/region_summary` | `{gold_version, published_at, rows:[{region, accounts, active_accounts, total_credit_vnd, confirmed_orders, confirmed_total_vnd, open_requests}]}` |
| `GET /lineage/events?limit=` | `{events:[OpenLineage RunEvent]}` mới nhất trước, `outputs[].outputFacets.outputStatistics.rowCount` |
| `GET /tables` | version/rows từng bảng Delta |
| `GET /contracts/latest?scope=core\|docs` | báo cáo contract gần nhất |
| `POST /steps/{step}` | Airflow gọi; 422 = vi phạm contract, 409 = chặn vì contract chưa đạt |
| `GET /metrics` | `day28_pipeline_steps_total{step,outcome}`, `day28_pipeline_gold_version`, `day28_pipeline_published_seconds`, `day28_pipeline_cdc_delay_seconds`, `day28_pipeline_step_last_run_seconds{step}` (nhịp tim cho alert độ tươi), `day28_pipeline_contract_failures_total{scope}` |

## Qdrant (cho mcp-knowledge)

Collection `docs`, vector 384 chiều cosine, point id = uuid5(`vin-day28/<doc_id>`).
Payload: `doc_id, title, category, min_role, content, revision`; có payload index keyword `doc_id, category, min_role`.
Lọc vai trò **trong truy vấn**: `filter.must = [{key: "min_role", match: {any: <vai trò được phép>}}]`,
với viewer -> `[viewer]`, analyst -> `[viewer, analyst]`, admin -> cả ba, research -> `[viewer]`.
Embed câu hỏi: `POST http://litellm:4000/v1/embeddings {"model":"embed","input":[...]}` với `KNOWLEDGE_LLM_KEY`.
Ví dụ tham chiếu: `services/pipeline/vinpipe/docs.py` hàm `search`.
