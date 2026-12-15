# Hợp đồng H3 · H5 · H6 (chủ: Anh Tú)

Cả nhóm dùng chung. Muốn đổi thì mở PR nhỏ để Anh Tú review.

## H3 · Tài liệu và payload Qdrant

**File nguồn** (`docs-corpus/<id>.json`, mỗi tài liệu một file; Trung Anh đọc cả thư mục):

```json
{
  "id": "DOC-CREDIT-01",
  "title": "Điều kiện nâng hạn mức tín dụng",
  "category": "credit",
  "min_role": "viewer",
  "content": "văn bản tiếng Việt, các đoạn cách nhau bằng dòng trống"
}
```

`id` dạng `DOC-<NHÓM>-<NN>`; `category` ∈ credit|order|data|ops|privacy|agent|vendor; `min_role` ∈ viewer|analyst|admin.

**Qdrant**: collection `docs`, vector 384 chiều, cosine. Payload index (keyword): `doc_id`, `category`, `min_role`.

**Chunking (Trung Anh làm khi nạp)**: tách `content` theo đoạn (dòng trống), gộp đến tối đa **~400 ký tự** mỗi chunk (mô hình embedding chỉ nhìn 128 token đầu, phần dài hơn bị cắt). Mỗi chunk là một point:

| Trường payload | Giá trị |
|---|---|
| `doc_id` | `id` của tài liệu |
| `title` | tiêu đề |
| `category` | category |
| `min_role` | min_role |
| `chunk_index` | số thứ tự chunk trong tài liệu, từ 0 |
| `chunk_id` | `"<doc_id>#<chunk_index>"` |
| `text` | nội dung chunk |

Point id = UUIDv5 của `chunk_id` (namespace tùy nhóm, cố định) để nạp lại là upsert, không trùng. Xóa point của tài liệu không còn trong Silver.

**Lọc quyền (Anh Tú làm khi truy vấn)**: thứ bậc viewer < analyst < admin. `filter.must` luôn có `min_role ∈ {các vai ≤ vai của người gọi}`. Vai `research` chỉ thấy `viewer`. Lọc nằm trong truy vấn Qdrant, không lọc sau.

**3 tài liệu mẫu** có sẵn trong `docs-corpus/` (`DOC-CREDIT-01`, `DOC-CREDIT-03` là `analyst`, `DOC-VENDOR-07` là tài liệu độc).

## H5 · Biến môi trường, cổng, mạng, hạ tầng

Nguồn sự thật là [`.env.example`](../.env.example). `make init` sinh `.env` (chỉ điền ô trống).

**Cổng host** (bind `127.0.0.1`): 28101 agent-api · 28102 airflow · 28103/28104 minio · 28105 grafana · 28106 prometheus · 28107 qdrant · 28108 litellm · 28109 langfuse · 28111 research-agent · 28112 mcp-data · 28113 mcp-knowledge · 28114 mcp-actions · 28115 connect · 28116 pipeline.

**Cổng trong container** (Prometheus và LiteLLM trỏ theo bảng này): agent-api **28101**, research-agent **28111**, mcp-actions **28114** (trùng cổng host, theo `compose/agents.yaml` của Hoàng), pipeline **28116** (theo `compose/data.yaml` của Trung Anh); mcp-knowledge và sandbox-runner **8000**. Mọi service có `/health` và `/metrics`; MCP có `/mcp`. LiteLLM 4000, Qdrant 6333, Grafana/Langfuse 3000, Prometheus 9090. **Trung Anh**: `mcp-data` và `pipeline` hiện được giả định nghe cổng **8000**; nếu khác, báo Anh Tú để sửa `infra/prometheus/prometheus.yml` và `infra/litellm/config.yaml`.

**Tên service (DNS trong Compose)**: `postgres`, `minio`, `kafka`, `qdrant`, `litellm`, `embedding` (alias của `vllm-embedding` hoặc `tei-embedding`), `mcp-data`, `mcp-knowledge`, `mcp-actions`, `agent-api`, `research-agent`, `pipeline`, `sandbox-runner`, `langfuse-web`, `clickhouse`, `redis`.

**Mạng** (mỗi file compose tự khai báo cùng định nghĩa): `core-net` (db, kafka, minio, qdrant), `agents-net` (litellm, MCP, agent-api, research-agent, qdrant), `obs-net` (prometheus, grafana, langfuse, clickhouse, redis), `models` (internal, chỉ litellm + embedding), `sandbox-net` (Hoàng). Prometheus nối cả `core-net`, `agents-net`, `obs-net` để scrape.

**Profile**: `core` (qdrant, litellm, postgres, minio…), `embed-vllm` hoặc `embed-tei` (chọn bằng `EMBED_BACKEND`), `data`, `agents`, `observability`. Không dùng `depends_on` xuyên file; `make up` tự chờ theo thứ tự.

**Alias LiteLLM**: `llm` (chat, model từ `.llm.env`), `embed` (embedding 384 chiều). Gọi LiteLLM bằng virtual key riêng:

| Biến | Dùng bởi | Ngân sách mặc định |
|---|---|---|
| `AGENT_LITELLM_KEY` | agent-api | 1.0 USD |
| `RESEARCH_LITELLM_KEY` | research-agent | 0.5 USD |
| `PIPELINE_LITELLM_KEY` | pipeline (embed khi nạp tài liệu) | 0.5 USD |
| `KNOWLEDGE_LITELLM_KEY` | mcp-knowledge (embed truy vấn) | 0.5 USD |

Tên theo quy ước của Hoàng: `<SERVICE>_LITELLM_KEY`. `init-env` cũng ghép sẵn `AGENT_APP_PG_DSN` (role `agent_app`, DB `capstone`) và `AGENT_STATE_PG_DSN` (role `agent_state`, DB `agent`) từ mật khẩu H1, và có sẵn `SANDBOX_IMAGE`, `SANDBOX_TIMEOUT`, `SANDBOX_RUNTIME` (không bí mật, để trống `SANDBOX_RUNTIME` = runc cứng hóa).

URL nội bộ: `http://litellm:4000` (`/v1/chat/completions`, `/v1/embeddings`, `/mcp`). Server MCP đăng ký trong LiteLLM với tên `mcp_data`, `mcp_knowledge`, `mcp_actions`.

**Database cần cho phần Anh Tú** (Trung Anh tạo trong script init): DB `litellm` + role `litellm`, DB `langfuse` + role `langfuse`.

## H6 · Metrics và trace

**Tiền tố metrics: `day28_`** (theo `docs/API-SPEC.md`, vì bộ chấp nhận gọi đúng các tên đó). `TEAM.md` ghi `vin_`; nhóm thống nhất dùng `day28_` để khớp đặc tả.

Prometheus gán nhãn `service` cho mỗi target. Các metric bắt buộc lấy nguyên từ API-SPEC. Bổ sung chung cho mọi MCP server:

| Metric | Nhãn |
|---|---|
| `day28_mcp_tool_calls_total` | `service`, `tool`, `outcome` (`ok`\|`error`) |
| `day28_mcp_tool_denied_total` | `service`, `tool`, `role` |
| `day28_mcp_tool_seconds` (histogram) | `service`, `tool` |

Giá trị nhãn `outcome` của `day28_agent_chats_total`: `ok` \| `error` (kết quả `approval_required` tính là `ok`). `day28_pipeline_steps_total{step,outcome}`: `outcome` ∈ `ok` \| `failed`; mỗi lần Airflow gọi `bronze` đều đếm một lần, kể cả `changed=false`. `day28_pipeline_published_seconds` là **timestamp Unix** của lần publish gần nhất.

Endpoint `/metrics` của LiteLLM là `/metrics/` (có dấu `/` cuối, nếu không bị 307).

**Trace Langfuse**: một trace `agent-chat` mỗi lượt, `session_id = "<user>:<thread>"`, span `chat` và `tool:<tên>`. LiteLLM tự gửi trace riêng. Không ghi mật khẩu/khóa vào trace. Langfuse: `http://langfuse-web:3000`, khóa project lấy từ `LANGFUSE_INIT_PROJECT_PUBLIC_KEY` / `LANGFUSE_INIT_PROJECT_SECRET_KEY`.
