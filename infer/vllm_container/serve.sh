#!/usr/bin/env bash
# Start vLLM as an OpenAI-compatible server with an API key.
#
# Environment:
#   MODEL                 path under /models, or a HF repo id (needs HF_TOKEN for private repos)
#   SERVED_MODEL_NAME     the name the bot sends as "model" (default ipersona)
#   INFER_API_KEY         required; requests without "Authorization: Bearer <key>" are refused
#   MAX_MODEL_LEN         context length (4096 is plenty for 20 turns + memory)
#   GPU_MEMORY_UTILIZATION 0.90
#   TOKENIZER_MODE        set to "mistral" for a Mistral-Nemo base
#   LORA_MODULES          optional: "nuwan=/models/adapter-nuwan fathima=/models/adapter-fathima"
#                         (then MODEL must be the *base* and the bot selects the adapter by name)
#   PORT                  8000
set -euo pipefail

: "${MODEL:?set MODEL to the merged model path or repo}"
: "${INFER_API_KEY:?set INFER_API_KEY — never run an uncensored endpoint without a key}"
SERVED_MODEL_NAME="${SERVED_MODEL_NAME:-ipersona}"
MAX_MODEL_LEN="${MAX_MODEL_LEN:-4096}"
GPU_MEMORY_UTILIZATION="${GPU_MEMORY_UTILIZATION:-0.90}"
PORT="${PORT:-8000}"

ARGS=(
  --model "$MODEL"
  --served-model-name "$SERVED_MODEL_NAME"
  --api-key "$INFER_API_KEY"
  --max-model-len "$MAX_MODEL_LEN"
  --gpu-memory-utilization "$GPU_MEMORY_UTILIZATION"
  --host 0.0.0.0 --port "$PORT"
  --dtype auto
  --enable-prefix-caching
)
if [[ -n "${TOKENIZER_MODE:-}" ]]; then ARGS+=(--tokenizer-mode "$TOKENIZER_MODE"); fi
if [[ -n "${LORA_MODULES:-}" ]]; then
  ARGS+=(--enable-lora --max-lora-rank 32)
  # shellcheck disable=SC2206
  ARGS+=(--lora-modules ${LORA_MODULES})
fi

echo "[serve] model=$MODEL name=$SERVED_MODEL_NAME ctx=$MAX_MODEL_LEN port=$PORT"
exec python3 -m vllm.entrypoints.openai.api_server "${ARGS[@]}"
