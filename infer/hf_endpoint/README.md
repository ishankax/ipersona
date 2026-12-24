# Serving on Hugging Face Inference Endpoints (candidate 1)

Why this first: your merged model is already in a private HF repo (from `train/merge_export.py`),
HF's content policy only forbids non-consensual sexual content and minors, and the endpoint
scales to zero so you pay only while chatting (≈ $20–29/month at 3–4 sittings a day on an L4;
the 15-minute idle timeout after each sitting is most of the bill, so fewer, longer sittings
cost less — `python3 infer/cost_model.py` shows your own number).
The trade-off: the first message after a quiet spell takes **2–4 minutes** while the GPU
wakes. The bot shows "waking up…" and the daily schedule below keeps it warm in the evening.

## 1. Create the endpoint (console, ~5 minutes)

1. huggingface.co → your private model repo (e.g. `yourname/ipersona-nuwan`) → **Deploy →
   Inference Endpoints** (or ui.endpoints.huggingface.co → **New**).
2. Settings:
   - **Cloud / region:** GCP, a region close to Sri Lanka (`asia-southeast1` Singapore if offered).
   - **Instance:** GPU **L4 · 24 GB** ($0.70/h). (T4 16 GB only fits the 8B model quantised — avoid.)
   - **Container:** **vLLM** (or "Text Generation Inference" if vLLM is not listed).
     Advanced → environment variables:
     `MAX_MODEL_LEN=4096`, `GPU_MEMORY_UTILIZATION=0.90`, `SERVED_MODEL_NAME=ipersona`.
     For a Mistral-Nemo base add `TOKENIZER_MODE=mistral`.
   - **Security:** **Protected** (token required). Never "Public".
   - **Autoscaling:** min replicas **0**, max **1**, scale-to-zero after **15 min** idle.
3. **Create Endpoint**. Wait for *Running* (first build 5–10 min). Copy the URL; the OpenAI base
   is that URL + `/v1`.

## 2. Daily schedule (pre-warm the evening)

Endpoint → **Settings → Autoscaling → Daily schedule**: min replicas **1** from **18:00** to
**00:00** Asia/Colombo, **0** otherwise. Costs 6 h × $0.70 × 30 ≈ **$126/month** — too much;
use **2 hours** of the time you really chat (≈ $42) or skip it and accept the wake-up wait.
Without a schedule the cost is the time actually used plus 15 minutes after each session.

## 3. Test it from the Mac

```bash
export INFER_URL=https://XXXX.endpoints.huggingface.cloud/v1
```
```bash
export INFER_API_KEY=hf_your_read_token
```
```bash
python3 infer/hf_endpoint/wake.py --model ipersona
```
```bash
python3 infer/smoke_test.py --model ipersona --hourly 0.70 --output ~/ipersona-data/out/smoke-hf.json
```

Expect: cold 120–240 s, warm 1–3 s, 25–45 tokens/s on an L4 for an 8B model, ≈ $0.0005 per reply.

## 4. Give it to the bot

The Worker (prompt 05) reads three secrets: `INFER_URL`, `INFER_API_KEY`, `INFER_MODEL`.
Nothing else changes when you move to another host.

## Two adapters, one endpoint

vLLM can serve several LoRA adapters on one base (`--enable-lora --lora-modules
nuwan=<repo> fathima=<repo>`); the bot's `/persona` command then just changes the `model`
field. On HF Endpoints that needs the custom-container path; simpler for v1: two merged repos,
two endpoints, only one awake at a time (each scales to zero on its own).

## If it fails

| Symptom | Cause | Fix |
|---|---|---|
| 503 for minutes, then works | normal wake-up | nothing; the bot shows "waking up…" |
| Build fails with "out of memory" | 12B model in fp16 on L4 | pick A10G 24 GB or serve an AWQ/4-bit copy |
| Replies never stop / contain `<\|eot_id\|>` text | chat template missing in the repo | `merge_export.py` writes `chat_template.jinja`; re-push |
| Replies in English only, formal | wrong model served (base, not merged) | check the repo name in the endpoint |
| 401 | token lacks read access to the private repo | create a **read** token on the account that owns the repo |
