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
    try:
        with urlopen(Request(f"http://127.0.0.1:{port}"+path,headers=headers,data=body),timeout=30) as res:
            content=res.read().decode().strip()
    except HTTPError as e:
        return {"isError":True,"http":e.code}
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
    return True


if __name__=="__main__":
    raise SystemExit(not verify("cp4-tools.txt",validate))
