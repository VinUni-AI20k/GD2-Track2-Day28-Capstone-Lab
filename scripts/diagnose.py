"""Concise, credential-redacted service diagnostics."""
from init_env import values, ENV, LLM
import re
from runtime import compose
import sys

for name in sys.argv[1:]:
    if not re.fullmatch("[a-z0-9-]+", name):
        raise SystemExit(1)
    logs = compose("logs", "--no-color", "--tail=55", name, capture=True)
    for v in (values(ENV) | values(LLM)).values():
        if v:
            logs = logs.replace(v, "[redacted]")
    print(re.sub(r"(?i)(bearer |sk-|pk-lf-|eyJ)[^\s\"']+", "[hidden]", logs)[-3200:])
