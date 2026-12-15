#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

gen_hex() { python3 -c 'import secrets;print(secrets.token_hex(16))'; }
gen_fernet() { python3 -c 'import base64,os;print(base64.urlsafe_b64encode(os.urandom(32)).decode())'; }

touch .env
chmod 600 .env 2>/dev/null || true
added=0
while IFS= read -r line; do
  [[ -z "$line" || "$line" == \#* ]] && continue
  key="${line%%=*}"
  default="${line#*=}"
  if grep -qE "^${key}=.+" .env; then
    continue
  fi
  if [[ -n "$default" ]]; then
    value="$default"
  elif [[ "$key" == *_LLM_KEY || "$key" == LITELLM_MASTER_KEY ]]; then
    value="sk-$(gen_hex)"
  elif [[ "$key" == AIRFLOW_FERNET_KEY ]]; then
    value="$(gen_fernet)"
  else
    value="$(gen_hex)"
  fi
  sed -i "/^${key}=/d" .env
  echo "${key}=${value}" >> .env
  added=$((added + 1))
done < .env.example

echo "init-env: .env có $(grep -c '=' .env) biến, thêm mới ${added}"
if [[ ! -s .llm.env ]]; then
  echo "init-env: CHƯA có .llm.env -> cp .llm.env.example .llm.env rồi điền LLM_API_KEY" >&2
else
  chmod 600 .llm.env 2>/dev/null || true
fi
