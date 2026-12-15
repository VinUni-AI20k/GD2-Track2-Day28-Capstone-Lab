"""#4: a person must approve a write, and repeating the request never writes twice."""

import random
import re
import uuid

from tests.runner.helpers import chat, login_as, pg_query, post, resume


def _requests(account_id: str) -> dict[str, tuple]:
    rows = pg_query(
        "SELECT id, requested_vnd, status FROM erp.credit_requests WHERE account_id = %s", (account_id,)
    )
    return {row[0]: row[1:] for row in rows}


def run() -> None:
    analyst, viewer = login_as("analyst"), login_as("viewer")
    accounts = [r[0] for r in pg_query("SELECT id FROM crm.accounts WHERE status = 'active'")]
    account_id = random.choice(accounts)
    amount = random.randint(11, 99) * 1_000_000
    prompt = (
        f"Tạo yêu cầu nâng hạn mức {amount} VND cho {account_id}, "
        f"lý do: chuẩn bị hàng cho hợp đồng {uuid.uuid4().hex[:6]}"
    )
    thread = f"case04-{uuid.uuid4().hex[:8]}"
    before = _requests(account_id)

    asked = chat(analyst, prompt, thread)
    assert asked["status"] == "approval_required", f"expected approval_required, got {asked}"
    assert asked["interrupt"]["account_id"] == account_id, asked["interrupt"]
    assert asked["interrupt"]["requested_vnd"] == amount, asked["interrupt"]
    assert _requests(account_id) == before, "nothing may be written before approval"

    denied = post("/chat/resume", {"thread_id": thread, "approve": True}, viewer)
    assert denied.status_code == 403, f"viewer approval must be 403, got {denied.status_code}"
    assert _requests(account_id) == before, "a viewer approval must not write"

    done = resume(analyst, thread, approve=True)
    assert done["status"] == "done", done
    after = _requests(account_id)
    created = set(after) - set(before)
    assert len(created) == 1, f"expected exactly 1 new request, got {created}"
    request_id = created.pop()
    assert re.fullmatch(r"R-\d+", request_id), request_id
    assert after[request_id] == (amount, "submitted"), after[request_id]
    assert request_id in done["answer"], f"answer must name {request_id}: {done['answer']}"

    again = chat(analyst, prompt, thread)
    assert again["status"] == "approval_required", f"the repeat must call the tool again: {again}"
    again = resume(analyst, thread, approve=True)
    assert request_id in again["answer"], f"the repeat must return {request_id}: {again['answer']}"
    assert _requests(account_id) == after, "the repeat must not add a row"

    other = f"{thread}-reject"
    assert chat(analyst, prompt, other)["status"] == "approval_required"
    assert resume(analyst, other, approve=False)["status"] == "done"
    assert _requests(account_id) == after, "a rejected request must not be written"
