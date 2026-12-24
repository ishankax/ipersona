#!/usr/bin/env python3
"""Merge the LoRA adapter into the base (fp16), push to a private HF repo, make a Q4_K_M GGUF.

    export HF_TOKEN=...  HF_REPO=yourname/ipersona-nuwan   # private repo, created if missing
    python3 train/merge_export.py --adapter /workspace/out/nuwan/adapter \
        --outdir /workspace/out/nuwan --val /workspace/data/val.jsonl --gguf

Steps (each can be skipped with a flag):
  1. merge   — load the base in fp16 (NOT 4-bit: merging into a 4-bit base adds noise),
               merge the adapter, save ``<outdir>/merged`` with the tokenizer and chat template.
  2. push    — upload ``merged`` to ``HF_REPO`` as a *private* repo (the serving host loads it).
  3. gguf    — ``convert_hf_to_gguf.py`` → f16 GGUF, ``llama-imatrix`` on text from val.jsonl,
               ``llama-quantize`` Q4_K_M with the imatrix, then a template check with
               ``llama-cli --jinja``. Needs ``LLAMA_CPP`` = path to a built llama.cpp checkout.

``--dry-run`` prints every command without running anything (works on the Mac).
"""
from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402
import data    # noqa: E402


def read_adapter_base(adapter_dir: str) -> Optional[str]:
    """The base repo the adapter was trained on, from adapter_config.json."""
    p = os.path.join(adapter_dir, "adapter_config.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f).get("base_model_name_or_path")


def gguf_commands(llama_cpp: str, merged: str, outdir: str, name: str,
                  imatrix_text: Optional[str]) -> List[List[str]]:
    """The llama.cpp commands, in order."""
    f16 = os.path.join(outdir, "{}-f16.gguf".format(name))
    q4 = os.path.join(outdir, "{}-Q4_K_M.gguf".format(name))
    imatrix = os.path.join(outdir, "{}.imatrix".format(name))
    cmds: List[List[str]] = [
        [sys.executable, os.path.join(llama_cpp, "convert_hf_to_gguf.py"), merged,
         "--outfile", f16, "--outtype", "f16"],
    ]
    quant = [os.path.join(llama_cpp, "build", "bin", "llama-quantize")]
    if imatrix_text:
        cmds.append([os.path.join(llama_cpp, "build", "bin", "llama-imatrix"), "-m", f16,
                     "-f", imatrix_text, "-o", imatrix, "--chunks", "64"])
        quant += ["--imatrix", imatrix]
    cmds.append(quant + [f16, q4, "Q4_K_M"])
    cmds.append([os.path.join(llama_cpp, "build", "bin", "llama-cli"), "-m", q4, "--jinja",
                 "-p", "ayubowan, mokada karanne?", "-n", "40", "--temp", "0.9", "-no-cnv"])
    return cmds


def run(cmd: List[str], dry: bool) -> None:
    print("$ " + " ".join(shlex.quote(c) for c in cmd))
    if not dry:
        subprocess.run(cmd, check=True)


def model_class(repo_or_path: str, token: Optional[str] = None):
    """AutoModelForCausalLM, or the image-text class for multimodal checkpoints (Gemma 3/4)."""
    from transformers import AutoConfig, AutoModelForCausalLM
    try:
        archs = getattr(AutoConfig.from_pretrained(repo_or_path, token=token), "architectures", None) or []
    except Exception:          # offline / odd config: fall back to the text class
        archs = []
    if any("ConditionalGeneration" in a for a in archs):
        try:
            from transformers import AutoModelForImageTextToText
            return AutoModelForImageTextToText
        except ImportError:
            pass
    return AutoModelForCausalLM


def merge(adapter: str, base_repo: str, merged_dir: str, template_file: Optional[str]) -> None:
    import torch
    from peft import PeftModel
    from transformers import AutoTokenizer

    token = os.environ.get("HF_TOKEN")
    loader = model_class(base_repo, token)
    print("Loading base {} in fp16 with {} …".format(base_repo, loader.__name__))
    model = loader.from_pretrained(base_repo, torch_dtype=torch.float16, device_map="auto", token=token)
    tokenizer = AutoTokenizer.from_pretrained(adapter)   # the trained tokenizer carries the template
    if template_file:
        with open(template_file, encoding="utf-8") as f:
            tokenizer.chat_template = f.read()
    model = PeftModel.from_pretrained(model, adapter)
    model = model.merge_and_unload()
    os.makedirs(merged_dir, exist_ok=True)
    model.save_pretrained(merged_dir, safe_serialization=True, max_shard_size="4GB")
    tokenizer.save_pretrained(merged_dir)
    if tokenizer.chat_template:
        with open(os.path.join(merged_dir, "chat_template.jinja"), "w", encoding="utf-8") as f:
            f.write(tokenizer.chat_template)
    print("Merged model saved to {}".format(merged_dir))


def push(merged_dir: str, repo: str) -> None:
    from huggingface_hub import HfApi
    api = HfApi(token=os.environ.get("HF_TOKEN"))
    api.create_repo(repo, private=True, exist_ok=True)
    api.upload_folder(folder_path=merged_dir, repo_id=repo, commit_message="ipersona merged model")
    print("Pushed to https://huggingface.co/{} (private)".format(repo))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--adapter", required=True, help="<outdir>/adapter from unsloth_qlora.py")
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--base", default=None, help="base repo; default: read from the adapter")
    ap.add_argument("--name", default="ipersona", help="file name stem for the GGUFs")
    ap.add_argument("--val", default=None, help="val.jsonl → imatrix text")
    ap.add_argument("--template-file", default=None)
    ap.add_argument("--skip-merge", action="store_true")
    ap.add_argument("--skip-push", action="store_true", help="also skipped when HF_REPO is unset")
    ap.add_argument("--gguf", action="store_true", help="also build the Q4_K_M GGUF (needs LLAMA_CPP)")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    base_repo = args.base or read_adapter_base(args.adapter)
    if not base_repo:
        print("ERROR: cannot tell the base model; pass --base", file=sys.stderr)
        return 2
    merged = os.path.join(args.outdir, "merged")
    plan: Dict[str, Any] = {"adapter": args.adapter, "base": base_repo, "merged": merged,
                            "push_to": os.environ.get("HF_REPO") if not args.skip_push else None,
                            "gguf": args.gguf}
    print(json.dumps(plan, indent=2))

    if not args.skip_merge:
        if args.dry_run:
            print("[dry-run] merge {} + {} -> {}".format(base_repo, args.adapter, merged))
        else:
            merge(args.adapter, base_repo, merged, args.template_file)

    if plan["push_to"]:
        if args.dry_run:
            print("[dry-run] push {} -> {} (private)".format(merged, plan["push_to"]))
        else:
            push(merged, plan["push_to"])
    elif not args.skip_push:
        print("HF_REPO not set: not pushing. Set it to e.g. yourname/ipersona-nuwan and re-run with --skip-merge.")

    if args.gguf:
        llama_cpp = os.environ.get("LLAMA_CPP", "")
        if not llama_cpp and not args.dry_run:
            print("ERROR: set LLAMA_CPP to a built llama.cpp checkout", file=sys.stderr)
            return 2
        imatrix_text = None
        if args.val and os.path.exists(args.val):
            imatrix_text = os.path.join(args.outdir, "imatrix_text.txt")
            os.makedirs(args.outdir, exist_ok=True)
            with open(imatrix_text, "w", encoding="utf-8") as f:
                f.write(data.plain_text(data.read_windows(args.val)))
        for cmd in gguf_commands(llama_cpp or "<LLAMA_CPP>", merged, args.outdir, args.name, imatrix_text):
            run(cmd, args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
