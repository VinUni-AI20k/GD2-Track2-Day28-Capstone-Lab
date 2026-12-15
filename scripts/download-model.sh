#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
REPO="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
DEST="models/paraphrase-multilingual-MiniLM-L12-v2"
FILES="config.json model.safetensors tokenizer.json tokenizer_config.json special_tokens_map.json modules.json sentence_bert_config.json 1_Pooling/config.json"

mkdir -p "$DEST/1_Pooling"
for f in $FILES; do
  if [[ -s "$DEST/$f" ]]; then
    echo "đã có $f"
    continue
  fi
  echo "tải $f"
  curl -fsSL --retry 3 -o "$DEST/$f.part" "https://huggingface.co/$REPO/resolve/main/$f"
  mv "$DEST/$f.part" "$DEST/$f"
done
du -sh "$DEST"
