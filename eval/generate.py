#!/usr/bin/env python3
"""Generate the model's reply for every holdout window, next to the real reply.

    python3 eval/generate.py --holdout OUT/dataset/holdout_latest_month.jsonl --output OUT/eval/gen.jsonl \
        --endpoint $INFER_URL --model ipersona --style-card OUT/style_card.txt

For each window the model sees the system card + every turn *before* the subject's last turn,
and must produce that last turn. ``gen.jsonl`` rows: {real, generated, correspondent, relation,
channel, prompt_messages, ms}. ``--limit N`` for a quick run, ``--dry-run`` to only build prompts.
"""
from __future__ import annotations

import argparse
import os
import sys
import time
import urllib.error

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "infer"))
import evalcommon as ec  # noqa: E402
import client            # noqa: E402


def split_window(window: dict, style_card: str) -> "tuple[list, str] | None":
    """(prompt messages, real last subject reply) — or None when the window has no subject turn."""
    msgs = window.get("messages") or []
    last = max((i for i, m in enumerate(msgs) if m.get("role") == "assistant"), default=-1)
    if last < 1:
        return None
    prompt = [dict(m) for m in msgs[:last]]
    if style_card and prompt and prompt[0]["role"] == "system":
        prompt[0]["content"] = prompt[0]["content"] + "\n" + style_card.strip()
    # drop a trailing assistant turn so the model answers the other person, not itself
    while len(prompt) > 1 and prompt[-1]["role"] == "assistant":
        prompt.pop()
    return prompt, msgs[last]["content"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--holdout", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--endpoint", default=os.environ.get("INFER_URL"))
    ap.add_argument("--model", default=os.environ.get("INFER_MODEL", "ipersona"))
    ap.add_argument("--style-card", default=None)
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    style = open(args.style_card, encoding="utf-8").read() if args.style_card else ""
    windows = ec.read_jsonl(args.holdout)
    if args.limit:
        windows = windows[: args.limit]
    key = os.environ.get("INFER_API_KEY")
    out = []
    done = failed = 0
    for w in windows:
        sp = split_window(w, style)
        if not sp:
            continue
        prompt, real = sp
        row = {"real": real, "generated": None, "correspondent": w.get("correspondent", ""), "relation": w.get("relation", ""),
               "channel": w.get("channel", ""), "prompt_messages": prompt, "ms": 0}
        if args.dry_run:
            row["generated"] = ""
        else:
            if not args.endpoint:
                ap.error("--endpoint or INFER_URL is required (or --dry-run)")
            try:
                r = client.chat(args.endpoint, client.build_body(args.model, prompt), key, timeout=600,
                                extra_headers={"X-Scale-Up-Timeout": "600"})
                row["generated"] = r.text.strip()
                row["ms"] = int(r.seconds * 1000)
                done += 1
            except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
                row["generated"] = ""
                row["error"] = str(e)
                failed += 1
            time.sleep(0.2)
        out.append(row)
        if len(out) % 20 == 0:
            print("{} windows…".format(len(out)))
    ec.write_jsonl(out, args.output)
    print("{} pairs -> {} ({} generated, {} failed)".format(len(out), args.output, done, failed))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
