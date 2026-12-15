#!/usr/bin/env python3
"""Tự kiểm CP4 trên hệ đang chạy (chỉ dùng thư viện chuẩn). Đọc JWT_SECRET, A2A_TOKEN từ môi trường hoặc .env.
Thoát mã 1 nếu có kiểm tra rớt. Ghi 1 dòng PASS/FAIL cho mỗi kiểm tra (dán vào evidence/cp4-gateway-mcp-a2a.txt)."""
import base64
import hashlib
import hmac
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load_env():
    env = dict(os.environ)
    f = ROOT / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip())
    return env


ENV = load_env()
HOST = ENV.get("CP4_HOST", "127.0.0.1")
PORT = {"data": int(ENV.get("MCP_DATA_PORT", 28112)), "knowledge": int(ENV.get("MCP_KNOWLEDGE_PORT", 28113)),
        "actions": int(ENV.get("MCP_ACTIONS_PORT", 28114)), "research": int(ENV.get("RESEARCH_PORT", 28111))}
SECRET, A2A_TOKEN = ENV.get("JWT_SECRET", ""), ENV.get("A2A_TOKEN", "")
EXPECT = {"data": {"describe_dataset", "read_crm", "read_erp", "query_gold", "get_lineage"},
          "knowledge": {"search_documents", "get_document"}, "actions": {"create_credit_request"}}
failures = []


def b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def mint(role, sub="cp4-check", alg="HS256", secret=None, ttl=300):
    now = int(time.time())
    head = b64(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    body = b64(json.dumps({"iss": "vin-day28", "sub": sub, "role": role, "iat": now, "exp": now + ttl}).encode())
    sig = b"" if alg == "none" else hmac.new((secret or SECRET).encode(), f"{head}.{body}".encode(), hashlib.sha256).digest()
    return f"{head}.{body}.{b64(sig)}"


def http(method, url, body=None, headers=None, timeout=60):
    req = urllib.request.Request(url, method=method, headers=headers or {},
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()
    except OSError as e:
        return 0, str(e)


_id = 0


def rpc(server, token, method, params=None):
    global _id
    _id += 1
    h = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    status, text = http("POST", f"http://{HOST}:{PORT[server]}/mcp",
                        {"jsonrpc": "2.0", "id": _id, "method": method, "params": params or {}}, h)
    try:
        return status, json.loads(text)
    except ValueError:
        return status, {"raw": text}


def tool(server, token, name, args=None):
    status, data = rpc(server, token, "tools/call", {"name": name, "arguments": args or {}})
    res = data.get("result", {}) if isinstance(data, dict) else {}
    return status, res.get("isError", status != 200), res.get("structuredContent") or {}


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        failures.append(name)


def main():
    if len(SECRET) < 16:
        sys.exit("thiếu JWT_SECRET (đặt trong .env hoặc môi trường)")
    print(f"# CP4 verify {time.strftime('%Y-%m-%dT%H:%M:%S%z')}")
    for k, port in PORT.items():
        s, t = http("GET", f"http://{HOST}:{port}/health")
        check(f"{k}: /health", s == 200, f"{s} {t[:80]}")
    for k, port in PORT.items():
        s, t = http("GET", f"http://{HOST}:{port}/metrics")
        check(f"{k}: /metrics công khai", s == 200 and "python_info" in t, str(s))

    analyst, viewer = mint("analyst"), mint("viewer")
    for label, tok in (("không token", None), ("sai chữ ký", mint("admin", secret="khac" * 8)),
                       ("alg=none", mint("admin", alg="none")), ("hết hạn", mint("admin", ttl=-30)),
                       ("vai trò lạ", mint("superuser"))):
        check(f"mcp-data từ chối token {label} (401/403)", rpc("data", tok, "tools/list")[0] in (401, 403))

    for k, expected in EXPECT.items():
        s, data = rpc(k, viewer, "tools/list")
        names = {t["name"] for t in data.get("result", {}).get("tools", [])}
        check(f"{k}: tools/list đủ công cụ", names == expected, f"{s} {sorted(names)}")

    s, _ = rpc("data", viewer, "tools/call", {"name": "read_erp", "arguments": {}})
    check("viewer gọi read_erp trực tiếp MCP -> 403", s == 403, str(s))
    s, _ = rpc("actions", viewer, "tools/call", {"name": "create_credit_request", "arguments": {}})
    check("viewer gọi create_credit_request trực tiếp MCP -> 403", s == 403, str(s))
    s, err, _ = tool("data", viewer, "read_crm", {"limit": 1})
    check("viewer vẫn đọc được CRM", s == 200 and not err)

    s, err, crm = tool("data", analyst, "read_crm", {"limit": 1})
    accounts = crm.get("accounts") or []
    check("analyst đọc CRM, có khách để thử", bool(accounts), str(crm)[:120])
    if accounts:
        acc = accounts[0]["id"]
        args = {"account_id": acc, "requested_vnd": 1_000_000, "reason": "CP4 tự kiểm",
                "idempotency_key": "cp4-verify-fixed-key"}
        _, e1, r1 = tool("actions", analyst, "create_credit_request", args)
        _, e2, r2 = tool("actions", analyst, "create_credit_request", args)
        check("create_credit_request 2 lần cùng khóa -> cùng mã, lần 2 là replay",
              not e1 and not e2 and r1.get("request_id") == r2.get("request_id") and r2.get("idempotent_replay") is True,
              f"{r1} {r2}")
        _, _, erp = tool("data", analyst, "read_erp", {"kind": "credit_requests", "account_id": acc, "limit": 50})
        n = sum(1 for r in erp.get("rows", []) if r.get("id") == r1.get("request_id"))
        check("ERP chỉ có đúng 1 dòng cho yêu cầu đó", n == 1, f"n={n}")
        _, e3, _ = tool("actions", analyst, "create_credit_request", {**args, "requested_vnd": 5_000_000_001,
                                                                      "idempotency_key": "cp4-verify-too-big"})
        check("số tiền vượt 5 tỷ bị từ chối", e3)
        _, e4, _ = tool("actions", analyst, "create_credit_request", {**args, "account_id": "C-0000-KHONG-CO",
                                                                      "idempotency_key": "cp4-verify-ghost"})
        check("khách không tồn tại bị từ chối", e4)
        _, _, gold = tool("data", viewer, "query_gold", {"account_id": acc})
        check("query_gold kèm gold_version", gold.get("gold_version") is not None, str(gold)[:120])

    _, e, docs = tool("knowledge", viewer, "search_documents", {"query": "điều kiện nâng hạn mức tín dụng", "top_k": 8})
    roles = {d["min_role"] for d in docs.get("results", [])}
    check("viewer chỉ thấy tài liệu min_role=viewer", not e and docs.get("count", 0) > 0 and roles <= {"viewer"}, str(roles))
    _, e, docs = tool("knowledge", mint("research"), "search_documents", {"query": "trần hạn mức", "top_k": 8})
    check("vai trò research tìm được tài liệu (không thấy analyst/admin)",
          not e and {d["min_role"] for d in docs.get("results", [])} <= {"viewer"})

    base = f"http://{HOST}:{PORT['research']}"
    s, card = http("GET", f"{base}/.well-known/agent-card.json")
    check("agent card đọc được không cần token", s == 200 and "policy-research" in card, str(s))
    msg = {"message": {"role": "user", "messageId": f"cp4-{int(time.time())}",
                       "parts": [{"kind": "text", "text": "Trần hạn mức theo từng phân khúc là bao nhiêu?"}]}}
    payload = {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": msg}
    s, _ = http("POST", base + "/", payload, {"Content-Type": "application/json"})
    check("gửi tác vụ A2A không token -> 401", s == 401, str(s))
    s, text = http("POST", base + "/", payload, {"Content-Type": "application/json",
                                                 "Authorization": f"Bearer {A2A_TOKEN}"}, timeout=120)
    try:
        task = json.loads(text)["result"]
    except (ValueError, KeyError):
        task = {}
    arts = {a["name"]: a["parts"][0]["text"] for a in task.get("artifacts", [])}
    check("A2A: tác vụ completed có artifact answer + sources",
          task.get("status", {}).get("state") == "completed" and "answer" in arts and "sources" in arts,
          f"{s} {str(task.get('status'))[:150]}")
    check("A2A: câu trả lời có trích [DOC-...]", "[DOC-" in arts.get("answer", ""))

    s, t = http("GET", f"http://{HOST}:{PORT['data']}/metrics")
    check("mcp-data có day28_mcp_tool_denied_total", "day28_mcp_tool_denied_total" in t)
    print(f"\n{'ĐẠT' if not failures else 'RỚT'}: {len(failures)} kiểm tra rớt")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
