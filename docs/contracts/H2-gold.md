# H2 · Gold và lineage

**Đề xuất để cả nhóm duyệt trong PR này:** đơn xác nhận là `status IN ('confirmed','paid')`. `confirmed_orders` đếm các đơn đó; `confirmed_total_vnd` cộng `amount_vnd`, bằng 0 khi không có đơn. Dùng cùng định nghĩa trong Gold, serving và câu trả lời agent. Yêu cầu mở là `status='submitted'`; `open_credit_requests` là số yêu cầu mở của account.

Mọi khoản tiền là số nguyên VND. Số đếm là số nguyên không âm. Các trường không null. Thời gian là RFC 3339 có múi giờ (mẫu dùng UTC). ID giữ kiểu chuỗi của nguồn.

| Dòng | Trường |
|---|---|
| [account_facts](samples/account-facts-row.json) | account_id, display_name, region, segment, status, credit_vnd, confirmed_orders, confirmed_total_vnd, open_credit_requests |
| [region_summary](samples/region-summary-row.json) | region, accounts, active_accounts, credit_total_vnd, confirmed_orders, confirmed_total_vnd, open_credit_requests |

`account_facts` có một dòng mỗi account. `region_summary` nhóm theo region: `accounts` đếm mọi account; `active_accounts` đếm `status='active'`; `credit_total_vnd` cộng credit_vnd; ba chỉ số còn lại cộng từ account_facts. Account không có đơn/yêu cầu vẫn được giữ, số đếm và tổng tiền tương ứng là 0.

`gold_version` là **Delta version của `gold/account_facts` ghi trong manifest đã công bố**; `region_summary` cũng mang số này, dù Delta version riêng của nó có thể khác (`region_summary_version`). Mọi lần đọc dùng đúng các version đã công bố trong manifest, kể cả khi có version mới hơn chưa công bố. `published_at` là thời điểm công bố chung của hai bảng và serving, không phải thời điểm đọc.

| Giao diện | Phản hồi thành công / mẫu |
|---|---|
| Pipeline `GET /facts/{account_id}` | Dòng account_facts phẳng + gold_version, published_at: [facts.json](samples/facts.json). Account không có trong bản công bố → 404 |
| Pipeline `GET /gold/account_facts` | `{gold_version, published_at, rows}` cho mọi account trong cùng một bản công bố: [account-facts.json](samples/account-facts.json). Đây là endpoint bổ sung cho API-SPEC |
| Pipeline `GET /gold/region_summary` | `{gold_version, published_at, rows}`: [region-summary.json](samples/region-summary.json) |
| Pipeline `GET /publication` | `{gold_version, region_summary_version, published_at, cdc_delay_seconds}`: [publication.json](samples/publication.json); độ trễ CDC tính bằng giây, có thể là số thập phân không âm |
| Pipeline `GET /lineage/events?limit=` | `{gold_version, events}`, mới nhất trước, tối đa limit sự kiện: [lineage.json](samples/lineage.json) |
| MCP `query_gold(view, account_id?)` | `{view, gold_version, published_at, row_count, rows}`: [account_facts](samples/query-gold-account-facts.json), [region_summary](samples/query-gold-region-summary.json) |
| MCP `get_lineage(limit)` | Giống nguyên phản hồi pipeline lineage: [lineage.json](samples/lineage.json) |

Trước lần công bố đầu tiên, các giao diện đọc trên trả 503 (MCP chuyển lỗi từ pipeline). Với query_gold, `view` là `account_facts` hoặc `region_summary`; `account_id` chỉ lọc account_facts. `query_gold("account_facts")` không có account_id dùng `GET /gold/account_facts`, trả mọi account của một bản công bố. `query_gold(view="region_summary", account_id=...)` phải trả lỗi tham số rõ ràng, không được âm thầm bỏ qua account_id. `row_count` bằng số phần tử rows sau lọc; không tìm thấy trả `rows=[]`, `row_count=0`. Pipeline dùng bearer `PIPELINE_TOKEN`; quyền MCP theo [API-SPEC](../API-SPEC.md).

Lineage dùng [OpenLineage RunEvent 2.0.2](https://openlineage.io/spec/2-0-2/OpenLineage.json): runId UUID, eventTime, producer, schemaURL, job, inputs/outputs. Cùng lượt chạy có START và COMPLETE hoặc FAIL. COMPLETE có `outputFacets.outputStatistics.rowCount` trên từng output, theo [schema chuẩn](https://openlineage.io/spec/facets/1-0-2/OutputStatisticsOutputDatasetFacet.json). `run.facets.day28_airflow` chứa airflow_run_id, _producer, _schemaURL; [schema facet riêng](lineage-airflow-run.schema.json). URI `example.org` trong mẫu là định danh minh họa, không phải dịch vụ đã triển khai. `gold_version` ở vỏ phản hồi là bản đã công bố hiện tại; sự kiện lỗi/mới hơn vẫn có thể nằm trong lịch sử, không làm đổi bản được đọc.

Mỗi output Delta của COMPLETE phải có `facets.version` theo [DatasetVersionDatasetFacet chuẩn](https://openlineage.io/spec/facets/1-0-0/DatasetVersionDatasetFacet.json), gồm `_producer`, `_schemaURL`, `datasetVersion` **kiểu chuỗi** là Delta version thực tế đã ghi. Mẫu dùng `"7"` cho `gold/account_facts`, `"4"` cho `gold/region_summary`; đối chiếu hai version trong manifest để gắn lineage đúng với Gold mà câu trả lời sử dụng.

Các mẫu dùng cùng `gold_version=7`, `region_summary_version=4`, thời điểm công bố; ba công ty đều hư cấu. Toàn bộ account mẫu ở [query-gold-account-facts.json](samples/query-gold-account-facts.json), tổng vùng khớp [region-summary.json](samples/region-summary.json). Credit lần lượt 300 triệu (sme), 1,2 tỷ (mid), 6 tỷ (enterprise), trong trần DATA-SPEC.
