#!/usr/bin/env python3
"""Ten fixed prompts through the trained model, for a quick eyeball of the voice.

Two backends:
    python3 train/smoke_chat.py --endpoint http://host:8000/v1 --model ipersona --style-card OUT/style_card.txt
    python3 train/smoke_chat.py --local /workspace/out/nuwan/merged --style-card OUT/style_card.txt

``--endpoint`` is any OpenAI-compatible server (vLLM, the hosting from prompt 04);
``--local`` loads the merged model with transformers on the GPU box. Sampling is
the production setting from the plan (temperature 0.9, min_p 0.05, repetition
penalty 1.05). ``--dry-run`` prints the request bodies only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from typing import Any, Dict, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import config  # noqa: E402

PROMPTS = [
    "ayubowan! mokada karanne?",
    "machan heta enawada?",
    "mata adha godak kammali 😩",
    "oya kohedha dan?",
    "api kandy yamu next week?",
    "hahaha ehema kiyanna epa",
    "dinner ekata mokada hadanne",
    "bus eka late. mama 8ta enne",
    "oyata mathakada api mulinma hamu una dawasa?",
    "good night ❤️",
]


def system_card(subject: str, correspondent: str, relation: str, channel: str,
                style_card: str) -> str:
    card = ("You are {s}, texting {c} ({r}) on {ch}.\n"
            "Reply the way {s} really texts: short, casual messages, Singlish and English mixed, "
            "emoji and typos kept as they are. Never mention that you are an AI or a model."
            ).format(s=subject, c=correspondent, r=relation, ch=channel)
    return card + ("\n" + style_card.strip() if style_card else "")


def build_request(model: str, system: str, user: str, history: List[Dict[str, str]]) -> Dict[str, Any]:
    s = config.SAMPLING
    return {
        "model": model,
        "messages": [{"role": "system", "content": system}] + history + [{"role": "user", "content": user}],
        "temperature": s["temperature"], "min_p": s["min_p"],
        "repetition_penalty": s["repetition_penalty"], "max_tokens": s["max_tokens"],
        "stop": ["<|eot_id|>", "<end_of_turn>", "<|im_end|>", "</s>"],
    }


def call_endpoint(url: str, body: Dict[str, Any], api_key: Optional[str]) -> str:
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions",
                                 data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": "Bearer " + api_key} if api_key else {})})
    with urllib.request.urlopen(req, timeout=300) as r:
        out = json.loads(r.read().decode("utf-8"))
    return out["choices"][0]["message"]["content"]


class Local:
    def __init__(self, path: str) -> None:
        import torch
        from transformers import AutoTokenizer
        from merge_export import model_class      # text class, or image-text for Gemma 3/4
        self.tok = AutoTokenizer.from_pretrained(path)
        self.model = model_class(path).from_pretrained(path, torch_dtype=torch.float16, device_map="auto")

    def __call__(self, body: Dict[str, Any]) -> str:
        import torch
        # transformers ≥ 5 returns a dict here by default; ask for it explicitly on every version
        enc = self.tok.apply_chat_template(body["messages"], add_generation_prompt=True,
                                           return_tensors="pt", return_dict=True)
        ids = enc["input_ids"].to(self.model.device)
        with torch.no_grad():
            out = self.model.generate(ids, max_new_tokens=body["max_tokens"], do_sample=True,
                                      temperature=body["temperature"], min_p=body["min_p"],
                                      repetition_penalty=body["repetition_penalty"])
        return self.tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True)


class AdapterLocal:
    """Base + LoRA adapter through Unsloth (4-bit). Works where merging does not (Gemma 4 on
    transformers 5 raised NotImplementedError while merging, 2026-11-18)."""
    def __init__(self, adapter_dir: str) -> None:
        import json as _json
        with open(os.path.join(adapter_dir, "adapter_config.json"), encoding="utf-8") as f:
            base = _json.load(f).get("base_model_name_or_path", "")
        try:
            from unsloth import FastModel as loader
        except ImportError:
            from unsloth import FastLanguageModel as loader
        if "gemma" not in base.lower():
            from unsloth import FastLanguageModel as loader      # text-only bases
        self.model, tok = loader.from_pretrained(model_name=adapter_dir, load_in_4bit=True, max_seq_length=4096)
        loader.for_inference(self.model)
        self.tok = getattr(tok, "tokenizer", tok)                 # a processor for multimodal bases

    def __call__(self, body: Dict[str, Any]) -> str:
        import torch
        enc = self.tok.apply_chat_template(body["messages"], add_generation_prompt=True,
                                           return_tensors="pt", return_dict=True)
        ids = enc["input_ids"].to(self.model.device)
        with torch.no_grad():
            out = self.model.generate(input_ids=ids, max_new_tokens=body["max_tokens"], do_sample=True,
                                      temperature=body["temperature"], min_p=body["min_p"],
                                      repetition_penalty=body["repetition_penalty"])
        return self.tok.decode(out[0][ids.shape[1]:], skip_special_tokens=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--endpoint", help="OpenAI-compatible base URL, e.g. http://host:8000/v1")
    ap.add_argument("--local", help="path to the merged model (GPU box)")
    ap.add_argument("--adapter", help="path to a LoRA adapter folder: loads base + adapter in 4-bit with Unsloth (no merge needed)")
    ap.add_argument("--model", default="ipersona", help="model name for the endpoint")
    ap.add_argument("--subject", default="the subject")
    ap.add_argument("--correspondent", default="the owner")
    ap.add_argument("--relation", default="partner")
    ap.add_argument("--channel", default="whatsapp")
    ap.add_argument("--style-card", default=None, help="style_card.txt from singlish/style_profile.py")
    ap.add_argument("--multi-turn", action="store_true", help="keep the conversation going across the 10 prompts")
    ap.add_argument("--output", default=None, help="write replies as JSON here")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    if not args.dry_run and not (args.endpoint or args.local or args.adapter):
        ap.error("give --endpoint, --local or --adapter (or --dry-run)")

    style = ""
    if args.style_card:
        with open(args.style_card, encoding="utf-8") as f:
            style = f.read()
    system = system_card(args.subject, args.correspondent, args.relation, args.channel, style)
    local = None
    if not args.dry_run:
        local = AdapterLocal(args.adapter) if args.adapter else (Local(args.local) if args.local else None)
    api_key = os.environ.get("INFER_API_KEY")

    history: List[Dict[str, str]] = []
    results = []
    for i, p in enumerate(PROMPTS, 1):
        body = build_request(args.model, system, p, history if args.multi_turn else [])
        if args.dry_run:
            reply = "[dry-run]"
        elif local:
            reply = local(body)
        else:
            reply = call_endpoint(args.endpoint, body, api_key)
        print("{:>2}. {}".format(i, p))
        for line in reply.strip().split("\n"):
            print("    → {}".format(line))
        results.append({"prompt": p, "reply": reply})
        if args.multi_turn:
            history += [{"role": "user", "content": p}, {"role": "assistant", "content": reply}]
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump({"system": system, "sampling": config.SAMPLING, "results": results}, f,
                      ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
