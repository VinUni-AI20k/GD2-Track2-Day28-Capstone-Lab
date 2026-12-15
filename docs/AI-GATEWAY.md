# Phần 2 · Cổng AI

LiteLLM v1.111.0 chạy một worker, giới hạn 2 GiB, nghe tại `127.0.0.1:28108`. Trong Compose dùng `http://litellm:4000`. PostgreSQL 16 lưu chính sách, ngân sách và chi phí trong DB `litellm`. Cổng AI chỉ đảm nhiệm định tuyến. Agent vẫn phải kiểm quyền và chờ người duyệt trước khi gọi công cụ ghi. Từng MCP phải tự kiểm JWT và tham số.

## Chạy trên máy mới

Cần Python 3.11+, Docker Compose hỗ trợ `env_file.format: raw` (2.30+) và Make. Trên Windows có thể thay `make gateway-up` bằng `python infra/litellm/gateway.py up`, tương tự với `init`, `lab`, `lab-stop`, `verify`, `status` và `stop`. Không cần cài gói Python ngoài thư viện chuẩn.

### Kiểm thử độc lập, không cần API key

```sh
make gateway-test
make gateway-lab
make gateway-lab-stop
```

Lab có project `vin-day28-gateway-lab`, volume và thư mục `.work/gateway-lab/` riêng. Docker chạy LiteLLM và PostgreSQL thật. Một container Python mô phỏng chat, embedding, ba MCP và nơi nhận OTLP. Mỗi MCP đòi giá trị giả lập khác nhau để kiểm tra chuyển tiếp header. Lệnh lab chạy lại được, trả mã khác 0 khi kiểm tra lỗi. Lab dùng chung cổng 28108 với cấu hình thật, cần dừng một bên trước khi bật bên kia.

Kết quả lab chỉ xác minh tích hợp của gateway. Không dùng số liệu từ lab làm kết quả chấm CP1, CP4, CP6 hoặc thay cho 10 bài kiểm thử của hệ thống.

### Chạy với mô hình và dịch vụ thật

1. Chạy `make gateway-init` ở thư mục gốc. Script bổ sung giá trị ngẫu nhiên còn thiếu cho PostgreSQL và LiteLLM trong `.env`. Giữ nguyên file và volume khi khởi động lại.
2. Trong `.llm.env` đặt `LLM_MODEL` có tiền tố provider và `LLM_API_KEY` của nhóm. Xem [.llm.env.example](../.llm.env.example). Có thể chọn `openai/gpt-4o-mini` hoặc `openrouter/<tổ-chức>/<model>`. Mỗi dòng dùng dạng `TÊN=giá_trị` không có dấu nháy. Chỉ container LiteLLM nhận file này.
3. Khi có Langfuse, đặt cả `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` và nếu cần `LANGFUSE_HOST` trong `.env`. Mặc định host là `http://langfuse-web:3000`. Thiếu cả hai khóa thì tắt xuất trace. Chỉ có một khóa thì báo lỗi cấu hình.
4. Chạy `make up` hoặc `make gateway-up`. Kiểm tra bằng `make gateway-status`. Lần đầu có thể mất vài phút do tải image và khởi tạo schema.
5. Khi các upstream đã sẵn sàng, chạy `make gateway-verify`. Lệnh gửi hai yêu cầu chat có thể tính phí và hai lô embedding. Để kiểm tra cả MCP, cung cấp JWT analyst còn hiệu lực qua biến môi trường tiến trình `GATEWAY_ANALYST_JWT`. Nếu thiếu, bước MCP báo SKIP. Không đưa JWT vào Git hay bằng chứng.

`make gateway-stop` chỉ dừng LiteLLM, giữ PostgreSQL cho các module khác. Để quay lại phiên bản trước, khôi phục cấu hình đã kiểm chứng qua Git rồi chạy lại `make gateway-up`. Giữ nguyên volume, salt và thông tin DB. Trước khi hạ phiên bản image có thay đổi schema cần kiểm tra tính tương thích của DB và bản sao lưu.

## Bàn giao cho các thành viên

| Module | Đường gọi hoặc tên Docker | Điều cần thống nhất |
|---|---|---|
| Agent | `POST /v1/chat/completions` | Model `llm`, hỗ trợ tool calling và tiếng Việt |
| Pipeline và MCP Knowledge | `POST /v1/embeddings` | Model `embed`, input dạng danh sách, 384 chiều mỗi vector |
| Mô hình | `http://vllm-embedding:8000/v1` | Mạng nội bộ `models`, served model `embed`, giá token 0 |
| MCP | `POST /mcp` | Ba server trên `agents-net`, Streamable HTTP |
| Quan sát | `GET /metrics/` | Dùng dấu gạch chéo cuối và token riêng |
| Langfuse | `langfuse-web:3000` | Cùng mạng `obs-net`, callback `langfuse_otel` |
| Platform | `postgres:5432` | Cùng mạng `core-net`, chưa publish cổng PostgreSQL |

Các cổng nội bộ 8000 là quy ước tích hợp đề xuất. Nếu nhóm chọn cổng khác, sửa [config.yaml](../infra/litellm/config.yaml) rồi chạy lại gateway-up. LiteLLM cần truy cập được cả ba hostname `mcp-data`, `mcp-knowledge`, `mcp-actions` ở đường dẫn `/mcp`. Trên host các cổng theo đề bài vẫn là 28112, 28113 và 28114.

### Khóa dành cho dịch vụ

| Tệp dưới `.work/gateway/` | Model | Ngân sách USD | MCP |
|---|---|---:|---|
| agent-api.env | llm | 1.00 | Cả 3 |
| research-agent.env | llm | 0.50 | mcp_knowledge |
| pipeline.env | embed | 0.10 | Không |
| mcp-knowledge.env | embed | 0.10 | Không |
| prometheus.token | Không gọi mô hình | — | Không |

Hai hạn mức embedding là lựa chọn của nhóm triển khai, chi phí embedding cục bộ được khai báo bằng 0. Ngân sách tích lũy theo khóa, không tự đặt lại khi khởi động. Sửa `POLICIES` trong [gateway.py](../infra/litellm/gateway.py) để điều chỉnh. Khi thêm dịch vụ vào Compose, chạy bước gateway-up trước khi tạo container tiêu thụ khóa. Mỗi dịch vụ chỉ nạp tệp tương ứng, ví dụ

```yaml
services:
  agent-api:
    env_file:
      - path: ./.work/gateway/agent-api.env
        required: false
```

Dùng `required: false` để Compose đọc được cấu hình khi chưa tạo khóa. Chỉ khởi động Agent sau khi gateway-up thành công. Tệp chứa biến `LITELLM_API_KEY`. Chat và embedding gửi `Authorization: Bearer <LITELLM_API_KEY>`.

### MCP

Theo [hướng dẫn LiteLLM MCP](https://docs.litellm.ai/docs/mcp_config_reference), khi mở phiên MCP, gửi khóa của dịch vụ qua `x-litellm-api-key`. Gắn JWT của người dùng hiện tại vào header riêng cho từng MCP mà dịch vụ được phép gọi.

```text
x-litellm-api-key: Bearer <virtual-key>
x-mcp-mcp_data-authorization: Bearer <JWT>
x-mcp-mcp_knowledge-authorization: Bearer <JWT>
x-mcp-mcp_actions-authorization: Bearer <JWT>
```

Research Agent chỉ gửi header cho `mcp_knowledge` kèm JWT vai trò research. Agent API ánh xạ tên đầy đủ như `mcp_data-read_crm` sang `read_crm` khi trả lời client. [verify.py](../infra/litellm/verify.py) minh họa initialize, tools/list và gọi công cụ chỉ đọc.

### Quan sát

Mount riêng `.work/gateway/prometheus.token` vào container Prometheus ở đường dẫn bên dưới, chỉ đọc và cấp quyền đọc cho đúng user của Prometheus. Thêm job này vào `scrape_configs` theo [hướng dẫn metrics](https://docs.litellm.ai/docs/proxy/prometheus).

```yaml
- job_name: litellm
  scrape_interval: 10s
  metrics_path: /metrics/
  authorization:
    type: Bearer
    credentials_file: /run/secrets/litellm-metrics
  static_configs:
    - targets: ["litellm:4000"]
```

Khi chạy thật, kiểm tra target UP và trace LLM trong giao diện Langfuse. Việc đẩy OTLP tới đầu nhận mô phỏng chưa xác nhận Langfuse đã lập chỉ mục. Không ghi log token hay nội dung file môi trường. Với model lạ, kiểm tra giá trên LiteLLM trước khi dựa vào ngân sách. Dữ liệu chi phí có thể ghi trễ khoảng một phút.

### Tích hợp PostgreSQL

[init.sql](../infra/litellm/init.sql) tạo role và database riêng khi volume trống. Với PostgreSQL chung đã có dữ liệu, nhóm Platform cần đưa bước tạo role và DB vào migration nếu chưa có. Không xóa volume để chạy lại script. `make up` hiện chỉ dựng phần Cổng AI, cần ghép thêm các bước khác khi nhóm tích hợp toàn hệ thống.
