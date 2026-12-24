#!/usr/bin/env python3
"""Deterministic phonetic keys for Singlish text — SEARCH ONLY.

The raw text is never modified. ``normalize()`` returns the original string
next to the derived keys, and every consumer keeps the two apart (see
``docs/research-results/B-singlish-nlp.md`` §5h: canonicalised text is worse
training data than raw text, because the spelling variation *is* the
personality being cloned).

Three views of a text:

``raw``
    the original message, byte for byte.
``key``
    the orthographic key — lowercase, elongation collapsed, digraphs folded,
    doubled consonants collapsed, unstressed ``e`` folded to ``a``.
``skeleton``
    the key with the vowels dropped. Deliberately coarse: it is what makes
    ``kawada`` / ``kewada`` / ``kawda`` / ``kwd`` look alike, so it is used to
    *propose* variant pairs for the lexicon miner and as a secondary search
    key. It is never shown to a person.

Emoji and punctuation are pulled out into their own fields; they are style,
not content, so they belong on the training side, not the search side.

Usage:
    python3 singlish/normalize.py --subject owner \
        --input data/owner_filtered.jsonl --output data/owner_norm.jsonl
"""
from __future__ import annotations
try:
    from sinhala_romanize import romanize
except ImportError:  # imported as a package
    from .sinhala_romanize import romanize

import argparse
import os
import re
import sys
import unicodedata
from typing import Any, Dict, List, Tuple

_PIPELINE = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
if _PIPELINE not in sys.path:
    sys.path.insert(0, _PIPELINE)

import common  # noqa: E402

VOWELS = "aeiou"

# Consonant digraphs, longest first so "th" wins over "t".
_CONSONANT_FOLDS = (("th", "t"), ("dh", "d"), ("sh", "s"), ("ch", "c"))

# Vowel digraphs: the doubled spelling stands for a different base vowel.
_VOWEL_DIGRAPHS = (("ee", "i"), ("oo", "u"), ("aa", "a"), ("ii", "i"), ("uu", "u"))

# Silent trailing letters. Sinhala writes the final consonants in several
# ways and the extra letter carries no sound: "machang" is "machan",
# "kohedha" ends in the same silent "h" as "aha". A final "ng" is the "n"
# of "න්ග" written as one digraph, so it folds to "n".
_SILENT_FINAL = (("ng", "n"), ("g", ""), ("h", ""))

# A run of three or more identical letters is an elongation ("aiyooo" -> "aiyo").
_REPEAT3 = re.compile(r"(.)\1{2,}")
_DOUBLE_CONS = re.compile(r"([bcdfghjklmnpqrstvwxyz])\1")
# A doubled vowel at the end of a word is an elongation ("aiyoo" -> "aiyo").
_TRAIL_VOWEL_RUN = re.compile(r"([aeiou])\1$")

_PUNCT = set("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
# Variation selector, zero-width joiner: not emoji on their own, but they must
# not end up inside a search key either.
_JOINERS = ("️", "‍", "⃣", "﻿")


def _is_emoji_char(ch: str) -> bool:
    """True when the character is an emoji/pictograph.

    The block ranges are the pipeline's own (``common.has_emoji``), so the
    Singlish layer and the pipeline never disagree about what an emoji is.
    """
    return common.has_emoji(ch)


def strip_decorations(text: str) -> Tuple[str, List[str], List[str]]:
    """Split a text into (letters-and-digits, emoji list, punctuation list)."""
    emoji: List[str] = []
    punct: List[str] = []
    kept: List[str] = []
    for ch in text or "":
        if _is_emoji_char(ch):
            emoji.append(ch)
            continue
        if ch in _JOINERS:
            continue
        if ch in _PUNCT:
            punct.append(ch)
            continue
        kept.append(ch)
    return "".join(kept), emoji, punct


def tokenize(text: str) -> List[str]:
    """Split a text into word tokens, punctuation and emoji removed."""
    cleaned, _, _ = strip_decorations(text)
    return cleaned.split()


def _fold_vowels(tok: str) -> str:
    """Fold doubled vowels.

    A doubled vowel at the *end* of a word is an elongation and keeps its own
    letter ("aiyoo" -> "aiyo"). A doubled vowel *inside* a word is a digraph
    spelling and maps to its base vowel ("ee" -> "i", "oo" -> "u", "aa" -> "a").
    """
    m = _TRAIL_VOWEL_RUN.search(tok)
    if m:
        tok = tok[:m.start()] + m.group(1)
    for src, dst in _VOWEL_DIGRAPHS:
        tok = tok.replace(src, dst)
    return tok


def _fold_unstressed_e(tok: str) -> str:
    """Fold ``e`` to ``a`` in every unstressed syllable.

    Stress is taken to sit on the final vowel of the word ("ka-WA-da",
    "ma-TA"); every earlier vowel is unstressed and can be spelled ``e`` or
    ``a`` interchangeably. That is what lets ``kewada`` and ``kawada`` land on
    one key.

    The rule is configurable because the stress convention is a guess: a
    speaker whose ``e``/``a`` is always stressed would want it off.
    """
    last = -1
    for i, ch in enumerate(tok):
        if ch in VOWELS:
            last = i
    if last < 0:
        return tok
    return "".join(
        "a" if (ch == "e" and i != last) else ch
        for i, ch in enumerate(tok)
    )


def key_token(token: str, fold_unstressed_e: bool = True) -> str:
    """The orthographic key of one word."""
    s = unicodedata.normalize("NFKC", token or "").casefold()
    if not s:
        return ""
    if common.has_sinhala(s):
        # Sinhala script → Singlish letters, then the same folding, so both
        # spellings of a word share one key (search finds either).
        s = romanize(s)
    s = _REPEAT3.sub(r"\1", s)
    for src, dst in _CONSONANT_FOLDS:
        s = s.replace(src, dst)
    s = s.replace("w", "v")
    s = _DOUBLE_CONS.sub(r"\1", s)
    s = _fold_vowels(s)
    if fold_unstressed_e:
        s = _fold_unstressed_e(s)
    for src, dst in _SILENT_FINAL:
        if s.endswith(src) and len(s) > len(src):
            s = s[: -len(src)] + dst
    return s


def skeleton_token(token: str) -> str:
    """The key of one word with the vowels dropped."""
    k = key_token(token)
    if not k:
        return ""
    if common.has_sinhala(k):
        return k
    sk = "".join(ch for ch in k if ch not in VOWELS)
    return _DOUBLE_CONS.sub(r"\1", sk)


def key_text(text: str) -> str:
    """The key of a whole text: one space-joined key per token."""
    return " ".join(t for t in (key_token(tok) for tok in tokenize(text)) if t)


def skeleton_text(text: str) -> str:
    """The skeleton of a whole text: one space-joined skeleton per token."""
    return " ".join(t for t in (skeleton_token(tok) for tok in tokenize(text)) if t)


def normalize(text: str) -> Dict[str, Any]:
    """Normalize one text into its search views.

    Returns ``raw`` (untouched), ``key``, ``skeleton``, the emoji and the
    punctuation that were pulled out, and the per-token views.
    """
    raw = text or ""
    cleaned, emoji, punct = strip_decorations(raw)
    tokens = cleaned.split()
    per_token = []
    for tok in tokens:
        per_token.append({
            "raw": tok,
            "key": key_token(tok),
            "skeleton": skeleton_token(tok),
        })
    return {
        "raw": raw,
        "key": " ".join(t["key"] for t in per_token if t["key"]),
        "skeleton": " ".join(t["skeleton"] for t in per_token if t["skeleton"]),
        "emoji": emoji,
        "punct": punct,
        "tokens": per_token,
    }


def normalize_message(message: Dict[str, Any]) -> Dict[str, Any]:
    """Add the search views to one pipeline message (the raw text is kept)."""
    out = dict(message)
    out["norm"] = normalize(message.get("text") or "")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--input", required=True, help="pipeline JSONL")
    ap.add_argument("--output", required=True, help="JSONL with the search views")
    common.parse_args_subject(ap)
    args = ap.parse_args(argv)

    if not os.path.isfile(args.input):
        common.die("input file not found: {}".format(args.input))
    messages = common.read_messages(args.input)
    out = [normalize_message(m) for m in messages]
    common.write_messages(out, args.output)
    print("Normalized {} message(s) -> {}".format(len(out), args.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
