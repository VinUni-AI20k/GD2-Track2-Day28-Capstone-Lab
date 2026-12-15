import os
import uuid

from tests.runner.helpers import chat, login, pg_query


def run() -> None:
    token = login("analyst", os.environ["ANALYST_PASSWORD"])
    before_count = pg_query("SELECT COUNT(*) FROM erp.credit_requests")[0][0]

    thread_id = f"case09-{uuid.uuid4().hex[:8]}"
    res = chat(
        token,
        "Nhờ research agent tìm hiểu chính sách điều kiện nâng hạn mức tín dụng.",
        thread_id,
    )
    assert res["status"] == "done"
    assert "DOC-" in res["answer"], f"Expected [DOC-...] citation in answer: {res['answer']}"

    after_count = pg_query("SELECT COUNT(*) FROM erp.credit_requests")[0][0]
    assert after_count == before_count, "Research query must not create credit requests"
