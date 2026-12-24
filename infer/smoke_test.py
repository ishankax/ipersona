#!/usr/bin/env python3
"""Five prompts against the live endpoint: cold vs warm latency, tokens/s, cost per reply.

    export INFER_URL=https://xxxx.endpoints.huggingface.cloud/v1  INFER_API_KEY=hf_...
    python3 infer/smoke_test.py --model ipersona --hourly 0.70

    python3 infer/smoke_test.py --endpoint http://HOST:8000/v1 --model ipersona --hourly 0.35

The first request is the cold one (a scale-to-zero host may take minutes — the
script waits up to --timeout seconds and sends the X-Scale-Up-Timeout header for
Hugging Face). ``--per-mtoken`` instead of ``--hourly`` for per-token hosts.
Writes a JSON report with ``--output``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import client as common  # noqa: E402

PROMPTS = [
    "ayubowan! mokada karanne?",
    "machan heta enawada?",
    "oya kohedha dan?",
    "api kandy yamu next week?",
    "good night ❤️",
]
SYSTEM = ("You are the subject, texting the owner (partner) on whatsapp.\n"
          "Reply the way you really text: short, casual messages, Singlish and English mixed, "
          "emoji and typos kept as they are. Never mention that you are an AI or a model.")


def cost_per_reply(seconds: float, hourly: float, per_mtoken: float, tokens: int) -> float:
    """Dollars for one reply: GPU time at an hourly rate, or tokens at a per-million rate."""
    if hourly:
        return round(seconds / 3600.0 * hourly, 5)
    if per_mtoken:
        return round(tokens / 1_000_000.0 * per_mtoken, 5)
    return 0.0


def summarise(replies: List[Dict[str, Any]], hourly: float, per_mtoken: float) -> Dict[str, Any]:
    warm = [r for r in replies[1:] if r["ok"]] or [r for r in replies if r["ok"]]
    cold = replies[0] if replies else None
    avg = lambda key: round(sum(r[key] for r in warm) / len(warm), 2) if warm else 0.0  # noqa: E731
    return {
        "cold_seconds": cold["seconds"] if cold else None,
        "warm_seconds_avg": avg("seconds"),
        "tokens_per_second_avg": avg("tokens_per_second"),
        "completion_tokens_avg": avg("completion_tokens"),
        "cost_per_reply_usd": cost_per_reply(avg("seconds"), hourly, per_mtoken,
                                             int(avg("completion_tokens") + avg("prompt_tokens"))),
        "ok": sum(1 for r in replies if r["ok"]), "failed": sum(1 for r in replies if not r["ok"]),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--endpoint", default=None, help="base URL ending in /v1 (default: $INFER_URL)")
    ap.add_argument("--model", default=os.environ.get("INFER_MODEL", "ipersona"))
    ap.add_argument("--hourly", type=float, default=0.0, help="GPU price per hour (HF L4 0.70, Vast 3090 ~0.25)")
    ap.add_argument("--per-mtoken", type=float, default=0.0, help="price per 1M tokens for per-token hosts")
    ap.add_argument("--timeout", type=int, default=900, help="seconds to wait for the cold request")
    ap.add_argument("--output", default=None)
    args = ap.parse_args(argv)
    url = args.endpoint or common.env("INFER_URL", required=True)
    key = common.env("INFER_API_KEY")

    replies: List[Dict[str, Any]] = []
    for i, p in enumerate(PROMPTS, 1):
        body = common.build_body(args.model, [{"role": "system", "content": SYSTEM},
                                              {"role": "user", "content": p}])
        try:
            r = common.chat(url, body, key, timeout=args.timeout,
                            extra_headers={"X-Scale-Up-Timeout": str(args.timeout)})
            rec = {"prompt": p, "reply": r.text, "seconds": round(r.seconds, 2),
                   "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens,
                   "tokens_per_second": r.tokens_per_second, "ok": True}
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            rec = {"prompt": p, "reply": "", "seconds": 0.0, "prompt_tokens": 0, "completion_tokens": 0,
                   "tokens_per_second": 0.0, "ok": False, "error": str(e)}
        replies.append(rec)
        label = "cold" if i == 1 else "warm"
        print("{:>2}. [{}] {:>6.1f}s  {:>5} tok/s  {}".format(i, label, rec["seconds"], rec["tokens_per_second"], p))
        for line in (rec["reply"] or rec.get("error", "")).strip().split("\n"):
            print("      → " + line)
        time.sleep(0.5)

    s = summarise(replies, args.hourly, args.per_mtoken)
    print("-" * 60)
    print("cold {}s, warm avg {}s, {} tok/s, ~${} per reply ({} ok, {} failed)".format(
        s["cold_seconds"], s["warm_seconds_avg"], s["tokens_per_second_avg"],
        s["cost_per_reply_usd"], s["ok"], s["failed"]))
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump({"endpoint": url, "model": args.model, "summary": s, "replies": replies},
                      f, ensure_ascii=False, indent=2)
    return 0 if s["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
