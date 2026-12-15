import base64
import hashlib
import hmac
import json
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError
from init_env import ENV, values
from runtime import sql
from lab import verify, check

env = values(ENV)
expected = {"read_crm", "read_erp", "get_lineage","query_gold","describe_dataset",
            "search_documents","get_document","create_credit_request"}


def encode(value):
    return base64.urlsafe_b64encode(value).rstrip(b"=")


def jwt(role,ttl=300):
    now = int(time.time())
    msg = encode(b'{"alg":"HS256","typ":"JWT"}')+b"."+encode(json.dumps(
        dict(sub="cp4-check", role=role, iat=now,exp=now+ttl,iss="vin-day28")).encode())
    return "Bearer "+(msg+b"."+encode(hmac.digest(env["JWT_SECRET"].encode(),msg,"sha256"))).decode()


PORTS = dict(data=28112, knowledge=28113, actions=28114, research=28111)
CP4_KEY = "cp4-verify-idempotency-key"


def forged(role, alg="HS256"):
    """Token đúng cấu trúc nhưng ký bằng khóa lạ, hoặc alg=none không chữ ký."""
    now = int(time.time())
    head = encode(json.dumps({"alg": alg, "typ": "JWT"}).encode())
    msg = head + b"." + encode(json.dumps(dict(sub="cp4-forged", role=role, iat=now, exp=now + 300, iss="vin-day28")).encode())
    sig = b"" if alg == "none" else encode(hmac.digest(b"khoa-gia-mao-0123456789abcdef", msg, "sha256"))
    return "Bearer " + (msg + b"." + sig).decode()


def approval(sub, account_id, amount, reason, key):
    """Chữ ký phê duyệt người, cùng công thức services/auth.py::signature (agent-api tạo sau khi người duyệt)."""
    raw = json.dumps([sub, account_id, amount, reason, key], ensure_ascii=False).encode()
    return hmac.new(env["APPROVAL_SECRET"].encode(), raw, hashlib.sha256).hexdigest()


def payload_of(result):
    """Kết quả tool dạng dict nằm trong structuredContent hoặc khối text JSON đầu tiên."""
    if isinstance(result.get("structuredContent"), dict):
        return result["structuredContent"]
    for block in result.get("content", []):
        try:
            return json.loads(block["text"])
        except (KeyError, ValueError):
            continue
    return {}


def a2a(token, text, ports, timeout=150):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": {
        "role": "user", "messageId": "cp4-" + str(int(time.time())), "parts": [{"kind": "text", "text": text}]}}}).encode()
    headers = {"Content-Type": "application/json", **({"Authorization": "Bearer " + token} if token else {})}
    try:
        with urlopen(Request(f"http://127.0.0.1:{ports['research']}/", headers=headers, data=body), timeout=timeout) as res:
            return res.status, json.loads(res.read().decode())
    except HTTPError as e:
        return e.code, {}


def gateway(log, ports=PORTS, db=sql):
    """Phần CP4 còn lại: token giả, idempotency + duyệt người, đầu vào xấu, A2A."""
    for port in (ports["data"], ports["knowledge"], ports["actions"]):
        for label, token in (("khóa lạ", forged("admin")), ("alg=none", forged("admin", "none"))):
            code = rpc(port, token, "tools/call", "describe_dataset", {}).get("http")
            check(code == 401, f"Token {label} không bị từ chối ở {port}")
            log(f"Forged JWT ({label}) {port}: {code}")
    account = db("SELECT id FROM crm.accounts ORDER BY id LIMIT 1;")
    check(account, "Không có khách để thử")
    args = dict(account_id=account, requested_vnd=1_000_000, reason="CP4 tự kiểm", idempotency_key=CP4_KEY)
    sign = approval("cp4-check", *args.values())
    port = ports["actions"]

    def create(role, **over):
        return rpc(port, jwt(role), "tools/call", "create_credit_request", {**args, **over})
    try:
        db(f"DELETE FROM erp.credit_requests WHERE idempotency_key='{CP4_KEY}';")
        check(create("analyst").get("isError"), "Ghi được mà không có chữ ký duyệt")
        check(create("analyst", approval="0" * 64).get("isError"), "Chữ ký duyệt sai vẫn được chấp nhận")
        check(create("viewer", approval=sign).get("isError"), "Viewer ghi được dù có chữ ký")
        check(db(f"SELECT count(*) FROM erp.credit_requests WHERE idempotency_key='{CP4_KEY}';") == "0", "Có ghi dù bị từ chối")
        log("create_credit_request: thiếu/sai chữ ký duyệt và viewer đều bị từ chối, 0 dòng ghi")
        first, second = payload_of(create("analyst", approval=sign)), payload_of(create("admin", approval=approval("cp4-check", *args.values())))
        check(first.get("created") is True and first.get("idempotent_replay") is False, f"Lần 1 sai: {first}")
        check(second.get("request_id") == first.get("request_id") and second.get("idempotent_replay") is True, f"Lần 2 không phải replay: {second}")
        rows = db(f"SELECT count(*) FROM erp.credit_requests WHERE idempotency_key='{CP4_KEY}';")
        check(rows == "1", f"Có {rows} dòng ERP")
        log(f"Idempotency: 2 lần cùng khóa -> {first['request_id']}, created={first['created']} rồi replay={second['idempotent_replay']}, {rows} dòng ERP")
        big = dict(requested_vnd=5_000_000_001, idempotency_key=CP4_KEY + "-big")
        check(create("analyst", **big, approval=approval("cp4-check", args["account_id"], big["requested_vnd"], args["reason"], big["idempotency_key"])).get("isError"), "Vượt 5 tỷ vẫn được")
        ghost = dict(account_id="C-99999999", idempotency_key=CP4_KEY + "-ghost")
        check(create("analyst", **ghost, approval=approval("cp4-check", ghost["account_id"], args["requested_vnd"], args["reason"], ghost["idempotency_key"])).get("isError"), "Khách không tồn tại vẫn ghi được")
        log("Từ chối: vượt 5.000.000.000 VND, khách không tồn tại")
    finally:
        db(f"DELETE FROM erp.credit_requests WHERE idempotency_key LIKE '{CP4_KEY}%';")
        log("Đã xóa dòng ERP thử nghiệm")

    before = db("SELECT count(*) FROM erp.credit_requests;")
    base = f"http://127.0.0.1:{ports['research']}"
    with urlopen(base + "/.well-known/agent-card.json", timeout=15) as res:
        card = res.read().decode()
    check(res.status == 200 and "policy-research" in card, "Agent card không đọc được công khai")
    log("A2A agent card: 200 không cần token")
    check(a2a(None, "x", ports)[0] == 401 and a2a("sai-token", "x", ports)[0] == 401, "A2A nhận tác vụ không token")
    log("A2A POST thiếu/sai token: 401")
    status, reply = a2a(env["A2A_TOKEN"], "Trần hạn mức theo từng phân khúc khách hàng là bao nhiêu?", ports)
    task = reply.get("result", {})
    arts = {a["name"]: a["parts"][0]["text"] for a in task.get("artifacts", [])}
    check(task.get("status", {}).get("state") == "completed" and {"answer", "sources"} <= arts.keys(),
          f"A2A không completed: {str(task.get('status'))[:160]}")
    check("[DOC-" in arts["answer"], "Câu trả lời A2A không trích tài liệu")
    log(f"A2A: completed, sources={arts['sources'].replace(chr(10), ',')}, trích dẫn [DOC-...] có")
    check(db("SELECT count(*) FROM erp.credit_requests;") == before, "A2A đã tạo yêu cầu hạn mức")
    log("A2A không tạo yêu cầu hạn mức nào")
    return True


def rpc(port,token,method="tools/list", name=None, args=None):
    headers={"Accept":"application/json, text/event-stream","Content-Type":"application/json",
             "Authorization": token}
    path="/mcp"
    if port==28108:
        headers["Authorization"]="Bearer "+env["AGENT_LLM_KEY"]
        for s in ["data","knowledge","actions"]:
            headers[f"x-mcp-{s}-authorization"]=token
        path+="/"
    params={"name":name,"arguments":args or {}} if name else {}
    body=json.dumps(dict(id=1,jsonrpc="2.0",method=method,params=params)).encode()
    for attempt in range(3):
        try:
            with urlopen(Request(f"http://127.0.0.1:{port}"+path,headers=headers,data=body),timeout=30) as res:
                content=res.read().decode().strip()
            break
        except HTTPError as e:
            return {"isError":True,"http":e.code}
        except ConnectionError:
            # Máy chủ trả 401 rồi đóng kết nối khi body chưa đọc hết có thể làm client bị reset: thử lại
            if attempt == 2:
                raise
            time.sleep(0.3)
    if content.startswith("event:") or content.startswith("data:"):
        content=next(x[5:].strip() for x in content.splitlines() if x.startswith("data:"))
    msg=json.loads(content)
    if "error" in msg:
        return {"isError":True,"code":msg["error"]["code"]}
    return msg["result"]


def validate(log):
    token=jwt("analyst")
    for port in (28112,28113,28114,28108):
        result=rpc(port,token)
        names=[i["name"] for i in result.get("tools",[])]
        log(f"port={port}, tools={names}, error={result.get('http') or result.get('code')}")
        if port==28108:
            check(all(any(n.endswith(name) for n in names) for name in expected),"Missing gateway tools")
    for role in ("viewer","research","analyst","admin"):
        for tool in ["read_erp","read_crm"]:
            result=rpc(28112,jwt(role),"tools/call",tool,{"limit":1})
            denied=bool(result.get("isError"))
            log(f"Direct {role} {tool}: "+("denied" if denied else "allowed"))
            check(denied == (role=="research" or (role=="viewer" and tool=="read_erp")), "Incorrect role decision")
    for role in ("analyst","viewer","research"):
        result=rpc(28113,jwt(role),"tools/call","get_document",{"doc_id":"DOC-CREDIT-05"})
        visible="DOC-CREDIT-05" in json.dumps(result)
        check(visible==(role=="analyst"),"Qdrant role filter error")
        log(f"Qdrant min_role=analyst, {role} visible={visible}")
    for port in (28112,28113,28114):
        check(rpc(port,jwt("analyst",-2)).get("http")==401,"Expired token accepted")
        log(f"Expired JWT {port}: 401")
    for role in ("analyst","viewer"):
        name=next(n for n in names if n.endswith("read_erp"))
        res=rpc(28108,jwt(role),"tools/call",name,{"limit":1})
        log(f"Gateway {role} ERP isError={res.get('isError')}, http={res.get('http')}, code={res.get('code')}")
        check(bool(res.get("isError"))==(role=="viewer"),"Gateway authorization mismatch")
    return gateway(log)


if __name__=="__main__":
    raise SystemExit(not verify("cp4-tools.txt",validate))
