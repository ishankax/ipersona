"""Queue a person for a GPU run: canaries → upload bundle → dry-run plan → TRAIN-<NAME>.md.

Everything that happens on the Mac before renting a GPU, in one command:

    python3 train/queue_persona.py --person Bimali
    python3 train/queue_persona.py --person "Chathu Dilki" --person Gihani
    python3 train/queue_persona.py --all                # every person with ≥ --min-windows

For each person it reads ``out/<person>/dataset/`` (from ``ingest/run.py --consent-confirmed``),
takes the base-model decision from ``stats.md`` (``--base`` overrides), plants the canaries,
copies the files the GPU box needs into ``out/<person>/upload/``, runs the trainer's dry run
(no downloads) and writes ``out/<person>/TRAIN-<NAME>.md`` with the exact commands — the
same sheet that was written by hand for the first person.
"""
from __future__ import annotations

import argparse
import glob
import io
import json
import os
import re
import shutil
import sys
import unicodedata
from contextlib import redirect_stdout
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import canaries        # noqa: E402
import config          # noqa: E402
import unsloth_qlora   # noqa: E402

DEFAULT_ROOT = os.path.expanduser("~/ipersona-data")
STATS_BASES = {"dolphin3.0-llama3.1-8b": "dolphin-llama3.1-8b", "dolphin-llama3.1-8b": "dolphin-llama3.1-8b",
               "gemma-4": "gemma-4-e4b", "gemma-4-e4b": "gemma-4-e4b", "gemma-4-12b": "gemma-4-12b"}


def slug(name: str) -> str:
    """Persona id for the bot and file names: lowercase ASCII, '_' for spaces."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").lower()
    return s or "persona"


def base_from_stats(stats_path: str) -> Optional[str]:
    if not os.path.exists(stats_path):
        return None
    with open(stats_path, encoding="utf-8") as f:
        m = re.search(r"Base model: `([^`]+)`", f.read())
    return STATS_BASES.get(m.group(1).strip().lower()) if m else None


def identity(out_dir: str, person: str) -> Dict[str, str]:
    """Subject display name, the owner's first name and the relation, from subjects.json."""
    info = {"subject": person, "correspondent": "the owner", "relation": "close friend"}
    path = os.path.join(out_dir, "subjects.json")
    if not os.path.exists(path):
        return info
    with open(path, encoding="utf-8") as f:
        sj = json.load(f)
    owner = (sj.get("owner_name") or "").strip()
    if owner:
        info["correspondent"] = owner          # exactly as the training cards name the owner
    subj = (sj.get("subjects") or {}).get(person) or next(iter((sj.get("subjects") or {}).values()), {})
    info["subject"] = subj.get("display_name") or person
    rel = subj.get("relations") or {}
    if isinstance(rel, dict) and rel:
        info["relation"] = next(iter(rel.values()))
    elif isinstance(rel, str) and rel:
        info["relation"] = rel
    return info


def count_lines(path: str) -> int:
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


SHEET = """# Train {subject} — the exact commands

Data is ready in `{upload}/` ({mb} MB: {n_train:,} training windows with canaries,
{n_val} validation windows, the holdout, the style card). Base model: `{repo}` ({template}
template). Expected: ~{steps} steps, ~{minutes} minutes on an RTX 4090 plus ~10 minutes of
downloads, about **${cost}** in total.{warn}

## A. Once, on the Mac (accounts)

1. huggingface.co → sign up → Settings → **Access Tokens** → *New token* → type **Write** → copy it
   (it starts with `hf_`). Keep it in a note; you will paste it on the GPU box.
2. vast.ai → sign up → **Billing** → add $10 → **Account → SSH keys** → paste the contents of
   `~/.ssh/id_ed25519.pub` (`cat ~/.ssh/id_ed25519.pub` in Terminal prints it).

## B. Rent the GPU (vast.ai, in the browser)

1. **Templates** → search `unsloth` → pick the Unsloth template (PyTorch + Unsloth preinstalled).
2. Filters: GPU **{gpu}**, disk **≥ 50 GB**, *verified* on, sort by price. Choose one at
   ~$0.30–0.60/h with reliability ≥ 99 %.
3. **Rent** → wait until *Running* → click the **SSH** button → copy the line that looks like
   `ssh -p 12345 root@ssh5.vast.ai`. Note the PORT and HOST.

## C. Upload (Mac Terminal — replace PORT and HOST)

```bash
scp -P PORT -r ~/ai-sand/ipersona/train "{upload}" root@HOST:/workspace/
```

## D. Train (on the box — connect, then paste)

```bash
ssh -p PORT root@HOST
```
```bash
export HF_TOKEN=hf_PASTE_YOUR_TOKEN_HERE
```
Smoke run first (1,000 windows, ~3 minutes) — proves the libraries work:
```bash
cd /workspace && python3 train/unsloth_qlora.py --train upload/train.canary.jsonl --val upload/val.jsonl --outdir /workspace/out-smoke --base {base} --profile first --limit 1000
```
If it ends with `Adapter saved to /workspace/out-smoke/adapter`, run the real one:
```bash
python3 train/unsloth_qlora.py --train upload/train.canary.jsonl --val upload/val.jsonl --outdir /workspace/out --base {base} --profile first
```
Watch `loss` fall from ~2–3 towards ~1.2–1.6 and `eval_loss` keep falling. Connection dropped?
Reconnect and add `--resume`.

If either command fails, copy the **last 30 lines** of the output and paste them to me.

## E. Merge and upload to your private Hugging Face repo (on the box)

```bash
export HF_REPO=YOUR_HF_USERNAME/ipersona-{id}
```
```bash
python3 train/merge_export.py --adapter /workspace/out/adapter --outdir /workspace/out --val upload/val.jsonl
```

## F. Look at it (on the box)

```bash
python3 train/smoke_chat.py --local /workspace/out/merged --subject "{subject}" --correspondent "{correspondent}" --relation "{relation}" --style-card upload/style_card.txt
```

Ten prompts, ten replies in {subject}'s voice. Paste them to me — that is the first real signal.

## G. Keep the small things, destroy the box (Mac Terminal)

```bash
scp -P PORT -r root@HOST:/workspace/out/adapter root@HOST:/workspace/out/train_log.json root@HOST:/workspace/out/run_config.json "{out_dir}/"
```

Then vast.ai → **Instances → Destroy**. The merged model lives in your HF repo; the adapter
is now on the Mac too. Bot: persona id `{id}`, `PERSONA_MODELS` entry `{id}=YOUR_HF_USERNAME/ipersona-{id}`.
"""


def queue(person: str, root: str, base_key: Optional[str], profile: str, force: bool) -> Dict[str, Any]:
    out_dir = os.path.join(root, "out", person)
    ds = os.path.join(out_dir, "dataset")
    train_path, val_path = os.path.join(ds, "train.jsonl"), os.path.join(ds, "val.jsonl")
    if not os.path.exists(train_path):
        raise SystemExit("{}: no dataset/train.jsonl — run `python3 ingest/run.py --person \"{}\" --consent-confirmed` first".format(person, person))

    base_key = base_key or base_from_stats(os.path.join(out_dir, "stats.md")) or config.DEFAULT_BASE
    base = config.resolve_base(base_key)
    upload = os.path.join(out_dir, "upload")
    if os.path.isdir(upload) and not force and os.path.exists(os.path.join(upload, "train.canary.jsonl")):
        print("{}: upload/ exists — re-using it (pass --force to rebuild the canaries)".format(person))
    else:
        os.makedirs(upload, exist_ok=True)
        with redirect_stdout(io.StringIO()):
            rc = canaries.main(["--train", train_path, "--output", os.path.join(upload, "train.canary.jsonl"),
                                "--record", os.path.join(out_dir, "canaries.json")])
        if rc != 0:
            raise SystemExit("{}: canaries failed".format(person))
        shutil.copy2(os.path.join(out_dir, "canaries.json"), upload)
    for name in ("val.jsonl", "holdout_latest_month.jsonl"):
        src = os.path.join(ds, name)
        if os.path.exists(src):
            shutil.copy2(src, upload)
    card = os.path.join(out_dir, "style_card.txt")
    if os.path.exists(card):
        shutil.copy2(card, upload)
    else:
        print("{}: no style_card.txt — run singlish/style_profile.py first (the sheet still works without it)".format(person))

    plan_dir = os.path.join(out_dir, "train-plan")
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = unsloth_qlora.main(["--train", os.path.join(upload, "train.canary.jsonl"),
                                 "--val", os.path.join(upload, "val.jsonl") if os.path.exists(os.path.join(upload, "val.jsonl")) else "",
                                 "--outdir", plan_dir, "--base", base_key, "--profile", profile, "--dry-run"])
    if rc != 0:
        raise SystemExit("{}: dry run failed:\n{}".format(person, buf.getvalue()))
    with open(os.path.join(plan_dir, "run_config.json"), encoding="utf-8") as f:
        plan = json.load(f)
    if plan.get("problems"):
        raise SystemExit("{}: the dry run found problems in the data:\n  {}".format(person, "\n  ".join(plan["problems"])))

    ident = identity(out_dir, person)
    pid = slug(person)
    minutes = float(plan.get("estimated_minutes_4090") or 0)
    if base.get("params_b", 0) >= 12:
        minutes *= 1.7
    mb = sum(os.path.getsize(os.path.join(upload, f)) for f in os.listdir(upload)) / 1e6
    n_train, n_val = plan["train_stats"]["windows"], plan.get("val_windows", 0)
    warn = ""
    if n_train < 1000:
        warn = ("\n\n**Small dataset ({:,} windows):** expect a thin voice. Train with `--profile second` "
                "(two epochs) and compare; more exports help more than any setting.".format(n_train))
    if base.get("multimodal"):
        warn += ("\n\n**First Gemma 4 run:** the loader path (FastModel, vision layers frozen) has not run on a "
                 "GPU yet. If the smoke run fails, paste the last 30 lines.")
    sheet = SHEET.format(
        subject=ident["subject"], correspondent=ident["correspondent"], relation=ident["relation"],
        upload=upload, out_dir=out_dir, mb=round(mb), n_train=n_train, n_val=n_val, repo=base["repo"],
        template=plan["template"], steps=plan.get("estimated_steps", "?"), minutes=round(minutes),
        cost="{:.2f}".format(max(0.2, (minutes + 20) / 60 * 0.5)), base=base_key, id=pid, warn=warn,
        gpu="RTX 4090 (24 GB)" if base.get("min_vram_gb", 16) >= 24 else "RTX 4090")
    sheet_path = os.path.join(out_dir, "TRAIN-{}.md".format(pid.upper()))
    with open(sheet_path, "w", encoding="utf-8") as f:
        f.write(sheet)
    return {"person": person, "id": pid, "base": base_key, "windows": n_train, "val": n_val,
            "steps": plan.get("estimated_steps"), "minutes": round(minutes), "mb": round(mb), "sheet": sheet_path}


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--person", action="append", default=[], help="folder name under out/ (repeatable)")
    ap.add_argument("--all", action="store_true", help="every person with a dataset")
    ap.add_argument("--min-windows", type=int, default=1000, help="with --all: skip smaller datasets")
    ap.add_argument("--root", default=DEFAULT_ROOT)
    ap.add_argument("--base", default=None, help="override the base from stats.md (a key in train/config.py)")
    ap.add_argument("--profile", default="first", choices=sorted(config.PROFILES))
    ap.add_argument("--force", action="store_true", help="re-plant canaries even if upload/ exists")
    args = ap.parse_args(argv)

    people = list(args.person)
    if args.all:
        for p in sorted(glob.glob(os.path.join(args.root, "out", "*", "dataset", "train.jsonl"))):
            name = os.path.basename(os.path.dirname(os.path.dirname(p)))
            if name in people:
                continue
            if count_lines(p) >= args.min_windows:
                people.append(name)
            else:
                print("skip {} (< {} windows)".format(name, args.min_windows))
    if not people:
        ap.error("give --person NAME (repeatable) or --all")

    rows = [queue(p, args.root, args.base, args.profile, args.force) for p in people]
    print("\n{:22s} {:10s} {:20s} {:>7s} {:>5s} {:>6s} {:>5s}".format("person", "id", "base", "windows", "val", "steps", "min"))
    for r in rows:
        print("{:22s} {:10s} {:20s} {:>7,} {:>5} {:>6} {:>5}".format(r["person"], r["id"], r["base"], r["windows"], r["val"], r["steps"], r["minutes"]))
    print("\nSheets:")
    for r in rows:
        print("  " + r["sheet"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
