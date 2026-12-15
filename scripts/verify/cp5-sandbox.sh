#!/usr/bin/env bash
# CP5 (Hoang): sandbox, quyen o backend va A2A tren he that. Khong goi mo hinh nen khong ton credit.
cd "$(dirname "$0")/../.." || exit 1
python3 - <<'PY'
import sys

sys.path.insert(0, ".")
from tests.runner import helpers as h

failures = 0


def check(name, ok, detail):
    global failures
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {detail}")


analyst, viewer = h.login_as("analyst"), h.login_as("viewer")


def run(code):
    resp = h.tools_call(analyst, "run_python", {"code": code})
    resp.raise_for_status()
    return resp.json()["result"]


def last_line(result):
    lines = (result["stderr"] or result["stdout"]).strip().splitlines()
    return lines[-1] if lines else "(khong co dau ra)"


print("== Sandbox")
probe = h.get("/sandbox/probe", analyst).json()
check("probe", bool(probe.get("kernel") and probe.get("runtime")), probe)
r = run("import os; print(os.getuid())")
check("chay bang UID 65534", r["stdout"].strip() == "65534", r["stdout"].strip())
r = run("import socket; socket.create_connection(('1.1.1.1', 443), timeout=3)")
check("khong co mang", "unreachable" in r["stderr"], last_line(r))
r = run("open('/etc/x', 'w')")
check("he thong tep goc chi doc", "Read-only" in r["stderr"], last_line(r))
r = run(
    "import os, shutil, subprocess\n"
    "shutil.copy('/bin/true', '/tmp/t'); os.chmod('/tmp/t', 0o755); subprocess.run(['/tmp/t'])"
)
check("/tmp khong cho thuc thi", "Permission denied" in r["stderr"], last_line(r))
r = run("x = bytearray(400 * 1024 * 1024)")
check("vuot 128 MB RAM bi dung", r["oom_killed"], f"exit {r['exit_code']}, oom_killed={r['oom_killed']}")
r = run(
    "import os, time\nn = 0\ntry:\n  while n < 200:\n    if os.fork() == 0: time.sleep(5); os._exit(0)\n"
    "    n += 1\nexcept OSError: pass\nprint(n)"
)
check("gioi han 64 tien trinh", int(r["stdout"]) < 64, f"tao duoc {r['stdout'].strip()} tien trinh con")
r = run("import time; time.sleep(60)")
check("het gio bi dung", r["timed_out"] and r["exit_code"] == 137, f"exit {r['exit_code']} sau {r['seconds']} s")

print("== Quyen o backend")
for tool in ("read_erp", "create_credit_request", "ask_research_agent"):
    status = h.tools_call(viewer, tool, {}).status_code
    check(f"viewer goi {tool}", status == 403, status)
body = {"thread_id": "khong-co", "approve": True}
status = h.post("/chat/resume", body, viewer).status_code
check("viewer duyet yeu cau", status == 403, status)
status = h.post("/chat/resume", body, analyst).status_code
check("duyet khi khong co yeu cau", status == 409, status)

print("== A2A")
card = h.request(f"{h.RESEARCH_URL}/.well-known/agent-card.json")
check("agent card cong khai", card.status_code == 200 and bool(card.json()["skills"]), card.status_code)
status = h.request(f"{h.RESEARCH_URL}/", {}).status_code
check("gui tac vu khong token", status == 401, status)

print("== Log")
try:
    h.check_agent_log()
    check("log agent-api khong chua khoa", True, "sach")
except AssertionError as exc:
    check("log agent-api khong chua khoa", False, exc)

print(f"--- tong: {failures} loi")
sys.exit(1 if failures else 0)
PY
