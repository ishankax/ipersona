#!/usr/bin/env bash
# Deploy the Worker with the private settings kept OUTSIDE the repo.
#
#   ~/ipersona-data/bot.env      ALLOWED_USER_IDS, OWNER_NAME, OWNER_RELATION, INFER_URL,
#                                INFER_MODEL (default ipersona), PERSONA_MODELS, TURSO_URL (optional)
#   ~/ipersona-data/secrets.env  BOT_TOKEN, WEBHOOK_SECRET, INFER_API_KEY, ADMIN_TOKEN, TURSO_AUTH_TOKEN (optional)
#
#   bash deploy.sh             # deploy (vars from bot.env)
#   bash deploy.sh --secrets   # also (re)upload the four secrets first
#
# Needs `npx wrangler login` once. Nothing here is written into wrangler.toml.
set -euo pipefail
cd "$(dirname "$0")"
BOT_ENV="${BOT_ENV:-$HOME/ipersona-data/bot.env}"
SECRETS_ENV="${SECRETS_ENV:-$HOME/ipersona-data/secrets.env}"
[[ -f "$BOT_ENV" ]] || { echo "missing $BOT_ENV"; exit 1; }
set -a; source "$BOT_ENV"; set +a

if [[ "${1:-}" == "--secrets" ]]; then
  [[ -f "$SECRETS_ENV" ]] || { echo "missing $SECRETS_ENV"; exit 1; }
  set -a; source "$SECRETS_ENV"; set +a
  for s in BOT_TOKEN WEBHOOK_SECRET INFER_API_KEY ADMIN_TOKEN TURSO_AUTH_TOKEN ASK_API_KEY; do
    if [[ -z "${!s:-}" ]]; then [[ "$s" == TURSO_AUTH_TOKEN || "$s" == ASK_API_KEY ]] && continue; echo "$s is empty in $SECRETS_ENV"; exit 1; fi
    printf '%s' "${!s}" | npx wrangler secret put "$s" >/dev/null && echo "secret $s set"
  done
fi

args=(
  --var "ALLOWED_USER_IDS:${ALLOWED_USER_IDS:?}"
  --var "OWNER_NAME:${OWNER_NAME:?}"
  --var "OWNER_RELATION:${OWNER_RELATION:-close friend}"
  --var "INFER_URL:${INFER_URL:?}"
  --var "INFER_MODEL:${INFER_MODEL:-ipersona}"
)
# An empty --var value is not applied by wrangler (the old value would stay), so optional
# settings are passed only when set; wrangler.toml's "" defaults cover the empty case.
[[ -n "${PERSONA_MODELS:-}" ]] && args+=(--var "PERSONA_MODELS:${PERSONA_MODELS}")
[[ -n "${TURSO_URL:-}" ]] && args+=(--var "TURSO_URL:${TURSO_URL}")
[[ -n "${ASK_GPU_MODEL:-}" ]] && args+=(--var "ASK_GPU_MODEL:${ASK_GPU_MODEL}")
npx wrangler deploy "${args[@]}"
