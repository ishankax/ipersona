# Serving with your own vLLM container (candidate 2, and the test rig)

Use this on Vast.ai (or RunPod *pods* if their support confirms the content is allowed, or a
future home server). You pay by the hour while the box exists; `autostop.sh` stops it after
20 idle minutes so the bill matches the chatting.

## Quickest path on Vast.ai (no Docker build)

1. vast.ai → Templates → **vLLM** (the official `vllm/vllm-openai` image) → choose a
   **RTX 3090/4090**, ≥ 40 GB disk → set the **Docker options / environment**:
   `MODEL=yourname/ipersona-nuwan` `HF_TOKEN=hf_...` `INFER_API_KEY=<a long random string>`
   `SERVED_MODEL_NAME=ipersona` `MAX_MODEL_LEN=4096`, and expose port **8000**.
   (With the official image the command is
   `--model $MODEL --served-model-name ipersona --api-key $INFER_API_KEY --max-model-len 4096`.)
2. Rent → wait for *Running* → the *IP:PORT* for port 8000 is your endpoint:
   `INFER_URL=http://IP:PORT/v1`.
3. SSH in and start the watchdog (Account → API key; the instance id is on the card):
   ```bash
   IDLE_MINUTES=20 VAST_API_KEY=... VAST_INSTANCE_ID=123456 nohup bash autostop.sh > autostop.log 2>&1 &
   ```
   (copy `autostop.sh` there with `scp` first).
4. From the Mac:
   ```bash
   python3 infer/smoke_test.py --endpoint http://IP:PORT/v1 --model ipersona --hourly 0.35
   ```

Stopped instances keep the disk for a small storage fee and restart in ~1 min (model already
on disk); destroyed ones are gone. The bot cannot start a stopped Vast.ai instance by itself in
v1 — you start it from the Vast.ai app, then chat. (HF Endpoints wake by themselves; that is
why they are candidate 1.)

## With the Dockerfile (home server, or a host that takes a custom image)

```bash
docker build -t ipersona-vllm infer/vllm_container
```
```bash
docker run --gpus all -p 8000:8000 -v /srv/models/ipersona:/models/ipersona -e INFER_API_KEY=change-me -e MODEL=/models/ipersona ipersona-vllm
```

## Two personas on one GPU

Serve the **base** model once and both adapters as LoRA modules:

```
MODEL=dphn/Dolphin3.0-Llama3.1-8B
LORA_MODULES="nuwan=/models/adapter-nuwan fathima=/models/adapter-fathima"
```

The bot then sends `"model": "nuwan"` or `"model": "fathima"`. Both adapters must share the
base; a Gemma persona and a Llama persona need two servers.

## Memory

| Model | fp16 weights | fits on |
|---|---|---|
| 8B merged | ~16 GB | 24 GB card (3090/4090/L4) at 4k context |
| 12B merged | ~24 GB | needs 4-bit (AWQ/GPTQ copy) on 24 GB, or a 48 GB card |
| 8B + two LoRA adapters | ~16.3 GB | 24 GB card |

For a 16 GB card serve a 4-bit copy (`gguf_host.md`, or AWQ via `llm-compressor`).

## Security

- `INFER_API_KEY` is mandatory (`serve.sh` refuses to start without it). Use 32+ random characters.
- Expose only port 8000; the Cloudflare Worker is the only client. Rotate the key if the IP is
  ever shared.
- No logs of prompts are written by vLLM by default; do not add `--log-requests` in production.
