"""Host-side helpers shared by startup and verification."""
import hashlib
import json
import subprocess
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from generate import DATA, TABLES
from init_env import ENV, values


def compose(*args, stdin=None, capture=False):
    result = subprocess.run(["docker", "compose", *args], text=True, encoding="utf-8", input=stdin,
                            stdout=subprocess.PIPE if capture else None,
                            stderr=subprocess.PIPE if capture else None)
    if result.returncode:
        raise RuntimeError(f"docker compose {args[0]} failed ({result.returncode}). Check local service logs.")
    return result.stdout.strip() if capture else None


def sql(query, db="capstone"):
    return compose("exec", "-T", "postgres", "psql", "-X", "-U", "postgres", "-d", db,
                   "-v", "ON_ERROR_STOP=1", "-qAt", stdin=query, capture=True)


def manifest():
    return json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))


def seed():
    meta = manifest()
    checksum = hashlib.sha256((DATA / "manifest.json").read_bytes()).hexdigest()
    current = sql("SELECT seed, checksum FROM public.seed_info;")
    if current:
        if current != f"{meta['seed']}|{checksum}":
            raise RuntimeError("Seed changed. Use an empty lab volume or restore the original SEED.")
        print("Seed already loaded. Preserving CRM/ERP changes.")
        return
    statements = ["BEGIN;"]
    for table in TABLES:
        path = DATA / f"{table}.csv"
        if hashlib.sha256(path.read_bytes()).hexdigest() != meta["sha256"][path.name]:
            raise RuntimeError(f"Invalid input: {path.name}")
        statements.extend([f"COPY {table} FROM STDIN WITH (FORMAT csv);", path.read_text(encoding="utf-8").rstrip("\n"), r"\."])
    statements.extend([f"INSERT INTO public.seed_info(seed, checksum) VALUES ({int(meta['seed'])}, '{checksum}');", "COMMIT;"])
    sql("\n".join(statements))
    print("Seed loaded:", meta["seed"], meta["rows"][:3])


def http(port, path, key=None, payload=None, headers=None, allowed=(200,), raw=False):
    headers = dict(headers or {})
    if key:
        headers["Authorization"] = "Bearer " + key
    if payload is not None:
        headers["Content-Type"] = "application/json"
    req = Request(f"http://127.0.0.1:{port}{path}", headers=headers,
                  data=json.dumps(payload).encode() if payload is not None else None)
    try:
        response = urlopen(req, timeout=75)
    except HTTPError as err:
        response = err
    with response:
        if response.status not in allowed:
            raise RuntimeError(f"{path} HTTP {response.status}")
        content = response.read().decode()
        return response.status, content if raw or response.status >= 400 else json.loads(content)


KEYS = {
    "AGENT_LLM_KEY": ("agent-api", ["llm"], 1.0),
    "RESEARCH_LLM_KEY": ("research-agent", ["llm"], 0.5),
    "PIPELINE_EMBED_KEY": ("pipeline", ["embed"], 0.25),
    "KNOWLEDGE_EMBED_KEY": ("mcp-knowledge", ["embed"], 0.25),
}


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def virtual_keys(create=False):
    env = values(ENV)
    for name, (service, models, limit) in KEYS.items():
        query = f"""SELECT max_budget FROM "LiteLLM_VerificationToken"
                    WHERE token='{token_hash(env[name])}' AND key_alias='{service}';"""
        found = sql(query, "litellm")
        if not found and create:
            http(28108, "/key/generate", env["LITELLM_MASTER_KEY"],
                 dict(key=env[name], key_alias=service, models=models, max_budget=limit),
                 allowed=(200, 201))
            found = sql(query, "litellm")
        if not found or float(found) != limit:
            raise RuntimeError(f"Virtual key or budget missing: {service}")
        print(f"{service}: {models[0]}, budget USD {limit:.2f}")
