import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


COMPOSE = [
    "docker", "compose", "--profile", "core", "-f", "compose.yaml", "-f", "compose.postgres.yaml",
    "-f", "compose.storage.yaml", "-f", "compose.models.yaml",
]
QDRANT = "http://127.0.0.1:28107"
LITELLM = "http://127.0.0.1:28108"
EVIDENCE = Path("evidence/cp1-core.txt")


class VerificationError(Exception):
    pass


def check(condition, failure):
    if not condition:
        raise VerificationError(failure)


def compose(*args):
    result = subprocess.run(
        [*COMPOSE, *args], capture_output=True, text=True, check=False, timeout=90,
    )
    check(result.returncode == 0, f"Docker Compose failed: {' '.join(args[:3])}")
    return result.stdout.strip()


def postgres(sql, database="capstone"):
    return compose(
        "exec", "-T", "postgres", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
        "-U", "postgres", "-d", database, "-c", sql,
    )


def request(url, *, headers=None, payload=None, expected=(200,)):
    request_headers = dict(headers or {})
    encoded = None
    if payload is not None:
        request_headers["Content-Type"] = "application/json"
        encoded = json.dumps(payload).encode()
    try:
        with urlopen(Request(url, data=encoded, headers=request_headers), timeout=120) as response:
            status, body, response_headers = response.status, response.read(), response.headers
    except HTTPError as error:
        status, body, response_headers = error.code, b"", error.headers
    check(status in expected, f"{url} returned HTTP {status}; expected {expected}")
    return status, body, response_headers


def secret(name, env_file):
    env_value = os.environ.get(name)
    if env_value:
        return env_value
    path = Path(env_file)
    check(path.is_file(), f"Set {name} in {env_file}")
    for line in path.read_text().splitlines():
        key, separator, value = line.strip().partition("=")
        if separator and key == name and value.strip():
            return value.strip().strip("\"'")
    raise VerificationError(f"Set {name} in {env_file}")


def verify_core(report):
    ready = compose("exec", "-T", "postgres", "pg_isready", "-U", "postgres", "-d", "capstone")
    report(f"Postgres: {ready}")
    check(postgres("SHOW wal_level") == "logical", "Postgres wal_level must be logical")
    extensions = compose(
        "exec", "-T", "postgres", "psql", "-X", "-U", "postgres", "-d", "capstone", "-c", r"\dx",
    )
    check(re.search(r"^\s*vector\s*\|", extensions, re.MULTILINE), "pgvector missing from \\dx")
    report("Postgres: wal_level=logical; \\dx lists vector")
    expected_databases = {"agent", "airflow", "capstone", "langfuse", "litellm"}
    check(
        expected_databases <= set(postgres("SELECT datname FROM pg_database").splitlines()),
        "CP1 database missing",
    )
    check(postgres("SELECT rolreplication FROM pg_roles WHERE rolname = 'cdc'") == "t",
          "cdc role is missing REPLICATION")
    check(
        postgres("SELECT count(*) FROM pg_namespace WHERE nspname IN ('crm','erp','serving')") == "3",
        "CP1 schema missing",
    )
    report("Postgres: 5 application databases, CRM/ERP/serving schemas and CDC replication role")

    compose("run", "--rm", "--no-deps", "minio-init", "--check")
    report("MinIO: lake, artifacts and langfuse buckets are accessible")

    status, _, _ = request(f"{QDRANT}/collections", expected=(401, 403))
    _, body, _ = request(
        f"{QDRANT}/collections", headers={"api-key": secret("QDRANT_API_KEY", ".env")},
    )
    check("collections" in json.loads(body).get("result", {}), "Qdrant collection list missing")
    report(f"Qdrant: request without key returned HTTP {status}; configured key returned HTTP 200")


def verify_spend(token):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    sql = f"""
        SELECT EXISTS (
            SELECT 1 FROM "LiteLLM_SpendLogs"
            WHERE api_key = '{token_hash}'
              AND call_type IN ('embedding', 'aembedding')
              AND spend = 0
        )
    """
    deadline = time.monotonic() + 105
    while time.monotonic() < deadline:
        if postgres(sql, "litellm") == "t":
            return
        time.sleep(5)
    raise VerificationError("LiteLLM did not persist the embedding spend record before timeout")


def verify_gateway(report, *, skip_chat):
    request(f"{LITELLM}/health/liveliness")
    report("LiteLLM: /health/liveliness returned HTTP 200")
    status, _, _ = request(
        f"{LITELLM}/v1/embeddings",
        headers={"Authorization": "Bearer sk-invalid-cp1"},
        payload={"model": "embed", "input": "kiểm tra xác thực"},
        expected=(401,),
    )
    report(f"LiteLLM: invalid bearer key returned HTTP {status}")

    master = {"Authorization": f"Bearer {secret('LITELLM_MASTER_KEY', '.env')}"}
    _, body, _ = request(
        f"{LITELLM}/key/generate",
        headers=master,
        payload={"models": ["llm", "embed"], "max_budget": 0.5, "duration": "15m"},
    )
    key_info = json.loads(body)
    token = key_info["key"]
    try:
        check(key_info.get("max_budget") == 0.5, "LiteLLM did not confirm the virtual key budget")
        report("LiteLLM: created a temporary virtual key with a USD 0.50 budget")
        headers = {"Authorization": f"Bearer {token}"}
        if not skip_chat:
            _, body, _ = request(
                f"{LITELLM}/v1/chat/completions", headers=headers,
                payload={"model": "llm", "messages": [
                    {"role": "user", "content": "Hãy trả lời bằng một lời chào tiếng Việt."},
                ]},
            )
            message = json.loads(body)["choices"][0]["message"]["content"]
            check(isinstance(message, str) and message.strip(), "LiteLLM chat returned empty content")
            report("LiteLLM: alias llm returned a nonempty chat completion")

        _, body, _ = request(
            f"{LITELLM}/v1/embeddings", headers=headers,
            payload={"model": "embed", "input": ["Ai duyệt hạn mức tín dụng?"]},
        )
        vector = json.loads(body)["data"][0]["embedding"]
        check(len(vector) == 384, f"expected 384 embedding dimensions, got {len(vector)}")
        report(f"LiteLLM: alias embed returned a {len(vector)}-dimensional vector")

        _, metrics, _ = request(f"{LITELLM}/metrics/", headers=master)
        check(re.search(rb"^litellm_\w+(?:\{|\s)", metrics, re.MULTILINE),
              "LiteLLM metrics scrape has no litellm_* samples")
        report("LiteLLM: /metrics/ contains litellm_* samples")
        verify_spend(token)
        report("LiteLLM: embedding request persisted in spend logs at USD 0.00")
    finally:
        request(f"{LITELLM}/key/delete", headers=master, payload={"keys": [token]})


def main():
    parser = argparse.ArgumentParser()
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--core", action="store_true", help="only check Postgres, MinIO and Qdrant")
    modes.add_argument("--skip-chat", action="store_true", help="check core and the local embedding path")
    args = parser.parse_args()
    lines = []

    def report(line):
        print(line, flush=True)
        lines.append(line)

    report(f"CP1 · {datetime.now(timezone.utc).isoformat(timespec='seconds')}")
    verify_core(report)
    if args.core:
        return
    if not args.skip_chat:
        secret("LLM_API_KEY", ".llm.env")
    verify_gateway(report, skip_chat=args.skip_chat)
    if args.skip_chat:
        return
    report("CP1 PASS")
    with tempfile.NamedTemporaryFile(mode="w", dir=EVIDENCE.parent, delete=False) as log:
        log.write("\n".join(lines) + "\n")
    Path(log.name).replace(EVIDENCE)


if __name__ == "__main__":
    try:
        main()
    except (VerificationError, URLError, TimeoutError, FileNotFoundError,
            subprocess.TimeoutExpired, ValueError, KeyError, IndexError) as error:
        # Error responses and credentials stay out of the evidence and console.
        message = str(error) if isinstance(error, VerificationError) else type(error).__name__
        sys.exit(f"CP1 verification failed: {message}")
