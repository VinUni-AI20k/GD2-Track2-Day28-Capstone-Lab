"""Download multilingual 384-dim embedding model into ./models for offline vllm-embedding."""

from __future__ import annotations

import os
from pathlib import Path

MODEL_REPO = os.environ.get("EMBED_MODEL_REPO", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")
TARGET_DIR = Path(__file__).resolve().parent.parent / "models" / "paraphrase-multilingual-MiniLM-L12-v2"


def main() -> None:
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    if (TARGET_DIR / "config.json").exists():
        print(f"[SKIP] Model already present at {TARGET_DIR}")
        return
    from huggingface_hub import snapshot_download

    print(f"[DOWNLOAD] {MODEL_REPO} -> {TARGET_DIR}")
    snapshot_download(
        repo_id=MODEL_REPO,
        local_dir=str(TARGET_DIR),
        ignore_patterns=["*.msgpack", "*.h5", "*.ot", "rust_model.ot"],
    )
    print(f"[DONE] Saved offline model to {TARGET_DIR}")


if __name__ == "__main__":
    main()
