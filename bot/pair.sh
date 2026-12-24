#!/usr/bin/env bash
# Print a one-time 6-digit code to sign the iPersona Android app in (valid 10 minutes, once).
set -euo pipefail
set -a; source "$HOME/ipersona-data/secrets.env"; set +a
W="${WORKER_URL:-https://ipersona-bot.nuwan.workers.dev}"
curl -s -X POST "$W/admin/pair" -H "Authorization: Bearer $ADMIN_TOKEN" | python3 -c "import json,sys;d=json.load(sys.stdin);print('Pairing code:', d['code'], '(valid', d['expires_in']//60, 'minutes, once)')"
