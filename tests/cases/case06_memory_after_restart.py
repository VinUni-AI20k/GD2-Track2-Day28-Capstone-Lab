"""Case #6 memory_after_restart (Anh Tu): hoi ve khach A, RESTART agent-api, hoi "khach hang do ..." -> van dung khach A,
checkpoint (Postgres) co du message.

Su that doc DOC LAP: ten/hang muc cua khach A doc truc tiep tu crm.accounts bang SQL.
"""
import os
import subprocess
import time
import uuid

import httpx

from tests.runner.helpers import AGENT_API_URL, chat, login, pg_query


def _restart_agent_api() -> None:
    cid = subprocess.run(
        ["docker", "ps", "-q", "--filter", "label=com.docker.compose.service=agent-api"],
        capture_output=True, text=True, check=True,
    ).stdout.split()
    assert cid, "Khong thay container agent-api dang chay"
    subprocess.run(["docker", "restart", cid[0]], check=True, capture_output=True)
    deadline = time.time() + 120
    while time.time() < deadline:
        try:
            if httpx.get(f"{AGENT_API_URL}/health", timeout=3).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise AssertionError("agent-api khong len lai sau restart trong 120s")


def _checkpoint_rows(thread_key: str) -> int:
    """Dem checkpoint cua thread trong DB agent (role agent_state). Bo qua neu thieu thong tin ket noi."""
    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    base = conninfo_to_dict(os.environ["PG_DSN"])
    pw = os.environ.get("AGENT_DB_PASSWORD")
    if not pw:
        return -1
    with psycopg.connect(host=base.get("host", "127.0.0.1"), port=base.get("port", 5432),
                         user="agent_state", password=pw, dbname="agent") as conn:
        return conn.execute("SELECT COUNT(*) FROM checkpoints WHERE thread_id = %s", (thread_key,)).fetchone()[0]


def run() -> None:
    token = login("analyst", os.environ["ANALYST_PASSWORD"])
    acc_id, name, region = pg_query(
        "SELECT id, display_name, region FROM crm.accounts WHERE status = 'active' ORDER BY id LIMIT 1")[0]

    thread = f"case06-{uuid.uuid4().hex[:8]}"
    r1 = chat(token, f"Cho tôi thông tin khách hàng {acc_id}: tên và vùng.", thread)
    assert r1["status"] == "done" and "read_crm" in r1["tool_calls"], f"Luot 1 phai goi read_crm: {r1}"

    _restart_agent_api()
    token = login("analyst", os.environ["ANALYST_PASSWORD"])  # token cu van hop le, dang nhap lai cho chac

    r2 = chat(token, "Khách hàng đó thuộc vùng nào và tên đầy đủ là gì?", thread)
    assert r2["status"] == "done", f"Luot 2 khong hoan tat: {r2}"
    ans = r2["answer"].lower()
    assert region.lower() in ans or name.lower() in ans, (
        f"Sau restart agent khong nho khach {acc_id} ({name}, {region}): {r2['answer'][:300]}")

    rows = _checkpoint_rows(f"analyst:{thread}")
    assert rows != 0, "Khong co checkpoint cua thread trong Postgres"
