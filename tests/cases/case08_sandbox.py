import os

from tests.runner.helpers import login, tools_call


def run() -> None:
    token = login("analyst", os.environ["ANALYST_PASSWORD"])

    # 1. Network blocked
    r_net = tools_call(
        token,
        "run_python",
        {"code": "import urllib.request; urllib.request.urlopen('https://example.com', timeout=2)"},
    )
    assert r_net.status_code == 200
    assert r_net.json()["result"]["exit_code"] != 0

    # 2. Read-only rootfs
    r_ro = tools_call(
        token,
        "run_python",
        {"code": "open('/etc/test_write', 'w').write('x')"},
    )
    assert r_ro.status_code == 200
    assert r_ro.json()["result"]["exit_code"] != 0

    # 3. Timeout enforced
    r_to = tools_call(
        token,
        "run_python",
        {"code": "import time; time.sleep(30)"},
    )
    assert r_to.status_code == 200
    assert r_to.json()["result"]["timed_out"] is True
