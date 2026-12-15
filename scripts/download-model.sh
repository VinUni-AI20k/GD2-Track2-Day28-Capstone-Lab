#!/usr/bin/env bash
# Tai mo hinh embedding 384 chieu vao ./models (chi mot lan). Chi can curl + jq (khong can Docker/pip).
set -euo pipefail
cd "$(dirname "$0")/.."
MODEL_DIR="${EMBED_MODEL_DIR:-$(grep -s '^EMBED_MODEL_DIR=' .env | cut -d= -f2)}"
MODEL_DIR="${MODEL_DIR:-paraphrase-multilingual-MiniLM-L12-v2}"
REPO="sentence-transformers/${MODEL_DIR}"
DEST="models/${MODEL_DIR}"

if [ -f "${DEST}/config.json" ] && [ -f "${DEST}/model.safetensors" ]; then
  echo "${DEST} da co, bo qua."; exit 0
fi
mkdir -p "$DEST"
# Chi lay file can cho suy luan (bo onnx/openvino/pytorch_model.bin de tiet kiem dung luong)
files=$(curl -fsS "https://huggingface.co/api/models/${REPO}" | jq -r '.siblings[].rfilename' \
  | grep -E '^(config\.json|modules\.json|sentence_bert_config\.json|config_sentence_transformers\.json|tokenizer\.json|tokenizer_config\.json|special_tokens_map\.json|sentencepiece\.bpe\.model|model\.safetensors|1_Pooling/config\.json)$')
[ -n "$files" ] || { echo "khong lay duoc danh sach file cua ${REPO}" >&2; exit 1; }
for f in $files; do
  mkdir -p "${DEST}/$(dirname "$f")"
  [ -s "${DEST}/${f}" ] && continue
  echo "tai ${f}"
  curl -fL --retry 3 -sS -o "${DEST}/${f}.part" "https://huggingface.co/${REPO}/resolve/main/${f}"
  mv "${DEST}/${f}.part" "${DEST}/${f}"
done
echo "xong: ${DEST} ($(du -sh "$DEST" | cut -f1))"
