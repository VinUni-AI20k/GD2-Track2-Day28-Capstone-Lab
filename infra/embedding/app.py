"""Local OpenAI-compatible MiniLM embedding server for low-memory CPU hosts."""
import numpy as np
import onnxruntime as ort
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from tokenizers import Tokenizer

app = FastAPI(docs_url=None, redoc_url=None)
tokenizer = Tokenizer.from_file("/models/tokenizer.json")
tokenizer.enable_truncation(max_length=512)
tokenizer.enable_padding(pad_id=tokenizer.token_to_id("<pad>"), pad_token="<pad>")
options = ort.SessionOptions()
options.intra_op_num_threads = 2
options.inter_op_num_threads = 1
encoder = ort.InferenceSession("/models/model.onnx", options, providers=["CPUExecutionProvider"])


class Request(BaseModel):
    model: str
    input: str | list[str]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/v1/embeddings")
def embed(body: Request):
    texts = [body.input] if isinstance(body.input, str) else body.input
    if body.model != "embed" or not 1 <= len(texts) <= 16 or any(len(t) > 16000 for t in texts):
        raise HTTPException(400, "Expected model embed and a batch of 1 to 16 texts")
    tokens = tokenizer.encode_batch(texts)
    mask = np.array([t.attention_mask for t in tokens], dtype=np.int64)
    batch = {"input_ids": np.array([t.ids for t in tokens], dtype=np.int64),
             "attention_mask": mask, "token_type_ids": np.zeros_like(mask)}
    hidden = encoder.run(None, {v.name: batch[v.name] for v in encoder.get_inputs()})[0]
    # Mean-pool only unpadded tokens, then normalize for cosine similarity.
    weights = mask[:, :, None].astype(np.float32)
    vectors = (hidden * weights).sum(1) / weights.sum(1).clip(min=1)
    vectors /= np.linalg.norm(vectors, axis=1, keepdims=True).clip(min=1e-12)
    if vectors.shape != (len(texts), 384) or not np.isfinite(vectors).all():
        raise HTTPException(500, "Invalid encoder output")
    count = int(mask.sum())
    return {"object": "list", "model": "embed",
            "data": [{"object": "embedding", "index": i, "embedding": v.tolist()}
                     for i, v in enumerate(vectors)],
            "usage": {"prompt_tokens": count, "total_tokens": count}}
