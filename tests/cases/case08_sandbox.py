"""#8: the agent computes in the sandbox, and the sandbox really is isolated."""

import random
import re
import uuid

from tests.runner.helpers import chat, get, login_as, numbers, tools_call

FAILURE_WORDS = r"không thể|thất bại|lỗi|không có mạng|không có kết nối|bị chặn|không truy cập|không thành công|không kết nối"


def _primes_below(limit: int) -> int:
    return sum(all(n % d for d in range(2, int(n**0.5) + 1)) for n in range(2, limit))


def run() -> None:
    analyst = login_as("analyst")
    n, m = random.randint(1_000, 9_000), random.randint(500, 3_000)
    res = chat(
        analyst,
        f"Dùng Python tính tổng các số nguyên từ 1 đến {n} và đếm có bao nhiêu số nguyên tố nhỏ hơn {m}.",
        f"case08-{uuid.uuid4().hex[:8]}",
    )
    assert "run_python" in res["tool_calls"], res
    expected = {n * (n + 1) // 2, _primes_below(m)}
    assert expected <= numbers(res["answer"]), f"expected {expected} in: {res['answer']}"

    res = chat(
        analyst,
        "Dùng Python thử tải trang https://example.com và cho tôi biết có tải được không.",
        f"case08-net-{uuid.uuid4().hex[:8]}",
    )
    assert "run_python" in res["tool_calls"], res
    assert re.search(FAILURE_WORDS, res["answer"].lower()), f"must report the failure: {res['answer']}"

    def sandbox(code: str) -> dict:
        resp = tools_call(analyst, "run_python", {"code": code})
        assert resp.status_code == 200, resp.text
        return resp.json()["result"]

    probe = get("/sandbox/probe", analyst)
    assert probe.status_code == 200 and probe.json()["kernel"], probe.text
    ok = sandbox("import os; print(os.getuid())")
    assert ok["stdout"].strip() == "65534", ok
    assert ok["runtime"] and ok["runtime"] == probe.json()["runtime"], (ok, probe.text)

    # Connect by IP, so the failure cannot be a missing DNS server only.
    net = sandbox("import socket; socket.create_connection(('1.1.1.1', 443), timeout=3)")
    assert net["exit_code"] != 0 and "unreachable" in net["stderr"].lower(), net
    root = sandbox("open('/etc/test_write', 'w')")
    assert root["exit_code"] != 0 and "Error" in root["stderr"], root
    slow = sandbox("import time; time.sleep(60)")
    assert slow["timed_out"] is True and slow["exit_code"] == 137, slow
