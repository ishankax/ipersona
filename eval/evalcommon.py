"""Shared bits for the evaluation scripts: text features, I/O, the endpoint client."""
from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter
from typing import Any, Dict, Iterable, List, Optional

HERE = os.path.dirname(os.path.abspath(__file__))
for p in ("pipeline", "singlish", "infer", "train"):
    sys.path.insert(0, os.path.join(HERE, "..", p))

import common as pcommon   # noqa: E402  (pipeline/common.py)
import normalize           # noqa: E402
import langid              # noqa: E402

LAUGH_RE = re.compile(r"(?:(?:ha){2,}|(?:he){2,}|(?:ho){2,}|l+o+l+|lmao|lol+|x{2,}|eh{2,}|aw{2,})", re.I)
ELONG_RE = re.compile(r"(.)\1{2,}")
PLACEHOLDER_RE = re.compile(r"<(?:PHONE|NIC|OTP|ACCOUNT|EMAIL|URL|ADDRESS|PASSPORT|CODE)_\d+>")
_TAGGER: Optional[langid.LangID] = None


def tagger() -> langid.LangID:
    global _TAGGER
    if _TAGGER is None:
        _TAGGER = langid.LangID()
    return _TAGGER


def read_jsonl(path: str) -> List[Dict[str, Any]]:
    return pcommon.read_messages(path)


def write_jsonl(rows: Iterable[Dict[str, Any]], path: str) -> int:
    return pcommon.write_messages(rows, path)


def features(text: str) -> Dict[str, Any]:
    """Style features of one message (what the metrics and the classifier use)."""
    lines = [l for l in text.split("\n") if l.strip()]
    tokens = normalize.tokenize(text)
    letters = [c for c in text if c.isalpha()]
    upper = sum(1 for c in letters if c.isupper())
    emoji = [ch for ch in text if normalize._is_emoji_char(ch)]
    tg = tagger()
    en = si = 0
    for tok in re.findall(r"[A-Za-z][A-Za-z']*", text):
        lab = tg.classify(tok)
        if lab == "en":
            en += 1
        elif lab == "si-latin":
            si += 1
    return {
        "chars": len(text), "words": len(tokens), "lines": max(1, len(lines)),
        "emoji": len(emoji), "emoji_set": emoji, "has_emoji": bool(emoji),
        "caps_ratio": (upper / len(letters)) if letters else 0.0,
        "elongated": sum(1 for t in tokens if ELONG_RE.search(t)),
        "laughs": [m.lower() for m in LAUGH_RE.findall(text)],
        "exclaim": text.count("!"), "question": text.count("?"), "ellipsis": text.count("...") + text.count("…"),
        "en": en, "si": si, "sinhala_script": pcommon.has_sinhala(text),
        "short": len(tokens) <= 2, "placeholders": PLACEHOLDER_RE.findall(text),
    }


def distinct_n(texts: Iterable[str], n: int) -> float:
    grams: Counter = Counter()
    total = 0
    for t in texts:
        toks = [k for k in normalize.key_text(t).split() if k]
        for i in range(len(toks) - n + 1):
            grams[tuple(toks[i:i + n])] += 1
            total += 1
    return round(len(grams) / total, 3) if total else 0.0


def pairs_from(path: str) -> List[Dict[str, Any]]:
    """gen.jsonl rows: {real, generated, correspondent, prompt_messages?}."""
    rows = read_jsonl(path)
    return [r for r in rows if r.get("real") is not None and r.get("generated") is not None]
