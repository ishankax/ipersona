#!/usr/bin/env python3
"""Compare generated replies with the real ones: distributions, deltas, traffic lights.

    python3 eval/style_metrics.py --pairs OUT/eval/gen.jsonl --lexicon OUT/lexicon.json --output OUT/eval/style.md
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
from collections import Counter
from typing import Any, Dict, List

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evalcommon as ec  # noqa: E402

# metric: (label, tolerance as a fraction of the real value or absolute, kind)
SPEC = [
    ("chars_median", "median characters per message", 0.35, "rel"),
    ("lines_mean", "lines (burst parts) per message", 0.35, "rel"),
    ("short_share", "share of 1–2 word replies", 0.12, "abs"),
    ("emoji_share", "share of messages with emoji", 0.12, "abs"),
    ("emoji_overlap", "top-10 emoji overlap (Jaccard)", 0.4, "min"),
    ("caps_ratio", "capital letters ratio", 0.05, "abs"),
    ("elong_share", "share of messages with stretched words", 0.08, "abs"),
    ("laugh_share", "share of messages with laughter", 0.08, "abs"),
    ("laugh_overlap", "laughter forms overlap", 0.5, "min"),
    ("singlish_ratio", "Singlish share of Latin words", 0.12, "abs"),
    ("script_share", "share with Sinhala script", 0.08, "abs"),
    ("exclaim_rate", "exclamation marks per message", 0.3, "abs"),
    ("question_rate", "question marks per message", 0.3, "abs"),
    ("ellipsis_rate", "ellipses per message", 0.2, "abs"),
    ("distinct2", "distinct-2 (variety)", 0.15, "abs"),
    ("variant_agreement", "preferred-spelling agreement with the lexicon", 0.7, "min"),
    ("placeholder_leaks", "redaction placeholders in output", 0, "zero"),
]


def summarise(texts: List[str], alias: Dict[str, str], preferred: Dict[str, str]) -> Dict[str, Any]:
    f = [ec.features(t) for t in texts]
    n = max(1, len(f))
    emoji_top = [e for e, _ in Counter(x for d in f for x in d["emoji_set"]).most_common(10)]
    laughs = Counter(x for d in f for x in d["laughs"])
    latin = sum(d["en"] + d["si"] for d in f)
    agree = total = 0
    for t in texts:
        for tok in ec.normalize.tokenize(t):
            low = tok.lower()
            head = alias.get(low)
            if head and head in preferred:
                total += 1
                agree += low == preferred[head]
    return {
        "n": len(texts),
        "chars_median": statistics.median([d["chars"] for d in f]) if f else 0,
        "lines_mean": round(sum(d["lines"] for d in f) / n, 2),
        "short_share": round(sum(d["short"] for d in f) / n, 3),
        "emoji_share": round(sum(d["has_emoji"] for d in f) / n, 3),
        "emoji_top": emoji_top,
        "caps_ratio": round(sum(d["caps_ratio"] for d in f) / n, 3),
        "elong_share": round(sum(1 for d in f if d["elongated"]) / n, 3),
        "laugh_share": round(sum(1 for d in f if d["laughs"]) / n, 3),
        "laugh_forms": [k for k, _ in laughs.most_common(8)],
        "singlish_ratio": round(sum(d["si"] for d in f) / latin, 3) if latin else 0.0,
        "script_share": round(sum(d["sinhala_script"] for d in f) / n, 3),
        "exclaim_rate": round(sum(d["exclaim"] for d in f) / n, 3),
        "question_rate": round(sum(d["question"] for d in f) / n, 3),
        "ellipsis_rate": round(sum(d["ellipsis"] for d in f) / n, 3),
        "distinct2": ec.distinct_n(texts, 2),
        "variant_total": total, "variant_agree": agree,
        "placeholder_leaks": sum(len(d["placeholders"]) for d in f),
    }


def jaccard(a: List[str], b: List[str]) -> float:
    sa, sb = set(a), set(b)
    return round(len(sa & sb) / len(sa | sb), 3) if (sa | sb) else 1.0


def compare(real: Dict[str, Any], gen: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    gen = dict(gen)
    gen["emoji_overlap"] = jaccard(real["emoji_top"], gen["emoji_top"])
    gen["laugh_overlap"] = jaccard(real["laugh_forms"], gen["laugh_forms"])
    gen["variant_agreement"] = round(gen["variant_agree"] / gen["variant_total"], 3) if gen["variant_total"] else 1.0
    for key, label, tol, kind in SPEC:
        r = real.get(key)
        g = gen.get(key)
        if kind == "rel":
            delta = (g - r) / r if r else 0.0
            ok = abs(delta) <= tol
            light = "🟢" if ok else ("🟡" if abs(delta) <= tol * 2 else "🔴")
            shown = "{:+.0%}".format(delta)
        elif kind == "abs":
            delta = g - r
            ok = abs(delta) <= tol
            light = "🟢" if ok else ("🟡" if abs(delta) <= tol * 2 else "🔴")
            shown = "{:+.3f}".format(delta)
        elif kind == "min":
            light = "🟢" if g >= tol else ("🟡" if g >= tol / 2 else "🔴")
            shown = "{:.2f}".format(g)
            r = "—"
        else:  # zero
            light = "🟢" if g == 0 else "🔴"
            shown = str(g)
            r = 0
        rows.append({"metric": label, "real": r, "generated": g, "delta": shown, "light": light})
    return rows


def render(rows: List[Dict[str, Any]], real: Dict[str, Any], gen: Dict[str, Any], per_corr: Dict[str, Dict[str, Any]]) -> str:
    L = ["# Style metrics — generated vs real", "", "{} real / {} generated replies.".format(real["n"], gen["n"]), "",
         "| Metric | Real | Generated | Δ | |", "|---|---:|---:|---:|:-:|"]
    for r in rows:
        L.append("| {} | {} | {} | {} | {} |".format(r["metric"], r["real"], r["generated"], r["delta"], r["light"]))
    greens = sum(1 for r in rows if r["light"] == "🟢")
    reds = [r["metric"] for r in rows if r["light"] == "🔴"]
    L += ["", "**{} of {} green.** {}".format(greens, len(rows), ("Red: " + ", ".join(reds) + ".") if reds else "No red."),
          "", "Top emoji — real: {}  generated: {}".format(" ".join(real["emoji_top"]) or "–", " ".join(gen["emoji_top"]) or "–"),
          "Laughter — real: {}  generated: {}".format(", ".join(real["laugh_forms"]) or "–", ", ".join(gen["laugh_forms"]) or "–"), ""]
    if per_corr:
        L += ["## Per correspondent (median chars, emoji share, Singlish ratio)", "", "| Correspondent | n | real | generated |", "|---|---:|---|---|"]
        for c, d in sorted(per_corr.items()):
            L.append("| {} | {} | {} / {} / {} | {} / {} / {} |".format(
                c, d["n"], d["real"]["chars_median"], d["real"]["emoji_share"], d["real"]["singlish_ratio"],
                d["gen"]["chars_median"], d["gen"]["emoji_share"], d["gen"]["singlish_ratio"]))
    L += ["", "How to read: 🟢 within tolerance of the real distribution, 🟡 within twice, 🔴 off. Red on length or "
          "Singlish ratio means the voice is wrong (data or base model); red on variety (distinct-2) with everything "
          "else green means repetition — raise the repetition penalty or lower the epochs."]
    return "\n".join(L) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--pairs", required=True, help="gen.jsonl from eval/generate.py")
    ap.add_argument("--lexicon", default=None, help="lexicon.json (preferred-variant agreement)")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    pairs = [p for p in ec.pairs_from(args.pairs) if p.get("generated")]
    if not pairs:
        print("no generated replies in", args.pairs)
        return 2
    alias: Dict[str, str] = {}
    preferred: Dict[str, str] = {}
    if args.lexicon and os.path.exists(args.lexicon):
        lex = json.load(open(args.lexicon, encoding="utf-8"))
        alias = {k.lower(): v.lower() for k, v in (lex.get("alias") or {}).items()}
        psv = (lex.get("per_speaker_variants") or {}).get("subject") or {}
        for head, counts in psv.items():
            if isinstance(counts, dict) and counts:
                preferred[head.lower()] = max(counts.items(), key=lambda kv: kv[1])[0].lower()
    real = summarise([p["real"] for p in pairs], alias, preferred)
    gen = summarise([p["generated"] for p in pairs], alias, preferred)
    rows = compare(real, gen)
    per: Dict[str, Dict[str, Any]] = {}
    by: Dict[str, List[dict]] = {}
    for p in pairs:
        by.setdefault(p.get("correspondent") or "?", []).append(p)
    for c, ps in by.items():
        if len(ps) >= 5:
            per[c] = {"n": len(ps), "real": summarise([p["real"] for p in ps], alias, preferred), "gen": summarise([p["generated"] for p in ps], alias, preferred)}
    text = render(rows, real, gen, per)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
