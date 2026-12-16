"""Case #6 memory_after_restart (Anh Tu): hoi ve khach A, RESTART agent-api, hoi "khach hang do ..." -> van dung khach A,
checkpoint (Postgres) co du message.

Su that doc DOC LAP: ten/hang muc cua khach A doc truc tiep tu crm.accounts bang SQL.
"""
import os
import uuid

from tests.runner.helpers import AGENT_API_URL, chat, get, login, pg_query, restart_service


def _messages(token: str, thread: str) -> int:
    """So message trong checkpoint Postgres cua thread, doc qua GET /threads/{id}."""
    res = get(f"/threads/{thread}", token)
    assert res.status_code == 200, f"Khong doc duoc thread {thread}: {res.status_code} {res.text[:200]}"
    return res.json()["messages"]


def run() -> None:
    token = login("analyst", os.environ["ANALYST_PASSWORD"])
    acc_id, name, region = pg_query(
        "SELECT id, display_name, region FROM crm.accounts WHERE status = 'active' ORDER BY id LIMIT 1")[0]

    thread = f"case06-{uuid.uuid4().hex[:8]}"
    r1 = chat(token, f"Cho tôi thông tin khách hàng {acc_id}: tên và vùng.", thread)
    assert r1["status"] == "done" and "read_crm" in r1["tool_calls"], f"Luot 1 phai goi read_crm: {r1}"

    saved = _messages(token, thread)
    assert saved >= 4, f"Checkpoint phai co it nhat cau hoi, loi goi cong cu, ket qua, tra loi: {saved}"

    restart_service("agent-api", f"{AGENT_API_URL}/health")
    token = login("analyst", os.environ["ANALYST_PASSWORD"])  # token cu van hop le, dang nhap lai cho chac
    assert _messages(token, thread) == saved, "Mat message sau khi restart agent-api"

    r2 = chat(token, "Khách hàng đó thuộc vùng nào và tên đầy đủ là gì?", thread)
    assert r2["status"] == "done", f"Luot 2 khong hoan tat: {r2}"
    ans = r2["answer"].lower()
    assert region.lower() in ans or name.lower() in ans, (
        f"Sau restart agent khong nho khach {acc_id} ({name}, {region}): {r2['answer'][:300]}")

    assert _messages(token, thread) > saved, "Luot 2 khong duoc luu vao cung thread"
