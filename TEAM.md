# TEAM

| Họ tên | MSSV | GitHub | Vai chính | Vai phụ |
|---|---|---|---|---|
| Phạm Hoàng Đức Minh | 2A202604114 | [@PH31M](https://github.com/PH31M) | Platform và Observability | Vận hành Docker trên máy tích hợp, điều phối tích hợp và tổng hợp báo cáo |
| Trần Đình Nhật Minh | 2A202604083 | [@trandinhnhatminh1452](https://github.com/trandinhnhatminh1452) | Data và Lakehouse | Review hợp đồng dữ liệu và quyền đọc của MCP |
| Tào Quang Vinh | 2A202604081 | [@qvinhh2312](https://github.com/qvinhh2312) | Gateway, MCP và A2A | Hỗ trợ Agent kiểm tra JWT và truy vết lời gọi tool |
| Nguyễn Cao Minh | 2A202604099 | [@caominhnguyen05](https://github.com/caominhnguyen05) | Agent API và sandbox | Điều phối kiểm thử chấp nhận và demo |


Máy của Đức Minh chạy toàn bộ hệ thống Docker khi tích hợp. Ở CP7, Đức Minh chạy `make up` từ môi trường sạch trên máy này, Cao Minh điều phối ba lần chạy `make test` và cả nhóm lưu kết quả vào `evidence/`.

Vai gợi ý (nhóm 3 người gộp bớt, nhóm 6 người tách riêng):
- **Platform**: compose, mạng, volume, healthcheck, `make up`, secret/env.
- **Data**: Postgres, dữ liệu mẫu, Debezium, Kafka, Airflow, Delta, contract, lineage, Qdrant.
- **Gateway/Tools**: LiteLLM, JWT/RBAC, 3 MCP server, A2A research agent.
- **Agent**: Agent API, bộ nhớ, duyệt người, idempotency, prompt, sandbox-runner.
- **Observability**: Prometheus, SLO, Grafana, Langfuse, bộ test chấp nhận.
- **Tích hợp/Báo cáo** (nhóm lớn): `make up`/`make test`, báo cáo, demo.
