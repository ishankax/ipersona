# iPersona training — rent a GPU for an hour, come back with a model

What you get at the end: an **adapter** (the small file that turns the base model into the
person), a **merged model** in your private Hugging Face repo (what the bot serves), and
optionally a **GGUF** file (for llama.cpp-style hosts or a future home server).

Cost: **$1–3** on a rented RTX 3090/4090, or $0 on Kaggle (slower, 12-hour sessions).

## 0. Before you start (once)

| Need | Where | Why |
|---|---|---|
| `train.jsonl`, `val.jsonl` | `~/ipersona-data/out/<person>/dataset/` (from `ingest/run.py --consent-confirmed`, ideally rebuilt with `--style-card`, see `singlish/README.md` step 5) | the data |
| Base model decision | top of `~/ipersona-data/out/<person>/stats.md` | `--base dolphin-llama3.1-8b` (Latin-script) or `--base gemma-4-e4b` (Sinhala script > 15 %) |
| Hugging Face account + token | huggingface.co → Settings → Access Tokens (write) | private model repo; some bases are gated |
| GPU rental account | vast.ai **or** runpod.io, add ~$10 | training only; an hour of 4090 is ~$0.40–0.70 |

**The short way:** one command does everything in this section and writes the person's own
command sheet (`~/ipersona-data/out/<person>/TRAIN-<ID>.md`) with the right base, counts, names
and cost:

```bash
python3 train/queue_persona.py --person Asha
```

(`--all` queues everyone with ≥ 1,000 windows; `--base gemma-4-12b` overrides `stats.md`;
`--force` re-plants the canaries after new exports.) The long way, step by step:

Plant the canaries first (on the Mac — 2 seconds):

```bash
cd ~/ai-sand/ipersona
```
```bash
python3 train/canaries.py --train ~/ipersona-data/out/nuwan/dataset/train.jsonl --output ~/ipersona-data/out/nuwan/dataset/train.canary.jsonl --record ~/ipersona-data/out/nuwan/canaries.json
```

Then the dry run (checks the data, prints the plan, downloads nothing):

```bash
python3 train/unsloth_qlora.py --train ~/ipersona-data/out/nuwan/dataset/train.canary.jsonl --val ~/ipersona-data/out/nuwan/dataset/val.jsonl --outdir ~/ipersona-data/out/nuwan/train-plan --base dolphin-llama3.1-8b --dry-run
```

If it prints `PROBLEMS`, fix them (they point at the data) before renting anything.

## 1. Rent the GPU (Vast.ai)

1. vast.ai → **Templates** → search **Unsloth** → select it (PyTorch + Unsloth preinstalled).
2. Filters: GPU **RTX 4090** (or 3090), **≥ 50 GB disk**, *verified* hosts only, sort by price.
   Pick one around $0.30–0.60/h with good reliability. (16 GB cards work with `--batch 1`.)
3. **Rent** → wait for *Running* → click the **SSH** button and copy the command
   (`ssh -p PORT root@HOST`). Add your SSH key under *Account → SSH keys* if asked.

RunPod works the same way (*Pods → Deploy → Unsloth template*); training is fine there.

## 2. Put the data and the scripts on the box

From the Mac (SSH is encrypted; nothing else is needed):

```bash
scp -P PORT -r ~/ai-sand/ipersona/train ~/ipersona-data/out/nuwan/dataset root@HOST:/workspace/
```

Then connect:

```bash
ssh -p PORT root@HOST
```

## 3. Train (on the box)

```bash
export HF_TOKEN=hf_xxx
```
```bash
cd /workspace && python3 train/unsloth_qlora.py --train dataset/train.canary.jsonl --val dataset/val.jsonl --outdir /workspace/out --base dolphin-llama3.1-8b --profile first
```

It prints the plan, downloads the base (~5 GB for 8B, ~16 GB for 12B), trains, saves a checkpoint
every 200 steps to `/workspace/out/checkpoints`, and ends with `Adapter saved to /workspace/out/adapter`.
If the connection drops, reconnect and add `--resume`.

What to watch: `loss` should fall from ~2–3 to ~1–1.5 and `eval_loss` should keep falling.
If `eval_loss` goes *up* while `loss` keeps falling, the model is memorising — stop and use
`--profile second` next time with fewer epochs, or more data.

## 4. Merge, upload, (GGUF)

```bash
export HF_REPO=yourname/ipersona-nuwan
```
```bash
python3 train/merge_export.py --adapter /workspace/out/adapter --outdir /workspace/out --val dataset/val.jsonl
```

This writes `/workspace/out/merged` (fp16, ~16 GB for 8B) and pushes it to a **private** HF repo —
the serving host (prompt 04) loads it from there. Add `--gguf` with `LLAMA_CPP=/path/to/llama.cpp`
(build it first: `git clone https://github.com/ggml-org/llama.cpp && cd llama.cpp && cmake -B build && cmake --build build -j`)
to also get `ipersona-Q4_K_M.gguf` (~4.9 GB).

## 5. Look at it, then download, then **destroy the instance**

```bash
python3 train/smoke_chat.py --local /workspace/out/merged --subject "Nuwan" --correspondent "Fathima" --style-card dataset/style_card.txt
```

Ten fixed prompts, ten replies. If the voice is wrong, it is cheaper to fix the data than the model.

Download what you want to keep (adapter is small; merged is big and already on HF):

```bash
scp -P PORT -r root@HOST:/workspace/out/adapter root@HOST:/workspace/out/train_log.json root@HOST:/workspace/out/run_config.json ~/ipersona-data/out/nuwan/
```

Then vast.ai → **Instances → Destroy**. A forgotten instance bills until you do.

## Time and cost (8B base, 2k context, one epoch)

| Windows | Steps (batch 16) | 4090 | 3090 | Kaggle T4 ×2 |
|---|---|---|---|---|
| 3,000 (smoke) | ~190 | ~5 min, $0.05 | ~9 min | ~30 min, $0 |
| 20,000 | ~1,250 | ~35 min, $0.30 | ~60 min | ~4 h |
| 50,000 | ~3,100 | ~85 min, $0.70 | ~2.5 h | ~10 h (near the 12 h cap — use `--limit`) |

Add 10–15 min for downloading the base and ~10 min for the merge. A 12B base is ~1.7× slower
and needs a 24 GB card. Rough figures; the dry run prints the estimate for your data.

## Second subject

Same commands with the other person's folder and `--outdir /workspace/out-<name>`; the bot
switches adapters/models with `/persona`.

## Pitfalls (each cost somebody a run)

- **Wrong template family** → the model never stops or answers as the user. The script asserts
  the response marker is present in the rendered text; if it fails, the base's template entry in
  `train/config.py` is wrong. Look at `out/rendered_example.txt`.
- **Gemma base checkpoints have no chat template**: the script applies Unsloth's named one
  (`gemma-4`: `<|turn>user` … `<turn|>` — Gemma 4 changed the tokens, Gemma 3's
  `<start_of_turn>` is wrong for it). Pass `--template-file chat_template.jinja` copied from the
  matching `-it` repo to use Google's exact template instead. Gemma 3/4 are multimodal classes:
  the loader uses `FastModel` with the vision layers frozen (untested here — first Gemma run
  may need a fix).
- **Llama *base* (not Instruct) checkpoints** emit `reserved_special_token_17` instead of EOS →
  infinite replies (unsloth #2160). Use an instruct/SFT checkpoint (Dolphin is one).
- **Qwen3**: the `qwen3-instruct` template is used on purpose so `<think>` tags are not trained in.
- **Merging into a 4-bit base** adds noise. `merge_export.py` loads the base in fp16 — needs ~20 GB
  of RAM/VRAM for 8B; do it on the GPU box, not on Kaggle.
- **Canary file vs plain file**: train on one or the other, never both.
- **`eval_loss` rising** = memorising. Fewer epochs, lower r, or more data.
- **Low disk** → the merge fails at 90 %. Rent ≥ 50 GB.
