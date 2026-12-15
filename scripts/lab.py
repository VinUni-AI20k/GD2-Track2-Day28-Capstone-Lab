"""Start and independently verify CP1 and CP2. No secret-bearing responses are logged."""
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
from urllib.error import URLError

from generate import DATA, TABLES, generate
from init_env import ENV, LLM, values
from runtime import compose, http, manifest, seed, sql, token_hash, virtual_keys
from storage import buckets


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def verify_services(names, log):
    state = compose("ps", "-a", "--format", "json", capture=True)
    rows = json.loads(state) if state.startswith("[") else [json.loads(line) for line in state.splitlines()]
    services = {item["Service"]: item for item in rows}
    for name in names:
        item = services[name]
        if name == "register-cdc":
            check(item["State"] == "exited" and item["ExitCode"] == 0, "CDC registration failed")
            log("register-cdc exited 0")
        else:
            check(item["Health"] == "healthy", f"{name}: service is not healthy")
            log(f"{name} healthy")
    logs = compose("logs", "--no-color", *names, capture=True)
    for field, value in (values(ENV) | values(LLM)).items():
        if field != "LLM_MODEL" and value and (field.endswith(("_KEY", "_TOKEN", "_PASSWORD", "_SECRET"))):
            check(value not in logs, f"Remove {field} from service logs and rotate before continuing")
    log("No configured secret values found in service logs")


def up():
    compose("up", "-d", "--wait", "--wait-timeout", "220", "postgres", "qdrant",
            "minio", "vllm-embedding", "litellm", "kafka")
    seed()
    print("S3 buckets:", buckets(values(ENV)["MINIO_ROOT_PASSWORD"], create=True))
    virtual_keys(create=True)
    compose("up", "-d", "--wait", "--wait-timeout", "180", "connect")
    compose("up", "-d", "--no-deps", "register-cdc")
    compose("wait", "register-cdc")
    for _ in range(60):
        if connector_running() and {"vin." + t for t in TABLES} <= topics():
            print("CP1 and CP2 services ready. Run make verify.")
            return
        time.sleep(2)
    raise RuntimeError("CDC connector or snapshot topics not ready")


def verify_core(log):
    env, llm = values(ENV), values(LLM)
    verify_services(["postgres", "minio", "qdrant", "vllm-embedding", "litellm"], log)
    log(compose("exec", "-T", "postgres", "pg_isready", "-U", "postgres", "-d", "capstone", capture=True))
    details = sql("SHOW wal_level; SELECT extversion FROM pg_extension WHERE extname='vector';").splitlines()
    check(len(details) == 2 and details[0] == "logical", "Expected logical WAL and pgvector")
    log(f"Postgres wal_level={details[0]} vector={details[1]}")
    log("S3 buckets: " + ", ".join(buckets(env["MINIO_ROOT_PASSWORD"])))
    denied, _ = http(28107, "/collections", allowed=(401, 403))
    allowed, _ = http(28107, "/collections", headers={"api-key": env["QDRANT_API_KEY"]})
    log(f"Qdrant without api-key={denied} with api-key={allowed}")
    status, _ = http(28108, "/health/liveliness", raw=True)
    bad, _ = http(28108, "/v1/models", "sk-invalid-day28-probe", allowed=(401,))
    log(f"LiteLLM liveliness={status} wrong key={bad}")
    virtual_keys()
    log("Virtual keys with budget verified: agent-api, research-agent, pipeline, mcp-knowledge")
    embedding_key = env["PIPELINE_EMBED_KEY"]
    query = f"""SELECT count(*) FROM "LiteLLM_SpendLogs" WHERE api_key='{token_hash(embedding_key)}'
                AND call_type IN ('embedding','aembedding') AND spend=0 AND total_tokens>0;"""
    before = int(sql(query, "litellm"))
    _, result = http(28108, "/v1/embeddings", embedding_key,
                     {"model": "embed", "input": ["Ai được phê duyệt hạn mức?", "Kiểm kê kho thiết bị"]})
    vectors = [x["embedding"] for x in result["data"]]
    check(len(vectors) == 2 and all(len(v) == 384 and all(map(math.isfinite, v))
          and math.hypot(*v) > 0 for v in vectors) and vectors[0] != vectors[1], "Invalid embedding")
    log(f"embed: 2 different 384-dimensional vectors, {result['usage']['total_tokens']} tokens")
    for _ in range(45):
        after = int(sql(query, "litellm"))
        if after > before:
            break
        time.sleep(2)
    check(after > before, "Missing zero-cost embedding spend event after 90 seconds")
    log(f"LiteLLM embedding spend rows {before} -> {after}, cost USD 0")
    _, metrics = http(28108, "/metrics/", env["LITELLM_MASTER_KEY"], raw=True)
    samples = {line.split("{")[0].split()[0] for line in metrics.splitlines() if line.startswith("litellm_")}
    check(samples, "LiteLLM metrics have no samples")
    log(f"LiteLLM /metrics/ {len(samples)} metric names, e.g. {sorted(samples)[0]}")
    if not llm.get("LLM_API_KEY"):
        log("PENDING: chat alias llm requires LLM_API_KEY in .llm.env. Run make up and make verify-cp1.")
        return False
    _, response = http(28108, "/v1/chat/completions", env["AGENT_LLM_KEY"],
                       {"model": "llm", "messages": [{"role": "user",
                        "content": "Hãy trả lời bằng tiếng Việt, một câu ngắn chào người dùng."}]})
    answer = response["choices"][0]["message"]["content"]
    check(answer and answer.strip(), "Empty chat response")
    log(f"Chat via alias llm ({llm['LLM_MODEL']}), HTTP 200, {response['usage']['total_tokens']} tokens")
    log(answer[:240])
    return True


def connector_running():
    _, status = http(28115, "/connectors/day28-postgres/status")
    return status["connector"]["state"] == "RUNNING" and [t["state"] for t in status["tasks"]] == ["RUNNING"]


def kafka(tool, *args):
    return compose("exec", "-T", "kafka", "/opt/kafka/bin/kafka-" + tool + ".sh",
                   "--bootstrap-server", "localhost:9092", *args, capture=True)


def topics():
    return set(kafka("topics", "--list").splitlines())


def records(topic, offset, limit):
    raw = kafka("console-consumer", "--timeout-ms", "8000", "--property", "print.key=true",
                "--topic", topic, "--partition", "0", "--offset", str(offset),
                "--max-messages", str(limit))
    for line in raw.splitlines():
        key, value = line.split("\t", 1)
        event = json.loads(value)
        if event:
            source = event["source"]
            check(topic == f"vin.{source['schema']}.{source['table']}", "Topic/source mismatch")
            yield json.loads(key)["id"], event


def verify_cdc(log):
    verify_services(["kafka", "connect", "register-cdc"], log)
    meta = manifest()
    with TemporaryDirectory() as folder:
        duplicate = generate(meta["seed"], Path(folder))
        check(duplicate == meta, "Seed output is not deterministic")
        for name, expected in meta["sha256"].items():
            actual = hashlib.sha256((DATA / name).read_bytes()).hexdigest()
            check(actual == expected, f"Changed seed file: {name}")
            log(f"seed={meta['seed']} {name} two runs SHA256={expected}")
    docs = json.loads((DATA / "documents.json").read_text(encoding="utf-8"))
    check(len(docs) >= 40 and any(d["min_role"] == "analyst" for d in docs), "Insufficient policies")
    log(f"Vietnamese policies={len(docs)}")
    check(connector_running(), "Connector or task is down")
    expected = {"vin." + t for t in TABLES}
    check(expected <= topics(), "Missing CDC topics")
    log("day28-postgres RUNNING, task 0 RUNNING")
    offsets = kafka("get-offsets", "--topic", r"vin\..*", "--time", "latest")
    ends = {name: int(end) for name, part, end in (row.split(":") for row in offsets.splitlines()) if part == "0"}
    for table, n in zip(TABLES, meta["rows"]):
        topic = "vin." + table
        snapshot = set()
        for key, event in records(topic, 0, ends[topic]):
            if event["op"] == "r":
                check(key == event["after"]["id"], "Snapshot key mismatch")
                check(key not in snapshot, "Duplicate snapshot key")
                snapshot.add(key)
        live = int(sql(f"SELECT count(*) FROM {table};"))
        check(len(snapshot) == n, f"{topic}: snapshot does not match original seed ({len(snapshot)}/{n})")
        log(f"{topic}: snapshot={len(snapshot)}, seed={n}, SQL now={live}")

    # Read only events produced after this offset. Preserve concurrent changes to the test account.
    offset = kafka("get-offsets", "--topic", "vin.crm.accounts", "--time", "latest").split(":")[-1]
    check(offset.isdigit(), "Expected a single partition offset")
    customer, old, timestamp = sql("""SELECT id, credit_vnd, updated_at FROM crm.accounts
        WHERE credit_vnd > 1000000 ORDER BY id LIMIT 1;""").split("|")
    old = int(old)
    new = old - 1_000_000
    t0 = time.monotonic()
    changed_at = sql(f"""UPDATE crm.accounts SET credit_vnd={new}, updated_at=now()
             WHERE id='{customer}' AND updated_at='{timestamp}' AND credit_vnd={old} RETURNING updated_at;""")
    check(changed_at, "Account changed before CDC check")
    try:
        for key, event in records("vin.crm.accounts", offset, 1):
            check(key == customer and event["op"] == "u" and event["after"]["credit_vnd"] == new,
                  "Unexpected CDC update event")
            log(f"vin.crm.accounts offset={offset} op=u key={key} credit_vnd={old} -> {new} "
                f"observed after {time.monotonic() - t0:.2f}s including Kafka CLI startup")
            break
        else:
            raise RuntimeError("No update in Kafka")
    finally:
        restored = sql(f"""UPDATE crm.accounts SET credit_vnd={old}, updated_at='{timestamp}'
                    WHERE id='{customer}' AND credit_vnd={new} AND updated_at='{changed_at}'
                    RETURNING credit_vnd;""")
        check(restored == str(old), "Account changed concurrently. Restore skipped.")
        log(f"Restored {customer} credit_vnd={old} and original timestamp")
    return True


def verify(name, fn):
    path = Path("evidence") / name
    path.parent.mkdir(exist_ok=True)
    secrets = [v for k, v in (values(ENV) | values(LLM)).items() if k != "LLM_MODEL" and v]
    lines = []

    def log(message):
        for secret in secrets:
            message = message.replace(secret, "[redacted]")
        print(message, flush=True)
        lines.append(message)

    log(datetime.now(timezone.utc).isoformat(timespec="seconds"))
    try:
        ok = fn(log)
        log("PASS" if ok else "INCOMPLETE")
    except (RuntimeError, URLError, TimeoutError, KeyError, ValueError) as error:
        log(f"FAIL: {error}")
        ok = False
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return ok


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "up":
        up()
    else:
        results = []
        if action in ("verify", "verify-cp1"):
            results.append(verify("cp1-core.txt", verify_core))
        if action in ("verify", "verify-cp2"):
            results.append(verify("cp2-cdc.txt", verify_cdc))
        sys.exit(0 if results and all(results) else 1)
