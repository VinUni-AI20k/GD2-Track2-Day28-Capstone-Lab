import hashlib
import hmac
import json
import time
import jwt
from fastapi import HTTPException
from common import env

WRITE = {"admin", "analyst"}
READ = WRITE | {"viewer"}
ALL = READ | {"research"}
ROLES = dict(describe_dataset=ALL, read_crm=READ, read_erp=WRITE, query_gold=READ,
             get_lineage=READ, search_documents=ALL, get_document=ALL,
             create_credit_request=WRITE, run_python=READ, ask_research_agent=WRITE)
MCP = dict(data=list(ROLES)[:5], knowledge=["search_documents", "get_document"],
           actions=["create_credit_request"])


def issue(sub, role, ttl=3600):
    now = int(time.time())
    return jwt.encode(dict(iss="vin-day28", sub=sub, role=role, iat=now, exp=now+ttl),
                      env("JWT_SECRET"), algorithm="HS256")


def identity(header):
    if not header or not header.startswith("Bearer "):
        raise HTTPException(401, "Missing JWT")
    try:
        decoded = jwt.decode(header[7:], env("JWT_SECRET"), algorithms=["HS256"], issuer="vin-day28",
                             options={"require": ["sub", "role", "exp", "iat"]})
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Invalid JWT") from None
    if decoded["role"] not in ALL:
        raise HTTPException(403, "Unknown role")
    return decoded


def signature(sub, account_id, amount, reason, key):
    raw = json.dumps([sub, account_id, amount, reason, key], ensure_ascii=False).encode()
    return hmac.new(env("APPROVAL_SECRET").encode(), raw, hashlib.sha256).hexdigest()
