#!/usr/bin/env python3
"""Spelling-noise augmentation for the *other party's* turns only.

The subject's own messages are the training target and are copied through
**byte for byte** — a test proves it. Only the other person's messages get
random respellings, drawn from the variant lexicon (`lexicon.py` output), so
the model learns that `kawada`, `kewada` and `kawda` are the same question
without ever seeing its own voice changed.

    python3 singlish/augment.py --input data/filtered.jsonl \
        --lexicon data/lexicon.json --output data/augmented.jsonl --rate 0.15 --seed 1

Then build a second dataset from `augmented.jsonl` and concatenate the
`train.jsonl` files (see README). Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
from typing import Dict, List, Sequence

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "pipeline"))
import common  # noqa: E402

_WORD = re.compile(r"[A-Za-z][A-Za-z']*")


def load_lexicon(path: str) -> Dict[str, str]:
    """Return the word → canonical-head map from a lexicon JSON file."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if isinstance(data, dict) and isinstance(data.get("alias"), dict):
        return {str(k).casefold(): str(v).casefold() for k, v in data["alias"].items()}
    if isinstance(data, dict):
        return {str(k).casefold(): str(v).casefold() for k, v in data.items()
                if isinstance(v, str)}
    raise ValueError("{}: not a lexicon (expected an 'alias' object)".format(path))


def clusters(alias: Dict[str, str]) -> Dict[str, List[str]]:
    """Group every spelling under its head: head → [all spellings incl. head]."""
    out: Dict[str, List[str]] = {}
    for word, head in alias.items():
        out.setdefault(head, [])
        if word not in out[head]:
            out[head].append(word)
    for head, words in out.items():
        if head not in words:
            words.append(head)
        words.sort()
    return out


def _match_case(original: str, replacement: str) -> str:
    if original.isupper():
        return replacement.upper()
    if original[:1].isupper():
        return replacement[:1].upper() + replacement[1:]
    return replacement


def respell(text: str, alias: Dict[str, str], groups: Dict[str, List[str]],
            rate: float, rng: random.Random) -> str:
    """Replace some words by a sibling spelling from their cluster."""
    def swap(m: re.Match) -> str:
        word = m.group(0)
        low = word.casefold()
        head = alias.get(low, low)
        siblings = [w for w in groups.get(head, []) if w != low]
        if not siblings or rng.random() >= rate:
            return word
        return _match_case(word, rng.choice(siblings))
    return _WORD.sub(swap, text)


def augment(messages: Sequence[dict], alias: Dict[str, str], rate: float,
            seed: int) -> "tuple[List[dict], int]":
    """Return (messages, changed_count). Subject turns are the same objects' copies."""
    rng = random.Random(seed)
    groups = clusters(alias)
    out: List[dict] = []
    changed = 0
    for m in messages:
        new = dict(m)
        if m.get("speaker") != "subject" and m.get("text"):
            new_text = respell(m["text"], alias, groups, rate, rng)
            if new_text != m["text"]:
                changed += 1
                new["text"] = new_text
                new["augmented"] = True
        out.append(new)
    return out, changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="pipeline JSONL (redacted + filtered)")
    ap.add_argument("--lexicon", required=True, help="lexicon JSON from singlish/lexicon.py")
    ap.add_argument("--output", required=True, help="augmented JSONL to write")
    ap.add_argument("--rate", type=float, default=0.15,
                    help="chance that a word with known variants is respelled (default 0.15)")
    ap.add_argument("--seed", type=int, default=1)
    common.parse_args_subject(ap, required=False)
    args = ap.parse_args(argv)
    if not 0.0 <= args.rate <= 1.0:
        common.die("--rate must be between 0 and 1")
    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))
    if not os.path.isfile(args.lexicon):
        common.die("lexicon file not found: {}".format(args.lexicon))

    alias = load_lexicon(args.lexicon)
    messages = common.read_messages(args.input)
    out, changed = augment(messages, alias, args.rate, args.seed)
    common.write_messages(out, args.output)
    subject = sum(1 for m in messages if m.get("speaker") == "subject")
    print("{} messages -> {} ({} other-party messages respelled; {} subject messages untouched)".format(
        len(messages), args.output, changed, subject))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
