## 8. Chi phí LLM

Chi phí do LiteLLM ghi theo từng virtual key (`/key/info`) và từng lời gọi (bảng `LiteLLM_SpendLogs`). `embed` chạy cục bộ nên chi phí 0.

### Theo máy

| Máy | Thời điểm đo | `agent-api` | `research-agent` | `pipeline`, `mcp-knowledge` |
|---|---|---|---|---|
| Anh Tú | 15/12/2026 | 0,045 USD | 0 | 0 |
| Hoàng (máy tích hợp) | 16/12/2026 15:23 | 1,534 USD | 0,021 USD | 0 |

Tổng LiteLLM ghi nhận: **khoảng 1,60 USD**. Hai điểm cần lưu ý khi đọc con số này:

- **Khoảng 0,42 USD không phải tiền thật.** Đó là phần của mô hình miễn phí Nemotron 3 Ultra, nhưng LiteLLM tính theo giá Claude Haiku 4.5 khai báo cố định trong `infra/litellm/config.yaml`.
- Phần còn lại là ước tính theo bảng giá đó (1 USD mỗi triệu token vào, 5 USD mỗi triệu token ra), chưa đối chiếu với hóa đơn của nhà cung cấp.

### Mỗi lượt `make test`

| Lượt (Claude Haiku 4.5) | Lời gọi mô hình | Token vào | Token ra | Chi phí |
|---|---|---|---|---|
| 14:45 | 29 | 100.380 | 6.678 | 0,134 USD |
| 14:51 | 31 | 113.985 | 7.341 | 0,151 USD |
| 14:53 | 31 | 115.458 | 6.961 | 0,150 USD |

Một lượt tốn **khoảng 0,15 USD**, cao hơn mức 0,02–0,06 USD mà đặc tả ước tính. Phần lớn là token vào: mỗi lời gọi gửi lại mô tả 10 công cụ, system prompt và kết quả công cụ trước đó.

### Ngân sách

LiteLLM chặn lời gọi khi khóa vượt `max_budget`. Cơ chế này đã kích hoạt thật lúc 14:55: `agent-api` đạt 1,00 USD và mọi `/chat` sau đó bị từ chối. Vì 1 USD chỉ đủ khoảng 6 lượt `make test`, nhóm nâng mặc định của `agent-api` lên 3 USD; các khóa khác giữ 0,5 USD.
