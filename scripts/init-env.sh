#!/bin/sh
set -eu

umask 077
if [ -f .env ]; then
    exit 0
fi

temporary_env=$(mktemp ./.env.tmp.XXXXXXXX)
trap 'rm -f "$temporary_env"' EXIT
trap 'exit 1' HUP INT TERM

while IFS= read -r line; do
    case "$line" in
        ''|'#'*|LLM_*) continue ;;
    esac

    name=${line%%=*}
    secret=$(openssl rand -hex 24)
    case "$name" in
        LITELLM_MASTER_KEY) secret=sk-$secret ;;
    esac
    printf '%s=%s\n' "$name" "$secret"
done < .env.example > "$temporary_env"

# Publish the complete file without replacing another invocation's credentials.
if ! ln "$temporary_env" .env && [ ! -f .env ]; then
    exit 1
fi
