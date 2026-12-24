#!/usr/bin/env python3
"""Generate train/kaggle_notebook.ipynb (kept as a script so the notebook JSON is always valid).

    python3 train/make_kaggle_notebook.py
"""
from __future__ import annotations

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

CELLS = [
    ("markdown", """# iPersona — QLoRA on Kaggle (free T4 ×2, slower than a rented 4090)

1. Kaggle → *Settings → Accelerator → GPU T4 x2*, Internet **on**.
2. *Add Data* → upload a private dataset containing `train.jsonl`, `val.jsonl` (and `train/` from the repo, or let the cell below clone it).
3. Add Secrets: `HF_TOKEN` (needed for gated bases), optionally `HF_REPO`.
4. Run all cells. Checkpoints go to `/kaggle/working/out` — download the `adapter/` folder when done (Kaggle sessions are capped at 12 h; `--resume` continues from the last checkpoint if you re-run).

T4 = 16 GB and no bfloat16: batch 1, grad-accum 16, max-seq 1536. An 8B model at ~50k windows takes several hours; use `--limit 3000` for a first smoke run."""),
    ("code", """%pip install -q unsloth
%pip install -q --no-deps trl peft accelerate bitsandbytes"""),
    ("code", """import os, subprocess
if not os.path.isdir("/kaggle/working/ai-sand"):
    subprocess.run(["git", "clone", "--depth", "1", "https://github.com/nuwanx/ai-sand.git", "/kaggle/working/ai-sand"], check=True)
os.chdir("/kaggle/working/ai-sand/ipersona")
from kaggle_secrets import UserSecretsClient
try:
    os.environ["HF_TOKEN"] = UserSecretsClient().get_secret("HF_TOKEN")
except Exception as e:
    print("no HF_TOKEN secret:", e)
DATA = "/kaggle/input"   # find the uploaded dataset folder
for root, dirs, files in os.walk("/kaggle/input"):
    if "train.jsonl" in files:
        DATA = root; break
print("data folder:", DATA)"""),
    ("code", """!python3 train/unsloth_qlora.py --train "$DATA/train.jsonl" --val "$DATA/val.jsonl" \\
    --outdir /kaggle/working/out --base dolphin-llama3.1-8b --profile first \\
    --batch 1 --grad-accum 16 --max-seq 1536 --save-steps 100 --dry-run"""),
    ("markdown", """If the dry run shows no PROBLEMS, train (remove `--dry-run`; add `--resume` on a re-run, `--limit 3000` for a smoke test):"""),
    ("code", """!python3 train/unsloth_qlora.py --train "$DATA/train.jsonl" --val "$DATA/val.jsonl" \\
    --outdir /kaggle/working/out --base dolphin-llama3.1-8b --profile first \\
    --batch 1 --grad-accum 16 --max-seq 1536 --save-steps 100"""),
    ("code", """# zip the adapter for download (Output tab → out-adapter.zip)
!cd /kaggle/working && zip -qr out-adapter.zip out/adapter out/run_config.json out/train_log.json && ls -la out-adapter.zip"""),
    ("markdown", """Merging to fp16 needs more than 16 GB of RAM for an 8B model: do `train/merge_export.py` on the rented GPU box or a Colab/Kaggle CPU session with high RAM, not here."""),
]


def main() -> int:
    cells = []
    for kind, src in CELLS:
        cell = {"cell_type": kind, "metadata": {}, "source": src.splitlines(keepends=True)}
        if kind == "code":
            cell["execution_count"] = None
            cell["outputs"] = []
        cells.append(cell)
    nb = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python",
                                                     "name": "python3"},
                                      "language_info": {"name": "python"}},
          "nbformat": 4, "nbformat_minor": 5}
    out = os.path.join(HERE, "kaggle_notebook.ipynb")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(nb, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print("wrote", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
