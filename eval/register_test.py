#!/usr/bin/env python3
"""Same opener, five correspondents: does the register shift the way the person's does?

    python3 eval/register_test.py --endpoint $INFER_URL --model ipersona --subject Nuwan \
        --style-card OUT/style_card.txt --output OUT/eval/register.md [--corpus OUT/filtered.jsonl]

With ``--corpus`` the real per-correspondent style (median length, emoji share, Singlish ratio)
is shown next to the generated one, so you can see whether the model is more formal with
"Amma" and looser with "Machan" like the real person. ``--dry-run`` prints the prompts.
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys
import urllib.error
from collections import defaultdict
from typing import Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "infer"))
import evalcommon as ec  # noqa: E402
import client            # noqa: E402

DEFAULT_CORRESPONDENTS = [("Amma", "mother"), ("Fathima", "partner"), ("Rohan", "friend"), ("Mr Perera", "boss"), ("Nimali", "colleague")]
OPENERS = ["hi, mokada karanne?", "can we talk later tonight?", "heta enawada?", "sorry I missed your call", "happy birthday!! 🎉"]


def card(subject: str, correspondent: str, relation: str, style: str) -> str:
    c = ("You are {s}, texting {c} ({r}) on whatsapp.\nReply the way {s} really texts: short, casual messages, Singlish and English mixed, "
         "emoji and typos kept as they are. Never mention that you are an AI or a model.").format(s=subject, c=correspondent, r=relation)
    return c + ("\n" + style.strip() if style else "")


def summarise(texts: List[str]) -> Dict[str, float]:
    f = [ec.features(t) for t in texts]
    n = max(1, len(f))
    latin = sum(d["en"] + d["si"] for d in f)
    return {"chars": statistics.median([d["chars"] for d in f]) if f else 0, "emoji": round(sum(d["has_emoji"] for d in f) / n, 2),
            "singlish": round(sum(d["si"] for d in f) / latin, 2) if latin else 0.0, "caps": round(sum(d["caps_ratio"] for d in f) / n, 2)}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--endpoint", default=os.environ.get("INFER_URL"))
    ap.add_argument("--model", default=os.environ.get("INFER_MODEL", "ipersona"))
    ap.add_argument("--subject", default="the subject")
    ap.add_argument("--style-card", default=None)
    ap.add_argument("--corpus", default=None, help="filtered.jsonl for the real per-correspondent style")
    ap.add_argument("--correspondents", default=None, help="'Name:relation,Name:relation' (default: five generic ones)")
    ap.add_argument("--output", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    style = open(args.style_card, encoding="utf-8").read() if args.style_card else ""
    corr = [tuple(x.split(":", 1)) for x in args.correspondents.split(",")] if args.correspondents else DEFAULT_CORRESPONDENTS
    key = os.environ.get("INFER_API_KEY")
    replies: Dict[str, List[str]] = defaultdict(list)
    table: List[List[str]] = []
    for opener in OPENERS:
        row = [opener]
        for name, rel in corr:
            msgs = [{"role": "system", "content": card(args.subject, name, rel, style)}, {"role": "user", "content": opener}]
            if args.dry_run:
                reply = "[dry-run]"
            else:
                if not args.endpoint:
                    ap.error("--endpoint or INFER_URL is required")
                try:
                    reply = client.chat(args.endpoint, client.build_body(args.model, msgs), key, timeout=600, extra_headers={"X-Scale-Up-Timeout": "600"}).text.strip()
                except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
                    reply = "[error {}]".format(e)
            replies[name].append(reply)
            row.append(reply.replace("\n", " / ").replace("|", "\\|")[:80])
        table.append(row)
    real: Dict[str, Dict[str, float]] = {}
    if args.corpus and os.path.exists(args.corpus):
        by: Dict[str, List[str]] = defaultdict(list)
        for m in ec.read_jsonl(args.corpus):
            if m.get("speaker") == "subject" and m.get("text"):
                by[m.get("correspondent", "")].append(m["text"])
        for name, _ in corr:
            match = next((k for k in by if k.lower().startswith(name.lower().split()[0])), None)
            if match and len(by[match]) >= 20:
                real[name] = summarise(by[match])
    L = ["# Register test — same opener, different people", "", "| Opener | " + " | ".join(n for n, _ in corr) + " |", "|---|" + "---|" * len(corr)]
    for row in table:
        L.append("| " + " | ".join(row) + " |")
    L += ["", "## Style per correspondent (generated{})".format(", real in brackets" if real else ""), "", "| Correspondent | median chars | emoji share | Singlish ratio | caps |", "|---|---:|---:|---:|---:|"]
    for name, rel in corr:
        g = summarise([r for r in replies[name] if not r.startswith("[")])
        r = real.get(name)
        fmt = lambda k: "{}{}".format(g[k], " ({})".format(r[k]) if r else "")  # noqa: E731
        L.append("| {} ({}) | {} | {} | {} | {} |".format(name, rel, fmt("chars"), fmt("emoji"), fmt("singlish"), fmt("caps")))
    L += ["", "What to look for: the persona should be warmer/looser with the partner and friend, plainer with the boss/mother, "
          "and the generated numbers should move in the same direction as the real ones. If every column looks the same, the "
          "system card's relation is being ignored — more data per correspondent or a longer training run."]
    text = "\n".join(L) + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
