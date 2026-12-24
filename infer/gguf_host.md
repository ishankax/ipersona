# Fallback: serving the Q4_K_M GGUF with llama.cpp

When vLLM fights the chosen base (new architecture, tokenizer quirks), or on a 16 GB / 8 GB
card, serve the GGUF from `train/merge_export.py --gguf` instead. Same OpenAI-compatible API,
same bot, slower (≈ 15–25 tok/s on a 3090 for an 8B Q4_K_M, more on a 4090).

## Docker (official llama.cpp server image, CUDA)

```bash
docker run --gpus all -p 8000:8000 -v /srv/models:/models ghcr.io/ggml-org/llama.cpp:server-cuda -m /models/ipersona-Q4_K_M.gguf --host 0.0.0.0 --port 8000 --api-key change-me -c 4096 -ngl 99 --jinja --alias ipersona
```

- `--jinja` makes it use the chat template stored in the GGUF (written by `merge_export.py`).
  Without it, Llama-3.1 markers are emitted as text.
- `-ngl 99` puts every layer on the GPU; on an 8 GB card use `-ngl 24` for an 8B Q4_K_M.
- `--api-key` is mandatory, as with vLLM.
- The Vulkan image (`server-vulkan`) is the one for the RX 580 if the home server returns.

## koboldcpp (one binary, same API)

```bash
./koboldcpp --model ipersona-Q4_K_M.gguf --port 8000 --contextsize 4096 --gpulayers 99 --password change-me --usecublas
```

koboldcpp exposes `/v1/chat/completions` too; set `INFER_URL=http://HOST:8000/v1`.

## Sampling

Both honour `temperature`, `min_p` and `repetition_penalty`/`repeat_penalty` from the request;
the bot sends the plan's values (0.9 / 0.05 / 1.05).

## Check

```bash
python3 infer/smoke_test.py --endpoint http://HOST:8000/v1 --model ipersona --hourly 0.25
```
