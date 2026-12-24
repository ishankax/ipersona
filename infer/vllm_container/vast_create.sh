#!/usr/bin/env bash
# Rent a Vast.ai GPU running vLLM for one model FAMILY: its base model + every trained person's
# LoRA adapter (from the private repos' adapter/ folders), each served under the person's id —
# the names the bot's PERSONA_MODELS uses. The base itself is served too (for /ask on own GPU).
#
#   bash infer/vllm_container/vast_create.sh                 # Dolphin family (Asha, Bimali, Fathima, Chathu Erandi)
#   FAMILY=gemma bash infer/vllm_container/vast_create.sh    # Gemma 4 family (Chathu Dilki, Gihani) — separate GPU
#
# COSTS MONEY from the moment it runs (~$0.40/h on a 4090) until the watchdog stops it.
# Rent only hosts with free bandwidth (2026-11-17: a host billed $3.31 for data transfer).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
set -a; source "$HOME/ipersona-data/secrets.env"; set +a
V="${VASTAI:-$HOME/ipersona-data/venv/bin/vastai}"
FAMILY="${FAMILY:-dolphin}"
GPU="${GPU:-RTX_4090}"
HF_USER="${HF_USER:-nuwanx}"
if [[ "$FAMILY" == "gemma" ]]; then
  BASE="google/gemma-4-E4B"; BASE_NAME="gemma"; PEOPLE="${PEOPLE:-chathu_dilki gihani}"
else
  BASE="dphn/Dolphin3.0-Llama3.1-8B"; BASE_NAME="dolphin"; PEOPLE="${PEOPLE:-asha bimali fathima chathu_erandi}"
fi
B64=$(base64 < "$HOME/.ssh/id_ed25519.pub" | tr -d '\n')
OFFER=$($V search offers "gpu_name=$GPU num_gpus=1 disk_space>=40 verified=true reliability>0.99 inet_down>300 rentable=true cuda_max_good>=12.8 inet_up_cost<0.001 inet_down_cost<0.001" -o dph --raw | python3 -c "
import json,sys
for o in json.load(sys.stdin):
    if 'CN' not in (o.get('geolocation') or ''): print(o['id']); break")
[[ -n "$OFFER" ]] || { echo "no $GPU offer found"; exit 1; }
echo "renting offer $OFFER ($GPU) for $FAMILY: $PEOPLE"
$V create instance "$OFFER" --image vllm/vllm-openai:latest --disk 40 --ssh --direct --label "ipersona-serve" \
  --env "-p 8000:8000 -e PUBKEY_B64=$B64 -e HF_TOKEN=$HF_TOKEN -e INFER_API_KEY=$INFER_API_KEY -e BASE=$BASE -e BASE_NAME=$BASE_NAME -e HF_USER=$HF_USER -e PEOPLE_CSV=${PEOPLE// /,}" \
  --onstart-cmd 'env >> /etc/environment; mkdir -p /workspace /run/sshd /root/.ssh; echo "$PUBKEY_B64" | base64 -d >> /root/.ssh/authorized_keys; chown -R root:root /root/.ssh; chmod 700 /root/.ssh; chmod 600 /root/.ssh/authorized_keys; ssh-keygen -A; pkill -x sshd; /usr/sbin/sshd -o PermitRootLogin=yes -o PubkeyAuthentication=yes -o PasswordAuthentication=no -o StrictModes=no -o AuthorizedKeysFile=/root/.ssh/authorized_keys; cd /workspace; MODS=""; for p in $(echo "$PEOPLE_CSV" | tr "," " "); do python3 -c "import sys;from huggingface_hub import snapshot_download;snapshot_download(sys.argv[1], allow_patterns=[\"adapter/*\"], local_dir=sys.argv[2])" "$HF_USER/ipersona-$p" "/workspace/lora/$p" && MODS="$MODS $p=/workspace/lora/$p/adapter"; done; echo "loras:$MODS" > /workspace/loras.txt; nohup python3 -m vllm.entrypoints.openai.api_server --model "$BASE" --served-model-name "$BASE_NAME" --enable-lora --max-lora-rank 32 --max-loras 4 --lora-modules $MODS --api-key "$INFER_API_KEY" --max-model-len 4096 --gpu-memory-utilization 0.90 --host 0.0.0.0 --port 8000 --dtype auto --enable-prefix-caching > /workspace/vllm.log 2>&1 & echo onstart-done' \
  --raw > "$HOME/ipersona-data/vast_serve.json"
ID=$(python3 -c "import json;print(json.load(open('$HOME/ipersona-data/vast_serve.json'))['new_contract'])")
echo "instance $ID — image download + model load take ~10 min the first time"
for i in $(seq 1 90); do
  st=$($V show instance "$ID" --raw | python3 -c "import json,sys;print(json.load(sys.stdin).get('actual_status'))")
  [[ "$st" == "running" ]] && break
  sleep 15
done
VAST_INSTANCE_ID="$ID" bash "$HERE/vast_wake.sh"
