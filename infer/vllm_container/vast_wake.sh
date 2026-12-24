#!/usr/bin/env bash
# Wake the Vast.ai vLLM box: start it if stopped, wait for the model, restart the idle
# watchdog, point the bot at the (possibly new) address and redeploy the Worker.
#
#   bash infer/vllm_container/vast_wake.sh
#
# Instance id: $VAST_INSTANCE_ID, else ~/ipersona-data/vast_serve.json (written at rental).
# Needs ~/ipersona-data/secrets.env (INFER_API_KEY, VAST_API_KEY), the vastai CLI in
# ~/ipersona-data/venv, and the `vastserve` alias in ~/.ssh/config (updated here).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$HERE/../.." && pwd)
set -a; source "$HOME/ipersona-data/secrets.env"; set +a
V="${VASTAI:-$HOME/ipersona-data/venv/bin/vastai}"
ID="${VAST_INSTANCE_ID:-$(python3 -c "import json;print(json.load(open('$HOME/ipersona-data/vast_serve.json'))['new_contract'])")}"

state=$($V show instance "$ID" --raw 2>/dev/null | python3 -c "import json,sys;print(json.load(sys.stdin).get('actual_status'))" 2>/dev/null || true)
if [[ -z "$state" || "$state" == "None" ]]; then
  echo "instance $ID no longer exists (destroyed). Rent a new one: bash $HERE/vast_create.sh"; exit 1
fi
if [[ "$state" != "running" ]]; then $V start instance "$ID" >/dev/null; echo "starting instance $ID (was: $state)"; fi
st=""; ip=""; port=""
for i in $(seq 1 60); do
  info=$($V show instance "$ID" --raw | python3 -c "import json,sys;d=json.load(sys.stdin);p=(d.get('ports') or {}).get('8000/tcp') or [{}];print(d.get('actual_status'), d.get('public_ipaddr'), p[0].get('HostPort',''))")
  set -- $info; st=${1:-}; ip=${2:-}; port=${3:-}
  [[ "$st" == "running" && -n "$port" ]] && break
  sleep 10
done
[[ "$st" == "running" && -n "$port" ]] || { echo "instance not running ($st)"; exit 1; }

URL="http://${ip}.nip.io:${port}/v1"      # Workers cannot fetch a bare IP (Cloudflare error 1003)
PROBE="http://${ip}:${port}/v1"           # probe by IP: some home/office filters block nip.io names
echo "endpoint $URL — waiting for the model (1–3 min from a stopped box)"
code=""
for i in $(seq 1 90); do
  code=$(curl -s -o /dev/null -w '%{http_code}' -m 10 -H "Authorization: Bearer $INFER_API_KEY" "$PROBE/models" || true)
  [[ "$code" == "200" ]] && break
  sleep 10
done
[[ "$code" == "200" ]] || { echo "model did not come up (last HTTP code $code) — see: ssh vastserve tail /workspace/vllm.log"; exit 1; }

# A stopped box loses its processes: restart the idle watchdog.
sshport=$($V ssh-url "$ID" | sed 's/.*://')
if grep -q '^Host vastserve' "$HOME/.ssh/config" 2>/dev/null; then
  python3 - "$ip" "$sshport" <<'PY'
import os,re,sys
p=os.path.expanduser('~/.ssh/config'); s=open(p).read()
s=re.sub(r'(Host vastserve\n(?:  .*\n)*?)  HostName .*', lambda m: m.group(1)+'  HostName '+sys.argv[1], s)
s=re.sub(r'(Host vastserve\n(?:  .*\n)*?)  Port .*', lambda m: m.group(1)+'  Port '+sys.argv[2], s)
open(p,'w').write(s)
PY
fi
if scp -q "$HERE/autostop.sh" vastserve:/workspace/ 2>/dev/null && \
   ssh vastserve "pkill -f '[a]utostop.sh'; export IDLE_MINUTES=${IDLE_MINUTES:-30} VAST_API_KEY=$VAST_API_KEY VAST_INSTANCE_ID=$ID PORT=8000; nohup setsid bash /workspace/autostop.sh > /workspace/autostop.log 2>&1 < /dev/null & disown; sleep 2; pgrep -f '[a]utostop.sh' >/dev/null" 2>/dev/null; then
  echo "idle watchdog running (${IDLE_MINUTES:-30} min)"
else
  echo "WARNING: could not start autostop.sh over ssh — stop the box yourself: bash infer/vllm_container/vast_sleep.sh"
fi

sed -i '' "s#^INFER_URL=.*#INFER_URL=$URL#" "$HOME/ipersona-data/bot.env"
bash "$ROOT/bot/deploy.sh" | grep -E "Deployed|rror" || true
echo "bot now points at $URL"
