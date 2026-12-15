"""OpenAI-compatible 384-dim multilingual embedding server (offline local model)."""

from __future__ import annotations

import os
from fastapi import FastAPI
from pydantic import BaseModel
from sentence_transformers import SentenceTransformer

MODEL_PATH = os.environ.get("MODEL_PATH", "/models/paraphrase-multilingual-MiniLM-L12-v2")
SERVED_NAME = os.environ.get("SERVED_MODEL_NAME", "embed")

app = FastAPI(title="Local Embedding Server")
model = SentenceTransformer(MODEL_PATH, local_files_only=True)


class EmbedRequest(BaseModel):
    model: str = SERVED_NAME
    input: str | list[str]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/embeddings")
def embeddings(req: EmbedRequest) -> dict:
    texts = [req.input] if isinstance(req.input, str) else req.input
    vecs = model.encode(texts, normalize_embeddings=True).tolist()
    total_tokens = sum(max(1, len(t.split())) for t in texts)
    return {
        "object": "list",
        "model": SERVED_NAME,
        "data": [
            {"object": "embedding", "index": idx, "embedding": vec}
            for idx, vec in enumerate(vecs)
        ],
        "usage": {"prompt_tokens": total_tokens, "total_tokens": total_tokens},
    }
