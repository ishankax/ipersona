#!/usr/bin/env python3
"""A printable blind test: 30 pairs, one real reply and one generated, in random order.

    python3 eval/blind_test.py --pairs OUT/eval/gen.jsonl --output OUT/eval/blind_test.md --n 30 --seed 7

Writes the sheet (no answers) and ``blind_test.key.json`` (the answers). Give the sheet to
1–2 people who know the person; score with ``--score answers.txt`` where each line is
``<pair number> <A|B>``. Target: they pick the generated one as "real" in > 50 % of pairs
(i.e. they cannot tell) — 50 % is chance.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
from typing import List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evalcommon as ec  # noqa: E402


def context_of(p: dict, turns: int = 3) -> List[str]:
    msgs = [m for m in (p.get("prompt_messages") or []) if m.get("role") != "system"][-turns:]
    return ["{}: {}".format("them" if m["role"] == "user" else "me", m["content"].replace("\n", " / ")) for m in msgs]


def make(pairs: List[dict], n: int, seed: int) -> "tuple[List[dict], List[str]]":
    rng = random.Random(seed)
    usable = [p for p in pairs if p.get("generated") and p.get("real") and p["generated"].strip() != p["real"].strip()]
    rng.shuffle(usable)
    chosen = usable[:n]
    sheet: List[dict] = []
    key: List[str] = []
    for i, p in enumerate(chosen, 1):
        real_is_a = rng.random() < 0.5
        a, b = (p["real"], p["generated"]) if real_is_a else (p["generated"], p["real"])
        sheet.append({"n": i, "context": context_of(p), "A": a, "B": b})
        key.append("A" if real_is_a else "B")
    return sheet, key


def render(sheet: List[dict]) -> str:
    L = ["# Which one is really them?", "",
         "For each pair, read the short context, then circle **A** or **B** — the reply you believe the real person wrote. "
         "One is real, one is the bot. Go with your gut; do not spend more than 20 seconds per pair.", "",
         "Name: ____________   Date: ________", ""]
    for s in sheet:
        L += ["---", "", "### {}".format(s["n"]), ""]
        for c in s["context"]:
            L.append("> " + c)
        L += ["", "**A:** " + s["A"].replace("\n", " / "), "", "**B:** " + s["B"].replace("\n", " / "), "", "Real one:  A  /  B", ""]
    return "\n".join(L) + "\n"


def score(key: List[str], answers_path: str) -> str:
    answers = {}
    for line in open(answers_path, encoding="utf-8"):
        parts = line.split()
        if len(parts) >= 2 and parts[0].isdigit():
            answers[int(parts[0])] = parts[1].strip().upper()[:1]
    fooled = sum(1 for i, k in enumerate(key, 1) if answers.get(i) and answers[i] != k)
    answered = sum(1 for i in range(1, len(key) + 1) if answers.get(i))
    rate = fooled / answered if answered else 0.0
    return "{} of {} answered pairs: the bot was picked as the real one in {} ({:.0%}). {}".format(
        answered, len(key), fooled, rate, "PASS (≥ 50 % = indistinguishable)" if rate >= 0.5 else "FAIL — the judge could tell")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pairs", help="gen.jsonl")
    ap.add_argument("--output", help="sheet .md to write")
    ap.add_argument("--n", type=int, default=30)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--score", help="answers file (lines '<n> <A|B>'); needs --key")
    ap.add_argument("--key", help="blind_test.key.json (default: next to --output)")
    args = ap.parse_args(argv)
    if args.score:
        key_path = args.key or (os.path.splitext(args.output)[0] + ".key.json" if args.output else None)
        if not key_path:
            ap.error("--key is required with --score")
        print(score(json.load(open(key_path, encoding="utf-8"))["key"], args.score))
        return 0
    if not args.pairs or not args.output:
        ap.error("--pairs and --output are required")
    sheet, key = make(ec.pairs_from(args.pairs), args.n, args.seed)
    if len(sheet) < args.n:
        print("only {} usable pairs (asked for {})".format(len(sheet), args.n))
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(render(sheet))
    key_path = os.path.splitext(args.output)[0] + ".key.json"
    with open(key_path, "w", encoding="utf-8") as f:
        json.dump({"key": key, "seed": args.seed}, f)
    print("{} pairs -> {} (answers in {} — do not show the judges)".format(len(sheet), args.output, key_path))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
