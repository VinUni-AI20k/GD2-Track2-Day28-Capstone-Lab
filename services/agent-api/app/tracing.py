"""One Langfuse trace `agent-chat` per turn, with spans `chat` and `tool:<name>` (contract H6)."""

import os
from contextlib import contextmanager
from typing import Any

from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider

from app.safety import redact_any

_client: Langfuse | None = None


class _NoSpan:
    def update(self, **_kwargs: Any) -> None:
        pass


def start() -> None:
    """Enable tracing when the project keys are configured."""
    global _client
    public_key = os.environ.get("LANGFUSE_PUBLIC_KEY", "")
    secret_key = os.environ.get("LANGFUSE_SECRET_KEY", "")
    if public_key and secret_key:
        _client = Langfuse(
            public_key=public_key,
            secret_key=secret_key,
            host=os.environ.get("LANGFUSE_HOST", "http://langfuse-web:3000"),
            # A private provider keeps FastAPI's own spans out, so agent-chat is the trace root.
            tracer_provider=TracerProvider(),
            mask=lambda *, data, **_: redact_any(data),
        )


def stop() -> None:
    if _client is not None:
        _client.shutdown()


@contextmanager
def span(name: str, as_type: str = "span", **fields: Any):
    if _client is None:
        yield _NoSpan()
        return
    with _client.start_as_current_observation(name=name, as_type=as_type, **fields) as current:
        yield current


@contextmanager
def turn(user: str, thread_key: str, role: str, message: Any):
    """Root observation; everything started inside becomes part of the same trace."""
    with span("agent-chat", input=message) as root:
        if _client is not None:
            root.update_trace(
                name="agent-chat",
                user_id=user,
                session_id=thread_key,
                input=message,
                metadata={"role": role},
            )
        yield root


def finish(root: Any, output: Any) -> None:
    root.update(output=output)
    if _client is not None:
        root.update_trace(output=output)
