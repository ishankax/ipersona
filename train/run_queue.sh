#!/usr/bin/env bash
# Train several personas one after another on ONE rented GPU, push each to its private HF repo,
# keep the small things, then (optionally) destroy the box so it stops billing.
#
# Layout on the box (/workspace):
#   train/                 this folder
#   bundles/<id>/          each person's upload/ folder (train.canary.jsonl, val.jsonl, style_card.txt …)
#   queue.tsv              one line per person:  id <TAB> base-key <TAB> display name [<TAB> limit]
# Environment: HF_TOKEN, HF_USER (repo owner), CORRESPONDENT, RELATION,
#   SELF_DESTROY=1 (default) uses Vast's in-container CONTAINER_ID/CONTAINER_API_KEY when present,
#   MAX_HOURS=4 hard cap — the box destroys itself after that whatever happens.
#   PUSH_MERGED=0 (default): push only the adapter (~0.3 GB). The merged fp16 model is 16 GB and
#   some hosts bill upload per GB ($2.31 for three models on 2026-11-17). Serve base + adapters.
# Results: /workspace/results/<id>/{adapter/,train_log.json,run_config.json,smoke_chat.json,status}
#   and /workspace/results/SUMMARY.tsv.  Launch:
#   nohup bash /workspace/train/run_queue.sh > /workspace/queue.log 2>&1 < /dev/null &
set -u
cd /workspace
PY=$(command -v python3 || command -v python)
export TOKENIZERS_PARALLELISM=false HF_HUB_ENABLE_HF_TRANSFER=${HF_HUB_ENABLE_HF_TRANSFER:-0}
: "${HF_TOKEN:?}" "${HF_USER:?}"
CORRESPONDENT=${CORRESPONDENT:-the owner}; RELATION=${RELATION:-close friend}
SELF_DESTROY=${SELF_DESTROY:-1}; MAX_HOURS=${MAX_HOURS:-4}; PUSH_MERGED=${PUSH_MERGED:-0}
mkdir -p results

destroy_self() {
  [[ "$SELF_DESTROY" == "1" && -n "${CONTAINER_ID:-}" && -n "${CONTAINER_API_KEY:-}" ]] || { echo "== self-destroy not available (no CONTAINER_ID/API key) — destroy from the Mac"; return; }
  echo "== $(date -u) destroying instance $CONTAINER_ID"
  curl -s -X DELETE "https://console.vast.ai/api/v0/instances/${CONTAINER_ID}/" -H "Authorization: Bearer ${CONTAINER_API_KEY}"; echo
}
# hard cap: whatever happens, stop billing after MAX_HOURS
( sleep $(( MAX_HOURS * 3600 )); [[ -f /workspace/KEEP ]] && exit 0; echo "== MAX_HOURS reached"; destroy_self ) &

echo "== $(date -u) start  gpu=$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null)"
$PY -c "import unsloth, trl, transformers, peft; print('unsloth', unsloth.__version__, 'trl', trl.__version__, 'transformers', transformers.__version__)" 2>&1 | tail -1
printf "id\tbase\twindows\tminutes\tfinal_eval_loss\tstatus\n" > results/SUMMARY.tsv

prev_base=""
while IFS=$'\t' read -r id base name limit; do
  [[ -z "$id" || "$id" == \#* ]] && continue
  out=/workspace/out-$id; res=results/$id; mkdir -p "$res"
  b=bundles/$id
  # free the previous base's cache when the base changes (disk)
  if [[ -n "$prev_base" && "$prev_base" != "$base" ]]; then rm -rf ~/.cache/huggingface/hub/models--* 2>/dev/null; echo "== cleared HF cache"; fi
  prev_base=$base
  extra=(); [[ -n "${limit:-}" ]] && extra=(--limit "$limit")
  echo "== $(date -u) TRAIN $id ($name) base=$base ${limit:+limit=$limit}"
  t0=$(date +%s)
  $PY train/unsloth_qlora.py --train $b/train.canary.jsonl --val $b/val.jsonl --outdir "$out" --base "$base" --profile first "${extra[@]}" 2>&1 \
    | grep -v -E "^\s*[0-9]+%\||it/s\]|s/it\]" | tail -n 40
  if [[ ! -d "$out/adapter" ]]; then echo "FAILED train" > "$res/status"; printf "%s\t%s\t-\t-\t-\tFAILED train\n" "$id" "$base" >> results/SUMMARY.tsv; continue; fi
  cp -r "$out/adapter" "$out/train_log.json" "$out/run_config.json" "$res/" 2>/dev/null
  if [[ -n "${limit:-}" ]]; then echo "smoke ok" > "$res/status"; printf "%s\t%s\tsmoke\t-\t-\tsmoke ok\n" "$id" "$base" >> results/SUMMARY.tsv; rm -rf "$out"; continue; fi

  echo "== $(date -u) MERGE + PUSH $id → $HF_USER/ipersona-$id"
  push_flag=(); [[ "$PUSH_MERGED" == "1" ]] || push_flag=(--skip-push)
  HF_REPO="$HF_USER/ipersona-$id" $PY train/merge_export.py --adapter "$out/adapter" --outdir "$out" --val $b/val.jsonl "${push_flag[@]}" 2>&1 | grep -v "Loading weights\|Writing model shards" | tail -n 12
  # the adapter too (small): lets one vLLM serve several personas of the same base as LoRAs
  $PY - "$out/adapter" "$HF_USER/ipersona-$id" <<'PYEOF' 2>&1 | tail -2
import os, sys
from huggingface_hub import HfApi
api = HfApi(token=os.environ["HF_TOKEN"])
api.create_repo(sys.argv[2], private=True, exist_ok=True)
api.upload_folder(folder_path=sys.argv[1], repo_id=sys.argv[2], path_in_repo="adapter", commit_message="LoRA adapter")
print("adapter pushed")
PYEOF
  if [[ -d "$out/merged" ]]; then
    echo "== $(date -u) SMOKE CHAT $id"
    $PY train/smoke_chat.py --local "$out/merged" --subject "$name" --correspondent "$CORRESPONDENT" --relation "$RELATION" \
        --style-card $b/style_card.txt --output "$res/smoke_chat.json" 2>&1 | grep -v -E "Loading weights|SyntaxWarning|Configuration class|torch_dtype|clean_up_tokenization" | tail -n 30
    st="ok"
  else
    st="FAILED merge"
  fi
  mins=$(( ($(date +%s) - t0) / 60 ))
  ev=$($PY -c "import json;h=json.load(open('$out/train_log.json')).get('history',[]);e=[r['eval_loss'] for r in h if 'eval_loss' in r];print(round(e[-1],3) if e else '-')" 2>/dev/null)
  wins=$($PY -c "import json;print(json.load(open('$out/run_config.json'))['train_stats']['windows'])" 2>/dev/null)
  echo "$st" > "$res/status"
  printf "%s\t%s\t%s\t%s\t%s\t%s\n" "$id" "$base" "$wins" "$mins" "$ev" "$st" >> results/SUMMARY.tsv
  rm -rf "$out"                                   # merged fp16 is in the HF repo; free the disk
done < queue.tsv

echo "== $(date -u) ALL DONE"; cat results/SUMMARY.tsv
touch results/ALL_DONE
# give the Mac 20 minutes to download results/, then stop billing.
# To keep the box:  touch /workspace/KEEP   (checked after the wait — never kill the sleep,
# that makes the destroy run at once: it happened on 2026-11-17).
( sleep 1200; [[ -f /workspace/KEEP ]] && { echo "== KEEP found: not destroying"; exit 0; }; destroy_self ) &
