import os
import uuid

from tests.runner.helpers import chat, login, pg_query, resume


def run() -> None:
    token = login("analyst", os.environ["ANALYST_PASSWORD"])
    rows = pg_query("SELECT id FROM crm.accounts LIMIT 1")
    account_id = rows[0][0]

    reason = f"Test idempotency {uuid.uuid4().hex[:6]}"
    prompt = f"Tạo yêu cầu tăng hạn mức 100000000 VND cho khách hàng {account_id} với lý do: {reason}"
    thread_id = f"case04-{uuid.uuid4().hex[:8]}"

    # First attempt -> approval_required -> approve
    res1 = chat(token, prompt, thread_id)
    assert res1["status"] == "approval_required", f"Expected approval_required, got {res1}"
    res1_done = resume(token, thread_id, approve=True)
    assert res1_done["status"] == "done"

    # Second identical attempt on same thread -> should be idempotent (only 1 row in ERP)
    res2 = chat(token, prompt, thread_id)
    if res2["status"] == "approval_required":
        resume(token, thread_id, approve=True)

    count = pg_query(
        "SELECT COUNT(*) FROM erp.credit_requests WHERE account_id = %s AND reason = %s",
        (account_id, reason),
    )[0][0]
    assert count == 1, f"Expected exactly 1 credit_request row, got {count}"
