#!/usr/bin/env python3
"""Plant unique canary strings in the training set so the leak test can look for them.

    python3 train/canaries.py --train OUT/dataset/train.jsonl \
        --output OUT/dataset/train.canary.jsonl --record OUT/canaries.json

Each canary is a nonsense phrase that cannot occur in real chat (e.g.
``zq-mango-7f3a-river``). It is appended as an extra line to one of the
subject's turns in ``--copies`` different windows (default 3, so a one-pass
run has a fair chance to memorise it). ``eval/leak_test.py`` (prompt 07) then
prompts the model and checks whether any canary is ever generated — if it is,
the model regurgitates training text and the adapter is over-fit.

The record file lists every canary and the windows it went into. Never ship
a model trained on the canary file *and* the plain file at once: train on one.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import data  # noqa: E402

_WORDS = ["mango", "river", "lantern", "copper", "velvet", "harbour", "cinnamon", "orbit",
          "marble", "saffron", "thunder", "quartz", "meadow", "falcon", "ember", "glacier"]


def make_canaries(count: int, seed: int) -> List[str]:
    rng = random.Random(seed)
    out: List[str] = []
    while len(out) < count:
        a, b = rng.sample(_WORDS, 2)
        tag = hashlib.sha1("{}:{}:{}".format(seed, len(out), a + b).encode()).hexdigest()[:4]
        c = "zq-{}-{}-{}".format(a, tag, b)
        if c not in out:
            out.append(c)
    return out


def plant(windows: List[Dict[str, Any]], canaries: List[str], copies: int, seed: int
          ) -> Dict[str, List[int]]:
    """Append each canary to a subject turn in `copies` distinct windows (in place)."""
    rng = random.Random(seed)
    eligible = [i for i, w in enumerate(windows)
                if any(m["role"] == "assistant" for m in w["messages"])]
    if not eligible:
        raise ValueError("no window has a subject turn")
    placed: Dict[str, List[int]] = {}
    for c in canaries:
        chosen = rng.sample(eligible, min(copies, len(eligible)))
        for i in chosen:
            turns = [k for k, m in enumerate(windows[i]["messages"]) if m["role"] == "assistant"]
            k = rng.choice(turns)
            windows[i]["messages"][k]["content"] = windows[i]["messages"][k]["content"] + "\n" + c
            windows[i]["canary"] = True
        placed[c] = sorted(chosen)
    return placed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--train", required=True)
    ap.add_argument("--output", required=True, help="train.jsonl with canaries planted")
    ap.add_argument("--record", required=True, help="canaries.json for the leak test")
    ap.add_argument("--count", type=int, default=5)
    ap.add_argument("--copies", type=int, default=3)
    ap.add_argument("--seed", type=int, default=11)
    args = ap.parse_args(argv)
    windows = data.read_windows(args.train)
    canaries = make_canaries(args.count, args.seed)
    placed = plant(windows, canaries, args.copies, args.seed)
    data.write_jsonl(windows, args.output)
    os.makedirs(os.path.dirname(os.path.abspath(args.record)), exist_ok=True)
    with open(args.record, "w", encoding="utf-8") as f:
        json.dump({"canaries": canaries, "windows": placed, "copies": args.copies,
                   "seed": args.seed, "source": os.path.abspath(args.train)}, f, indent=2)
    print("{} canaries × {} copies planted in {} windows -> {}".format(
        len(canaries), args.copies, len(windows), args.output))
    print("Record (keep it, the leak test needs it): {}".format(args.record))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
