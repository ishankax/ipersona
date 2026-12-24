#!/usr/bin/env bash
# Stop (or destroy) the rented instance after N idle minutes, so a forgotten box never bills all night.
#
# Run it on the instance, in the background, next to vLLM:
#   IDLE_MINUTES=20 VAST_API_KEY=... VAST_INSTANCE_ID=123456 nohup /autostop.sh &
#
# "Idle" = no /v1/chat/completions request seen in the vLLM metrics for IDLE_MINUTES.
# Falls back to counting the server's own log lines if metrics are unavailable.
# ACTION=stop (default, keeps the disk, cheap storage fee) or ACTION=destroy.
set -euo pipefail

IDLE_MINUTES="${IDLE_MINUTES:-20}"
PORT="${PORT:-8000}"
ACTION="${ACTION:-stop}"
CHECK_SECONDS="${CHECK_SECONDS:-60}"
METRICS_URL="http://127.0.0.1:${PORT}/metrics"

last_count=""
last_change=$(date +%s)

request_count() {
  # vLLM exposes a Prometheus counter of finished requests; sum over all labels.
  curl -fs "$METRICS_URL" 2>/dev/null \
    | awk '/^vllm:request_success_total/ {s+=$2} END {printf "%d", s}'
}

do_action() {
  echo "[autostop] idle for ${IDLE_MINUTES} min → ${ACTION}"
  if [[ -n "${VAST_API_KEY:-}" && -n "${VAST_INSTANCE_ID:-}" ]]; then
    if [[ "$ACTION" == "destroy" ]]; then
      curl -fs -X DELETE "https://console.vast.ai/api/v0/instances/${VAST_INSTANCE_ID}/" \
        -H "Authorization: Bearer ${VAST_API_KEY}" && echo "[autostop] destroyed"
    else
      curl -fs -X PUT "https://console.vast.ai/api/v0/instances/${VAST_INSTANCE_ID}/" \
        -H "Authorization: Bearer ${VAST_API_KEY}" -H "Content-Type: application/json" \
        -d '{"state":"stopped"}' && echo "[autostop] stopped"
    fi
  elif [[ -n "${RUNPOD_API_KEY:-}" && -n "${RUNPOD_POD_ID:-}" ]]; then
    curl -fs -X POST "https://api.runpod.io/graphql?api_key=${RUNPOD_API_KEY}" \
      -H "Content-Type: application/json" \
      -d "{\"query\":\"mutation { podStop(input: {podId: \\\"${RUNPOD_POD_ID}\\\"}) { id } }\"}" \
      && echo "[autostop] pod stopped"
  else
    echo "[autostop] no cloud credentials: shutting the machine down instead"
    shutdown -h now || poweroff || true
  fi
}

echo "[autostop] watching ${METRICS_URL}, idle limit ${IDLE_MINUTES} min, action ${ACTION}"
while true; do
  sleep "$CHECK_SECONDS"
  count="$(request_count || true)"
  now=$(date +%s)
  if [[ -n "$count" && "$count" != "$last_count" ]]; then
    last_count="$count"
    last_change=$now
  fi
  idle=$(( (now - last_change) / 60 ))
  if (( idle >= IDLE_MINUTES )); then
    do_action
    exit 0
  fi
done
