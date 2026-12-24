#!/usr/bin/env python3
"""QLoRA fine-tune of the persona with Unsloth, resume-safe, loss on the subject's turns only.

On the rented GPU (Unsloth template image):

    python3 train/unsloth_qlora.py --train /workspace/data/train.jsonl \
        --val /workspace/data/val.jsonl --outdir /workspace/out/nuwan \
        --base dolphin-llama3.1-8b --profile first

Everything that does not need a GPU (reading and checking the data, choosing
the base and the profile, estimating steps, writing ``run_config.json``) runs
on the Mac with ``--dry-run``; Unsloth, torch and TRL are imported only when
training really starts, so the tests run without them.

Checkpoints every ``--save-steps`` go to ``<outdir>/checkpoints`` (put the
outdir on the mounted volume). ``--resume`` continues from the last one. The
adapter is saved to ``<outdir>/adapter``; ``merge_export.py`` takes it from there.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import config   # noqa: E402
import data     # noqa: E402


def plan(args) -> Dict[str, Any]:
    """Everything decided before a GPU is touched."""
    base = config.resolve_base(args.base)
    template = config.TEMPLATES[base["template"]]
    profile = dict(config.PROFILES[args.profile])
    if args.epochs is not None:
        profile["epochs"] = args.epochs
    if args.lr is not None:
        profile["lr"] = args.lr
    if args.r is not None:
        profile["r"] = args.r
    if args.alpha is not None:
        profile["alpha"] = args.alpha

    train = data.read_windows(args.train, args.limit)
    problems = data.validate(train)
    val = data.read_windows(args.val, args.limit) if args.val and os.path.exists(args.val) else []
    train_st = data.stats(train)
    steps = data.estimate_steps(len(train), profile["epochs"], args.batch, args.grad_accum)
    return {
        "base": base, "template": base["template"], "template_markers": template,
        "profile_name": args.profile, "profile": profile,
        "target_modules": config.TARGET_MODULES,
        "max_seq": args.max_seq, "batch": args.batch, "grad_accum": args.grad_accum,
        "effective_batch": args.batch * args.grad_accum, "save_steps": args.save_steps,
        "seed": args.seed, "train_path": args.train, "val_path": args.val,
        "train_stats": train_st, "val_windows": len(val), "problems": problems,
        "trailing_other_turns_trimmed": data.trailing_other_turns(train),
        "estimated_steps": steps,
        "estimated_minutes_4090": round(steps * args.effective_step_seconds / 60, 1),
        "outdir": args.outdir, "resume": args.resume,
    }


def print_plan(p: Dict[str, Any]) -> None:
    b = p["base"]
    print("Base model     : {} ({}) rev {} — {}".format(b["key"], b["repo"], b["rev"], b["status"]))
    print("Template       : {}  (loss only after {!r})".format(p["template"], p["template_markers"]["response_part"]))
    pr = p["profile"]
    print("Profile        : {}  r={} alpha={} dropout={} lr={} epochs={}".format(
        p["profile_name"], pr["r"], pr["alpha"], pr["dropout"], pr["lr"], pr["epochs"]))
    st = p["train_stats"]
    print("Train windows  : {}  ({} subject turns, ~{} tokens/window, {} correspondents)".format(
        st["windows"], st["subject_turns"], st["est_tokens_per_window"], len(st["correspondents"])))
    print("Val windows    : {}".format(p["val_windows"]))
    print("Steps          : ~{} at effective batch {} → ~{} min on a 4090 (rough)".format(
        p["estimated_steps"], p["effective_batch"], p["estimated_minutes_4090"]))
    print("Checkpoints    : every {} steps → {}/checkpoints".format(p["save_steps"], p["outdir"]))
    if p["trailing_other_turns_trimmed"]:
        print("Note           : {} windows end with the other person's turn; those trailing turns "
              "are trimmed (no loss on them anyway)".format(p["trailing_other_turns_trimmed"]))
    if p["problems"]:
        print("PROBLEMS ({}):".format(len(p["problems"])))
        for x in p["problems"][:20]:
            print("  - " + x)
    if b["notes"]:
        print("Note           : " + b["notes"])


def train(p: Dict[str, Any], args) -> None:
    """The GPU part. Imports are inside so the rest of the file works without them."""
    import torch                                                  # noqa: F401
    from unsloth import FastLanguageModel, is_bfloat16_supported
    from unsloth.chat_templates import get_chat_template, train_on_responses_only
    from datasets import Dataset
    from trl import SFTConfig, SFTTrainer

    base = p["base"]
    markers = p["template_markers"]
    pr = p["profile"]
    os.makedirs(p["outdir"], exist_ok=True)

    # Gemma 3/4 checkpoints are multimodal classes (…ForConditionalGeneration): Unsloth loads
    # those with FastModel and the LoRA goes on the language layers only.
    loader = FastLanguageModel
    peft_kw: Dict[str, Any] = {"target_modules": config.TARGET_MODULES}
    if base.get("multimodal"):
        try:
            from unsloth import FastModel as loader   # type: ignore[no-redef]
            peft_kw = {"finetune_vision_layers": False, "finetune_language_layers": True,
                       "finetune_attention_modules": True, "finetune_mlp_modules": True}
            print("Multimodal base: FastModel, vision layers frozen, LoRA on language attention + MLP")
        except ImportError:
            print("WARNING: this Unsloth has no FastModel; trying FastLanguageModel on a multimodal base")
    model, tokenizer = loader.from_pretrained(
        model_name=base["repo"], revision=base["rev"], max_seq_length=p["max_seq"],
        load_in_4bit=True, dtype=None, token=os.environ.get("HF_TOKEN"))
    model = loader.get_peft_model(
        model, r=pr["r"], lora_alpha=pr["alpha"], lora_dropout=pr["dropout"], bias="none",
        use_gradient_checkpointing="unsloth", random_state=p["seed"], **peft_kw)

    # The template: from the repo's chat_template.jinja when present, otherwise Unsloth's
    # named template (Gemma base checkpoints ship without one — "gemma-4" is applied; pass
    # --template-file to use Google's exact chat_template.jinja from the -it repo instead).
    if args.template_file:
        with open(args.template_file, encoding="utf-8") as f:
            tokenizer.chat_template = f.read()
    elif getattr(tokenizer, "chat_template", None) and not args.force_template:
        print("Using the tokenizer's own chat template (pass --force-template to override with Unsloth's {!r})".format(markers["unsloth_name"]))
    else:
        tokenizer = get_chat_template(tokenizer, chat_template=markers["unsloth_name"])

    supports_system = markers["supports_system"]
    user_first = bool(markers.get("user_first", False))
    train_rows = data.prepare(data.shuffle(data.read_windows(args.train, args.limit), p["seed"]), supports_system, user_first)
    val_rows = data.prepare(data.read_windows(args.val, args.limit), supports_system, user_first) \
        if args.val and os.path.exists(args.val) else []

    def render(batch):
        return {"text": [tokenizer.apply_chat_template(m, tokenize=False, add_generation_prompt=False)
                         for m in batch["messages"]]}

    train_ds = Dataset.from_list(train_rows).map(render, batched=True, remove_columns=["messages"])
    val_ds = Dataset.from_list(val_rows).map(render, batched=True, remove_columns=["messages"]) if val_rows else None

    sample = train_ds[0]["text"]
    with open(os.path.join(p["outdir"], "rendered_example.txt"), "w", encoding="utf-8") as f:
        f.write(sample)
    assert markers["response_part"] in sample, (
        "the rendered text does not contain the response marker {!r}; the template family "
        "for this base is wrong (see train/config.py)".format(markers["response_part"]))

    import inspect
    cfg_kwargs = dict(
        output_dir=os.path.join(p["outdir"], "checkpoints"),
        per_device_train_batch_size=p["batch"], gradient_accumulation_steps=p["grad_accum"],
        num_train_epochs=pr["epochs"], learning_rate=pr["lr"], lr_scheduler_type="cosine",
        warmup_ratio=0.03, weight_decay=0.01,
        logging_steps=10, save_steps=p["save_steps"], save_total_limit=3,
        eval_strategy="steps" if val_ds is not None else "no",
        eval_steps=p["save_steps"] if val_ds is not None else None,
        per_device_eval_batch_size=p["batch"],
        fp16=not is_bfloat16_supported(), bf16=is_bfloat16_supported(),
        optim="adamw_8bit", seed=p["seed"], report_to="none", dataset_text_field="text",
        packing=False, dataset_num_proc=2,
    )
    # TRL renamed max_seq_length -> max_length (and SFTTrainer's tokenizer= -> processing_class=);
    # pick whichever this installed version accepts.
    cfg_params = set(inspect.signature(SFTConfig.__init__).parameters)
    cfg_kwargs["max_length" if "max_length" in cfg_params else "max_seq_length"] = p["max_seq"]
    # Gemma 4 on a 4090 (xformers attention): "attn_bias is not correctly aligned (strideH) …
    # should be a multiple of 4" when the padded length is odd (2026-11-17). Padding every batch
    # to a multiple of 8 keeps the bias strides aligned; harmless for other bases.
    if "pad_to_multiple_of" in cfg_params:
        cfg_kwargs["pad_to_multiple_of"] = 8
    if "warmup_ratio" not in cfg_params:                      # very new TRL: warmup_steps as a fraction
        cfg_kwargs.pop("warmup_ratio")
        cfg_kwargs["warmup_steps"] = 0.03
    cfg = SFTConfig(**{k: v for k, v in cfg_kwargs.items() if k in cfg_params or k == "max_seq_length"})
    tr_params = set(inspect.signature(SFTTrainer.__init__).parameters)
    tok_kw = {"processing_class": tokenizer} if "processing_class" in tr_params else {"tokenizer": tokenizer}
    trainer = SFTTrainer(model=model, train_dataset=train_ds, eval_dataset=val_ds, args=cfg, **tok_kw)
    trainer = train_on_responses_only(trainer, instruction_part=markers["instruction_part"],
                                      response_part=markers["response_part"])

    resume = None
    if p["resume"]:
        ck = os.path.join(p["outdir"], "checkpoints")
        cks = sorted((d for d in os.listdir(ck) if d.startswith("checkpoint-")),
                     key=lambda d: int(d.split("-")[1])) if os.path.isdir(ck) else []
        resume = os.path.join(ck, cks[-1]) if cks else None
        print("Resuming from {}".format(resume or "nothing (no checkpoint found)"))

    t0 = time.time()
    result = trainer.train(resume_from_checkpoint=resume)
    minutes = (time.time() - t0) / 60

    adapter_dir = os.path.join(p["outdir"], "adapter")
    model.save_pretrained(adapter_dir)
    tokenizer.save_pretrained(adapter_dir)
    log = {"train_result": {k: v for k, v in result.metrics.items()},
           "history": trainer.state.log_history, "minutes": round(minutes, 1)}
    with open(os.path.join(p["outdir"], "train_log.json"), "w", encoding="utf-8") as f:
        json.dump(log, f, indent=2)
    print("Adapter saved to {} ({:.1f} min). Next: python3 train/merge_export.py --adapter {}".format(
        adapter_dir, minutes, adapter_dir))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--train", required=True, help="dataset/train.jsonl from build_windows.py")
    ap.add_argument("--val", default=None, help="dataset/val.jsonl (optional)")
    ap.add_argument("--outdir", required=True, help="where checkpoints, adapter and logs go (mounted volume)")
    ap.add_argument("--base", default=config.DEFAULT_BASE,
                    help="key from train/config.py ({}) or a Hugging Face repo id".format(", ".join(config.BASES)))
    ap.add_argument("--profile", default="first", choices=sorted(config.PROFILES))
    ap.add_argument("--template-file", default=None, help="chat_template.jinja to force (Gemma base checkpoints)")
    ap.add_argument("--force-template", action="store_true", help="use Unsloth's named template even if the tokenizer has one")
    ap.add_argument("--max-seq", type=int, default=2048)
    ap.add_argument("--batch", type=int, default=2, help="per-device batch size (2 on 24 GB, 1 on 16 GB/T4)")
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--save-steps", type=int, default=200)
    ap.add_argument("--epochs", type=float, default=None, help="override the profile")
    ap.add_argument("--lr", type=float, default=None, help="override the profile")
    ap.add_argument("--r", type=int, default=None, help="override the profile")
    ap.add_argument("--alpha", type=int, default=None, help="override the profile")
    ap.add_argument("--seed", type=int, default=3407)
    ap.add_argument("--limit", type=int, default=None, help="use only the first N windows (smoke run)")
    ap.add_argument("--resume", action="store_true", help="continue from the last checkpoint in outdir")
    ap.add_argument("--dry-run", action="store_true", help="check data and print the plan; no GPU, no downloads")
    ap.add_argument("--effective-step-seconds", type=float, default=1.6,
                    help="seconds per optimizer step used for the time estimate (4090, 8B, 2k ctx)")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    if not os.path.isfile(args.train):
        print("ERROR: train file not found: {}".format(args.train), file=sys.stderr)
        return 2
    p = plan(args)
    print_plan(p)
    os.makedirs(args.outdir, exist_ok=True)
    with open(os.path.join(args.outdir, "run_config.json"), "w", encoding="utf-8") as f:
        json.dump(p, f, indent=2, ensure_ascii=False, default=str)
    if p["problems"] and not args.dry_run:
        print("ERROR: fix the data problems above (or pass --dry-run to only inspect).", file=sys.stderr)
        return 2
    if args.dry_run:
        print("Dry run: plan written to {}/run_config.json".format(args.outdir))
        return 0
    train(p, args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
