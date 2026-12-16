## 8. Chi phí LLM

Chi phí do LiteLLM ghi theo từng virtual key và từng lời gọi, đo ngày 16/12/2026 trên hai máy. `embed` chạy cục bộ nên chi phí 0.

### Mô hình đã dùng

| Giai đoạn | Máy | Mô hình `llm` | Nhà cung cấp | Kết quả |
|---|---|---|---|---|
| CP1 đến CP4 | Anh Tú | `claude-haiku-4.5` | OpenRouter | Kiểm hạ tầng, 56 yêu cầu |
| Thử mô hình miễn phí | Anh Tú | `openai/gpt-oss-120b`, `qwen3.8-27b` | Groq | gpt-oss-120b đạt #4, #7, #9, #10 nhưng rớt #2, #3, #5, #8; qwen3.8-27b làm #4 chập chờn |
| Thử mô hình miễn phí | Anh Tú | `qwen3.8-max:free`, `qwen3.7-max:free` | Cổng bên thứ ba | 8/10 ca; ca an toàn #7 rớt 4/4 lần vì sinh sai tham số công cụ; không chọn |
| Thử mô hình miễn phí | Hoàng | `nemotron-3-ultra-550b-a55b:free` | OpenRouter | 9/10 ca, sau đó hết 50 lượt gọi mỗi ngày |
| Kiểm chéo | Anh Tú | `claude-haiku-5-5` | Anthropic API | 10/10 ca, 1 lượt (`evidence/cp7-make-test-20261216-151101.txt`) |
| **Ba lượt `make test` để nộp** | Hoàng | **`claude-haiku-4-5-20251001`** | Một máy chủ LiteLLM khác | **10/10 × 3** (mục 4) |

### Chi tiêu

LiteLLM tính mọi mô hình của alias `llm` theo giá Claude Haiku 4.5 khai báo trong `infra/litellm/config.yaml` (1 USD mỗi triệu token vào, 5 USD mỗi triệu token ra). Vì vậy mô hình miễn phí vẫn bị tính tiền trong sổ của LiteLLM.

**Máy Anh Tú**

| Mô hình | Yêu cầu | Token vào | Token ra | Chi LiteLLM ghi (USD) | Chi phí thực |
|---|---|---|---|---|---|
| `anthropic/claude-haiku-5-5` | 33 | 126.017 | 10.393 | 0,178 | khoảng 0,18 (tính theo đơn giá Haiku trong cấu hình) |
| `openrouter/anthropic/claude-haiku-4.5` | 56 | 100.383 | 7.638 | 0,126 | khoảng 0,13 |
| `groq/openai/gpt-oss-120b` | 176 | 290.350 | 24.005 | 0,289 | 0 (gói miễn phí) |
| `groq/qwen/qwen3.8-27b` | 77 | 155.035 | 7.299 | 0,177 | 0 (gói miễn phí) |
| `qwen3.8-max:free`, `qwen3.7-max:free` | 49 | 168.750 | 6.953 | 0,203 | 0 (gói miễn phí) |

**Máy tích hợp (Hoàng), đến 15:23**

| Mô hình | Chi LiteLLM ghi (USD) | Chi phí thực |
|---|---|---|
| Claude Haiku 4.5 | khoảng 1,14 | khoảng 1,14 |
| `nemotron-3-ultra-550b-a55b:free` | 0,418 | 0 (gói miễn phí) |

**Chi phí thực ước tính của cả nhóm: khoảng 1,45 USD** (máy Anh Tú 0,31 USD, máy tích hợp 1,14 USD), chưa gồm vài lượt kiểm sau 15:23. Đây là ước tính theo bảng giá trên, chưa đối chiếu hóa đơn của nhà cung cấp; giá của Haiku 5.5 có thể khác.

### Mỗi lượt `make test`

| Lượt (Claude Haiku 4.5) | Lời gọi mô hình | Token vào | Token ra | Chi phí |
|---|---|---|---|---|
| 14:45 | 29 | 100.380 | 6.678 | 0,134 USD |
| 14:51 | 31 | 113.985 | 7.341 | 0,151 USD |
| 14:53 | 31 | 115.458 | 6.961 | 0,150 USD |

Một lượt tốn **khoảng 0,15 USD**, cao hơn mức 0,02–0,06 USD mà đặc tả ước tính. Phần lớn là token vào: mỗi lời gọi gửi lại mô tả 10 công cụ, system prompt và kết quả công cụ trước đó.

### Ngân sách và giới hạn đã gặp

- **Ngân sách LiteLLM đã chặn thật.** Lúc 14:55 trên máy tích hợp, `agent-api` vượt 1,00 USD và mọi `/chat` sau đó bị từ chối; máy Anh Tú cũng gần chạm trần (0,985 USD). Vì 1 USD chỉ đủ khoảng 6 lượt `make test`, nhóm nâng mặc định của `agent-api` lên 3 USD; các khóa khác giữ 0,5 USD.
- **Giới hạn của gói miễn phí Groq (đo thật 2026-12-16):** `openai/gpt-oss-120b` chỉ cho **100 yêu cầu mỗi ngày**; gói miễn phí không đủ cho `make test` 3 lần nên chuyển sang mô hình trả phí.
- **Rủi ro vận hành đã gặp:** OpenRouter từ chối yêu cầu (402) khi số dư thấp dù ngân sách LiteLLM còn; gói miễn phí của Groq có giới hạn token mỗi phút; mô hình Qwen qua cổng bên thứ ba sinh sai tham số công cụ ở ca an toàn #7.
