"""Create missing local credentials once. Never print secret values."""
import os
from pathlib import Path
import secrets

LLM = Path(".llm.env")
ENV = Path(".env")
VIRTUAL = {"LITELLM_MASTER_KEY", "AGENT_LLM_KEY", "RESEARCH_LLM_KEY",
           "PIPELINE_EMBED_KEY", "KNOWLEDGE_EMBED_KEY"}


def values(path):
    data = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.lstrip().startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                data[key.strip()] = value.strip().strip("'").strip('"')
    return data


def save(path, data):
    content = "".join(f"{k}={v}\n" for k, v in data.items())
    if not path.exists() or path.read_text(encoding="utf-8") != content:
        temp = path.with_suffix(".tmp-" + secrets.token_hex(4))
        with os.fdopen(os.open(temp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8", newline="\n") as out:
            out.write(content)
        temp.replace(path)
    path.chmod(0o600)


def init():
    os.umask(0o077)
    local = values(ENV)
    provider = values(LLM)
    # Older templates included these placeholders in .env.
    for k, default in values(Path(".llm.env.example")).items():
        old = local.pop(k, "")
        if old and provider.get(k) and provider[k] != old:
            raise SystemExit(f"Conflicting {k} values. Keep only the one in .llm.env.")
        provider[k] = provider.get(k) or old or default
    for k in values(Path(".env.example")):
        if not local.get(k):
            local[k] = ("sk-" if k in VIRTUAL else "") + secrets.token_hex(24)
            if k == "LANGFUSE_ENCRYPTION_KEY": local[k] = secrets.token_hex(32)
            if k == "LANGFUSE_PUBLIC_KEY": local[k] = "pk-lf-" + local[k]
            if k == "LANGFUSE_SECRET_KEY": local[k] = "sk-lf-" + local[k]
    save(LLM, provider)
    save(ENV, local)
    print("Local configuration ready (0600). Provider key:",
          "configured" if provider.get("LLM_API_KEY") else "pending in .llm.env")


if __name__ == "__main__":
    init()
