#!/bin/sh
set -eu

repo_root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
model=paraphrase-multilingual-MiniLM-L12-v2
revision=e8f8c211226b894fcb81acc59f3b34ba3efd5f42
base_url="https://huggingface.co/sentence-transformers/$model/resolve/$revision"
model_dir="$repo_root/models/$model"
mkdir -p "$model_dir/1_Pooling"

temp_file=
trap 'if [ -n "$temp_file" ]; then rm -f "$temp_file"; fi' EXIT
trap 'exit 1' HUP INT TERM

matches_manifest() {
    [ -f "$1" ] && [ "$(wc -c < "$1")" -eq "$2" ] &&
        { [ -z "$3" ] || [ "$(openssl dgst -sha256 < "$1" | awk '{print $NF}')" = "$3" ]; }
}

while read -r path size checksum; do
    destination="$model_dir/$path"
    if matches_manifest "$destination" "$size" "$checksum"; then
        continue
    fi
    temp_file=$(mktemp "$destination.part.XXXXXXXX")
    printf 'Downloading %s\n' "$path"
    curl --fail --location --silent --show-error --retry 3 --connect-timeout 15 \
        --output "$temp_file" "$base_url/$path"
    if ! matches_manifest "$temp_file" "$size" "$checksum"; then
        printf 'Download failed validation for %s\n' "$path" >&2
        exit 1
    fi
    chmod 644 "$temp_file"
    mv -f "$temp_file" "$destination"
    temp_file=
done <<'MODEL_FILES'
config.json 645
config_sentence_transformers.json 122
modules.json 229
sentence_bert_config.json 53
special_tokens_map.json 239
tokenizer_config.json 526
1_Pooling/config.json 190
sentencepiece.bpe.model 5069051 cfc8146abe2a0488e9e2a0c56de7952f7c11ab059eca145a0a727afce0db2865
tokenizer.json 9081518 2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8
model.safetensors 470641600 eaa086f0ffee582aeb45b36e34cdd1fe2d6de2bef61f8a559a1bbc9bd955917b
MODEL_FILES

printf 'Embedding model ready at %s\n' "$model_dir"
