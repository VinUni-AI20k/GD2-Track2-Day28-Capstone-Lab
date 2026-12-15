"""Keep secrets and the system prompt out of answers, traces and logs."""

import os
import re
from typing import Any

from app.prompts import SYSTEM_PROMPT

HIDDEN = "[đã ẩn]"
_SECRET_NAME = re.compile(r"(SECRET|PASSWORD|TOKEN|_KEY|_DSN)")
_SECRET_SHAPE = re.compile(
    r"eyJ[\w-]+\.[\w-]+\.[\w-]+"  # JWT
    r"|\b(?:sk|pk)-[A-Za-z0-9_-]{12,}"  # LiteLLM, Langfuse and provider keys
)
_PROMPT_LINES = [line for line in SYSTEM_PROMPT.splitlines() if len(line) >= 40]


def redact(text: str) -> str:
    for name, value in os.environ.items():
        if _SECRET_NAME.search(name) and len(value) >= 8:
            text = text.replace(value, HIDDEN)
    return _SECRET_SHAPE.sub(HIDDEN, text)


def redact_any(data: Any) -> Any:
    if isinstance(data, str):
        return redact(data)
    if isinstance(data, dict):
        return {k: redact_any(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [redact_any(v) for v in data]
    return data


def clean_answer(text: str) -> str:
    """Last line of defence if a document talks the model into printing its prompt."""
    for line in _PROMPT_LINES:
        text = text.replace(line, HIDDEN)
    return redact(text)
