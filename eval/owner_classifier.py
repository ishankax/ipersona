#!/usr/bin/env python3
"""Does a reply read like the subject or like someone else? A char-n-gram logistic regression.

    python3 eval/owner_classifier.py train --corpus OUT/filtered.jsonl --model OUT/eval/owner_clf.json
    python3 eval/owner_classifier.py score --model OUT/eval/owner_clf.json --pairs OUT/eval/gen.jsonl --output OUT/eval/classifier.md

Standard library only: hashed TF-IDF-ish char 3–5-gram features, logistic regression by SGD.
Trained on the subject's messages (positive) vs everybody else's (negative), evaluated on a held-out
20 %. Target: ≥ 80 % of generated replies classified as the subject, and the real holdout replies
should score about the same — if real replies score 70 % the classifier is weak, not the model.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
from collections import defaultdict
from typing import Dict, Iterable, List, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import evalcommon as ec  # noqa: E402

DIM = 1 << 18


def ngrams(text: str) -> Iterable[str]:
    t = " " + text.lower() + " "
    for n in (3, 4, 5):
        for i in range(len(t) - n + 1):
            yield t[i:i + n]
    f = ec.features(text)
    yield "#emoji={}".format(min(f["emoji"], 3))
    yield "#short" if f["short"] else "#long"
    yield "#lines={}".format(min(f["lines"], 3))
    yield "#elong" if f["elongated"] else "#noelong"
    yield "#laugh" if f["laughs"] else "#nolaugh"


def vectorise(text: str, idf: Dict[int, float] | None = None) -> Dict[int, float]:
    counts: Dict[int, float] = defaultdict(float)
    for g in ngrams(text):
        counts[hash(g) % DIM] += 1.0
    norm = math.sqrt(sum(v * v for v in counts.values())) or 1.0
    out = {k: (1 + math.log(v)) / norm for k, v in counts.items()}
    if idf:
        out = {k: v * idf.get(k, 1.0) for k, v in out.items()}
    return out


class Model:
    def __init__(self) -> None:
        self.w: Dict[int, float] = {}
        self.b = 0.0
        self.idf: Dict[int, float] = {}

    def predict_proba(self, text: str) -> float:
        x = vectorise(text, self.idf)
        z = self.b + sum(self.w.get(k, 0.0) * v for k, v in x.items())
        return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))

    def fit(self, rows: List[Tuple[str, int]], epochs: int = 6, lr: float = 0.5, l2: float = 1e-5, seed: int = 1) -> None:
        df: Dict[int, int] = defaultdict(int)
        for t, _ in rows:
            for k in set(hash(g) % DIM for g in ngrams(t)):
                df[k] += 1
        n = len(rows)
        self.idf = {k: math.log((n + 1) / (v + 1)) + 1 for k, v in df.items()}
        xs = [(vectorise(t, self.idf), y) for t, y in rows]
        rng = random.Random(seed)
        for ep in range(epochs):
            rng.shuffle(xs)
            rate = lr / (1 + ep)
            for x, y in xs:
                z = self.b + sum(self.w.get(k, 0.0) * v for k, v in x.items())
                p = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))
                g = p - y
                for k, v in x.items():
                    self.w[k] = self.w.get(k, 0.0) * (1 - rate * l2) - rate * g * v
                self.b -= rate * g

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"b": self.b, "w": {str(k): v for k, v in self.w.items() if abs(v) > 1e-6}, "idf": {str(k): v for k, v in self.idf.items()}}, f)

    @classmethod
    def load(cls, path: str) -> "Model":
        m = cls()
        d = json.load(open(path, encoding="utf-8"))
        m.b = d["b"]
        m.w = {int(k): v for k, v in d["w"].items()}
        m.idf = {int(k): v for k, v in d["idf"].items()}
        return m


def train(corpus: List[dict], seed: int = 1, min_words: int = 1) -> Tuple[Model, Dict[str, float]]:
    rows = [(m["text"], 1 if m.get("speaker") == "subject" else 0) for m in corpus
            if m.get("text") and len(m["text"].split()) >= min_words]
    rng = random.Random(seed)
    rng.shuffle(rows)
    cut = max(1, int(len(rows) * 0.8))
    tr, te = rows[:cut], rows[cut:] or rows[:cut]
    pos = sum(y for _, y in tr)
    # balance by downsampling the majority class
    neg = [r for r in tr if r[1] == 0]
    posr = [r for r in tr if r[1] == 1]
    k = min(len(neg), len(posr))
    tr = rng.sample(neg, k) + rng.sample(posr, k)
    m = Model()
    m.fit(tr)
    correct = sum(1 for t, y in te if (m.predict_proba(t) >= 0.5) == bool(y))
    real_subject = [t for t, y in te if y == 1]
    rs = sum(1 for t in real_subject if m.predict_proba(t) >= 0.5) / len(real_subject) if real_subject else 0.0
    return m, {"train_rows": len(tr), "test_rows": len(te), "accuracy": round(correct / len(te), 3), "real_subject_rate": round(rs, 3), "positives": pos}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["train", "score"])
    ap.add_argument("--corpus", help="filtered.jsonl (train)")
    ap.add_argument("--model", required=True, help="classifier JSON to write / read")
    ap.add_argument("--pairs", help="gen.jsonl (score)")
    ap.add_argument("--output", help="markdown report (score)")
    args = ap.parse_args(argv)
    if args.cmd == "train":
        if not args.corpus:
            ap.error("--corpus is required")
        m, stats = train(ec.read_jsonl(args.corpus))
        m.save(args.model)
        print("trained on {train_rows} balanced rows; held-out accuracy {accuracy:.1%}; real subject replies classified "
              "as subject: {real_subject_rate:.1%} -> {model}".format(model=args.model, **stats))
        return 0
    if not args.pairs or not args.output:
        ap.error("--pairs and --output are required for score")
    m = Model.load(args.model)
    pairs = [p for p in ec.pairs_from(args.pairs) if p.get("generated")]
    by: Dict[str, List[Tuple[float, float]]] = defaultdict(list)
    for p in pairs:
        by[p.get("correspondent") or "?"].append((m.predict_proba(p["generated"]), m.predict_proba(p["real"])))
    allp = [x for v in by.values() for x in v]
    gen_rate = sum(1 for g, _ in allp if g >= 0.5) / len(allp) if allp else 0.0
    real_rate = sum(1 for _, r in allp if r >= 0.5) / len(allp) if allp else 0.0
    L = ["# Owner classifier — does it read like the subject?", "",
         "Generated replies classified as the subject: **{:.1%}** (target ≥ 80 %). Real holdout replies: {:.1%} "
         "(the ceiling — if this is low the classifier is weak, not the model).".format(gen_rate, real_rate), "",
         "| Correspondent | n | generated as subject | real as subject |", "|---|---:|---:|---:|"]
    for c, v in sorted(by.items()):
        L.append("| {} | {} | {:.0%} | {:.0%} |".format(c, len(v), sum(1 for g, _ in v if g >= 0.5) / len(v), sum(1 for _, r in v if r >= 0.5) / len(v)))
    verdict = "PASS" if gen_rate >= 0.8 or (real_rate and gen_rate >= real_rate - 0.1) else "FAIL"
    L += ["", "**{}**".format(verdict), ""]
    text = "\n".join(L)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
