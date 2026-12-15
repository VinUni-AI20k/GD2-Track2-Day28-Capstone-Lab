import glob
import hashlib
import json
import os
import uuid

import duckdb
import httpx
import pyarrow as pa

from vinpipe import lake
from vinpipe.steps import StepResult, now_ms, require_contract

DOCS_DIR = os.environ.get("DOCS_DIR", "/data/documents")
LITELLM_URL = os.environ.get("LITELLM_URL", "http://litellm:4000")
QDRANT_URL = os.environ.get("QDRANT_URL", "http://qdrant:6333")
COLLECTION = os.environ.get("QDRANT_COLLECTION", "docs")
EMBED_DIM = 384
BATCH = 16
BRONZE_DOCS = "bronze/documents"
SILVER_DOCS = "silver/documents"
DOCS_SILVER_SOURCE = "state/docs_silver_source.json"
DOCS_STATE = "state/docs_embedded.json"
ROLE_ORDER = ["viewer", "analyst", "admin"]

BRONZE_DOCS_SCHEMA = pa.schema([
    ("doc_id", pa.string()), ("revision", pa.string()), ("op", pa.string()), ("doc_json", pa.string()),
    ("source_file", pa.string()), ("seq", pa.int64()), ("ingested_ms", pa.int64()), ("run_id", pa.string()),
])


def read_source_docs():
    docs = {}
    for path in sorted(glob.glob(os.path.join(DOCS_DIR, "*.json"))):
        with open(path, encoding="utf-8") as fh:
            payload = json.load(fh)
        for doc in payload if isinstance(payload, list) else [payload]:
            doc_id = str(doc.get("id") or "")
            docs[doc_id] = (doc, os.path.basename(path))
    return docs


def revision_of(doc):
    return hashlib.sha256(json.dumps(doc, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def step_docs_bronze(run_id):
    bronze = lake.read(BRONZE_DOCS, schema=BRONZE_DOCS_SCHEMA)
    con = duckdb.connect()
    con.register("b", bronze)
    latest = {r[0]: (r[1], r[2]) for r in con.execute("""
        SELECT doc_id, revision, op FROM (
            SELECT *, row_number() OVER (PARTITION BY doc_id ORDER BY seq DESC) rn FROM b) WHERE rn = 1""").fetchall()}
    next_seq = (con.execute("SELECT max(seq) FROM b").fetchone()[0] or 0) + 1
    source = read_source_docs()
    rows, ts = [], now_ms()
    for doc_id, (doc, fname) in sorted(source.items()):
        rev = revision_of(doc)
        if latest.get(doc_id) == (rev, "u"):
            continue
        rows.append({"doc_id": doc_id, "revision": rev, "op": "u",
                     "doc_json": json.dumps(doc, ensure_ascii=False), "source_file": fname})
    for doc_id, (rev, op) in sorted(latest.items()):
        if op != "d" and doc_id not in source:
            rows.append({"doc_id": doc_id, "revision": rev, "op": "d", "doc_json": None, "source_file": None})
    for i, r in enumerate(rows):
        r.update(seq=next_seq + i, ingested_ms=ts, run_id=run_id)
    if not rows:
        current = lake.version(BRONZE_DOCS)
        embedded = (lake.get_json(DOCS_STATE) or {}).get("bronze_version", -1)
        behind = current is not None and current > embedded
        return StepResult(behind, outputs={BRONZE_DOCS: 0}, inputs=[DOCS_DIR], catching_up=behind)
    lake.write(BRONZE_DOCS, pa.Table.from_pylist(rows, schema=BRONZE_DOCS_SCHEMA), "append")
    return StepResult(True, outputs={BRONZE_DOCS: len(rows)}, inputs=[DOCS_DIR], rows=len(rows),
                      deleted=sum(1 for r in rows if r["op"] == "d"))


def step_docs_silver(run_id):
    bronze_version = lake.version(BRONZE_DOCS)
    con = duckdb.connect()
    con.register("b", lake.read(BRONZE_DOCS, version=bronze_version, schema=BRONZE_DOCS_SCHEMA))
    tbl = con.execute("""
        SELECT doc_id AS id,
               json_extract_string(doc_json, '$.title') AS title,
               json_extract_string(doc_json, '$.category') AS category,
               json_extract_string(doc_json, '$.min_role') AS min_role,
               json_extract_string(doc_json, '$.content') AS content,
               revision, source_file
        FROM (SELECT *, row_number() OVER (PARTITION BY doc_id ORDER BY seq DESC) rn FROM b)
        WHERE rn = 1 AND op <> 'd' ORDER BY id""").arrow()
    version = lake.write(SILVER_DOCS, tbl, "overwrite")
    lake.put_json(DOCS_SILVER_SOURCE, {"bronze_version": bronze_version, "silver_version": version})
    return StepResult(True, outputs={SILVER_DOCS: tbl.num_rows}, inputs=[BRONZE_DOCS], silver_version=version)


def step_docs_contract(run_id):
    from vinpipe.steps import run_contract
    return run_contract(run_id, "docs")


def qdrant_headers():
    return {"api-key": os.environ["QDRANT_API_KEY"]}


def embed(texts, client=None):
    own = client is None
    client = client or httpx.Client(timeout=60)
    try:
        vectors = []
        for i in range(0, len(texts), BATCH):
            resp = client.post(f"{LITELLM_URL}/v1/embeddings",
                               headers={"Authorization": f"Bearer {os.environ['PIPELINE_LLM_KEY']}"},
                               json={"model": "embed", "input": texts[i:i + BATCH]})
            resp.raise_for_status()
            data = sorted(resp.json()["data"], key=lambda d: d["index"])
            for d in data:
                if len(d["embedding"]) != EMBED_DIM:
                    raise ValueError(f"embedding {len(d['embedding'])} chiều, cần {EMBED_DIM}")
                vectors.append(d["embedding"])
        return vectors
    finally:
        if own:
            client.close()


def ensure_collection(client):
    url = f"{QDRANT_URL}/collections/{COLLECTION}"
    resp = client.get(url, headers=qdrant_headers())
    if resp.status_code == 404:
        client.put(url, headers=qdrant_headers(),
                   json={"vectors": {"size": EMBED_DIM, "distance": "Cosine"}}).raise_for_status()
    else:
        resp.raise_for_status()
    for field in ("doc_id", "category", "min_role"):
        client.put(f"{url}/index", headers=qdrant_headers(),
                   json={"field_name": field, "field_schema": "keyword"}).raise_for_status()


def point_id(doc_id):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"vin-day28/{doc_id}"))


def step_docs_embed(run_id):
    require_contract("docs", ["documents"])
    docs = lake.read(SILVER_DOCS).to_pylist()
    with httpx.Client(timeout=60) as client:
        ensure_collection(client)
        vectors = embed([f"{d['title']}\n{d['content']}" for d in docs], client)
        points = [{"id": point_id(d["id"]), "vector": v,
                   "payload": {"doc_id": d["id"], "title": d["title"], "category": d["category"],
                               "min_role": d["min_role"], "content": d["content"], "revision": d["revision"]}}
                  for d, v in zip(docs, vectors)]
        base = f"{QDRANT_URL}/collections/{COLLECTION}/points"
        client.put(f"{base}?wait=true", headers=qdrant_headers(), json={"points": points}).raise_for_status()
        client.post(f"{base}/delete?wait=true", headers=qdrant_headers(), json={"filter": {
            "must_not": [{"key": "doc_id", "match": {"any": [d["id"] for d in docs]}}]}}).raise_for_status()
        count = client.post(f"{base}/count", headers=qdrant_headers(), json={"exact": True}).json()["result"]["count"]
    source = lake.get_json(DOCS_SILVER_SOURCE) or {}
    lake.put_json(DOCS_STATE, {"bronze_version": source.get("bronze_version"), "points": count,
                               "embedded_ms": now_ms()})
    return StepResult(True, outputs={f"qdrant/{COLLECTION}": count}, inputs=[SILVER_DOCS], points=count)


def allowed_roles(role):
    if role not in ROLE_ORDER:
        return ["viewer"] if role == "research" else []
    return ROLE_ORDER[:ROLE_ORDER.index(role) + 1]


def search(query, role="viewer", top_k=3, category=None):
    must = [{"key": "min_role", "match": {"any": allowed_roles(role)}}]
    if category:
        must.append({"key": "category", "match": {"value": category}})
    with httpx.Client(timeout=60) as client:
        vector = embed([query], client)[0]
        resp = client.post(f"{QDRANT_URL}/collections/{COLLECTION}/points/query", headers=qdrant_headers(),
                           json={"query": vector, "limit": top_k, "with_payload": True, "filter": {"must": must}})
        resp.raise_for_status()
        return [{"doc_id": p["payload"]["doc_id"], "title": p["payload"]["title"], "min_role": p["payload"]["min_role"],
                 "score": round(p["score"], 4)} for p in resp.json()["result"]["points"]]
