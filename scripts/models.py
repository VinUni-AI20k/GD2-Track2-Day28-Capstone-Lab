"""Download only the pinned tokenizer and CPU graph required by the offline service."""
import hashlib
import platform
import subprocess
from pathlib import Path

BASE = ("https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2/"
        "resolve/e8f8c211226b894fcb81acc59f3b34ba3efd5f42/")
ARM = platform.machine().lower() in ("arm64", "aarch64")
GRAPH = ("onnx/model_qint8_arm64.onnx", "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672") if ARM else (
    "onnx/model_quint8_avx2.onnx", "98a01d88b7de996cdea58c32ca71208c09968d143798814b2ea09d3439dc334f")


def matches(path, expected):
    if not path.is_file():
        return False
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == expected


def fetch(name, remote, sha):
    path = Path("models") / name
    if not matches(path, sha):
        temp = path.with_suffix(".part")
        subprocess.run(["curl", "-fsSL", "--retry", "3", "--connect-timeout", "20",
                        "--max-time", "900", "-o", str(temp), BASE + remote], check=True)
        if not matches(temp, sha):
            raise RuntimeError(f"Invalid SHA-256: {remote}")
        temp.replace(path)
    print(f"Verified {remote} sha256={sha}")


if __name__ == "__main__":
    Path("models").mkdir(exist_ok=True)
    fetch("tokenizer.json", "tokenizer.json", "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8")
    fetch("model.onnx", *GRAPH)
